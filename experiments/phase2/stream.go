package main

import (
	"bytes"
	"encoding/binary"
	"errors"
	"fmt"
	"io"
	"os"
	"slices"
	"time"
)

const (
	fps         = 30
	gop         = 2 * fps
	warm        = 4 * fps
	total       = 24 * fps
	firstSeq    = 64000
	resumeAfter = 20 * time.Second
	runTime     = total * time.Second / fps
	drain       = 2 * time.Second
)

type frame struct {
	wire       []byte
	first, end int
	idr        bool
	sent       int64
}

type stream struct {
	frames  [total]frame
	packets [][]byte
}

var be = binary.BigEndian

// Use one stream per run. Make the sequence number and timestamp each wrap once during measurement.
func parseStream(data []byte) (*stream, error) {
	s := new(stream)
	n := 0
	var seq uint16
	var ts uint32
	var fragmented byte
	for len(data) > 0 {
		if len(data) < 4 || data[0] != '$' || data[1] != 0 || n >= total {
			return nil, errors.New("invalid interleaving or frame count")
		}
		end := 4 + int(be.Uint16(data[2:]))
		if end < 17 || end > 1204 || end > len(data) {
			return nil, errors.New("invalid RTP size")
		}
		p := data[4:end]
		i := len(s.packets)
		if i == 0 {
			seq = be.Uint16(p[2:])
			ts = be.Uint32(p[4:])
		}
		if p[0] != 0x80 || p[1]&0x7f != 96 || be.Uint16(p[2:]) != seq+uint16(i) || be.Uint32(p[4:]) != ts+uint32(n*3000) {
			return nil, fmt.Errorf("input RTP headers at packet %d", i)
		}
		be.PutUint16(p[2:], uint16(firstSeq+i))
		be.PutUint32(p[4:], uint32(0xfff00000+n*3000))
		f := &s.frames[n]
		if f.wire == nil {
			f.first = i
		}
		f.wire = append(f.wire, data[:end]...)
		// Mark a fragmented NAL unit as IDR only after all its FU-A fragments arrive.
		kind := p[12] & 31
		if kind == 28 {
			if len(p) < 15 || p[13]&0x20 != 0 {
				return nil, fmt.Errorf("invalid FU-A at packet %d", i)
			}
			if p[13]&0x80 != 0 {
				if fragmented != 0 || p[13]&0x40 != 0 {
					return nil, fmt.Errorf("invalid FU-A start at packet %d", i)
				}
				fragmented = p[13] & 31
			}
			if fragmented == 0 || fragmented != p[13]&31 {
				return nil, fmt.Errorf("unexpected FU-A at packet %d", i)
			}
			if p[13]&0x40 != 0 {
				kind, fragmented = fragmented, 0
			}
		}
		if fragmented != 0 && (kind != 28 || p[1]&128 != 0) {
			return nil, fmt.Errorf("incomplete FU-A at packet %d", i)
		}
		if kind == 5 {
			f.idr = true
		}
		s.packets = append(s.packets, p)
		if p[1]&128 != 0 {
			f.end = i + 1
			if f.idr != (n%gop == 0) {
				return nil, fmt.Errorf("unexpected GOP at frame %d", n)
			}
			n++
		}
		data = data[end:]
	}
	if n != total || len(s.packets) >= 65536 {
		return nil, errors.New("expected 720 frames and fewer than 65536 packets")
	}
	return s, nil
}

func (s *stream) identify(p []byte, ssrc uint32) (int, error) {
	if len(p) < 13 || be.Uint32(p[8:]) != ssrc {
		return 0, errors.New("invalid SSRC or truncated RTP")
	}
	i := int(be.Uint16(p[2:]) - uint16(firstSeq))
	if i >= len(s.packets) {
		return 0, errors.New("unknown sequence")
	}
	want := s.packets[i]
	if !bytes.Equal(want[:8], p[:8]) || !bytes.Equal(want[12:], p[12:]) {
		return 0, fmt.Errorf("RTP mismatch at packet %d", i)
	}
	return i, nil
}

// Timestamp each block as soon as the read completes, before validation and aggregation.
func (v *viewer) readBlock(buf []byte) (byte, []byte, int64, error) {
	if _, err := io.ReadFull(v.reader, buf[:4]); err != nil {
		return 0, nil, 0, err
	}
	end := 4 + int(be.Uint16(buf[2:]))
	if buf[0] != '$' || buf[1] > 1 || end > len(buf) || end < 8 {
		return 0, nil, 0, errors.New("invalid TCP frame")
	}
	_, err := io.ReadFull(v.reader, buf[4:end])
	return buf[1], buf[4:end], now(), err
}

// Use a separate stream to check that the first GOP decodes.
func (s *stream) capture(w io.Writer, v *viewer, paced bool) error {
	if err := os.WriteFile("output.sdp", v.sdp, 0600); err != nil {
		return err
	}
	if !paced {
		var wire []byte
		for i := range gop {
			wire = append(wire, s.frames[i].wire...)
		}
		if _, err := w.Write(wire); err != nil {
			return err
		}
		return s.captureGOP(v)
	}

	done := make(chan error, 1)
	go func() { done <- s.captureGOP(v) }()
	start := time.Now()
	for i := range gop {
		time.Sleep(time.Until(start.Add(time.Duration(i) * time.Second / fps)))
		if _, err := w.Write(s.frames[i].wire); err != nil {
			v.conn.Close()
			<-done
			return err
		}
	}
	return <-done
}

func (s *stream) captureGOP(v *viewer) error {
	buf := make([]byte, 65539)
	var out []byte
	prev := -1
	for prev < s.frames[gop-1].end-1 {
		channel, p, _, err := v.readBlock(buf)
		if err != nil {
			return err
		}
		if channel != 0 {
			continue
		}
		i, err := s.identify(p, v.ssrc)
		if err != nil {
			return err
		}
		if i != prev+1 && !(prev == -1 && i == 1 && s.packets[0][12]&31 == 6) {
			return errors.New("unexpected startup sequence")
		}
		prev = i
		out = append(out, buf[:4+len(p)]...)
	}
	return os.WriteFile("output.rtp", out, 0600)
}

type percentiles struct{ P50us, P95us, P99us, MaxUs float64 }

func distribution(ns []int64) percentiles {
	if len(ns) == 0 {
		return percentiles{}
	}
	slices.Sort(ns)
	quantile := func(p int) float64 { return float64(ns[(len(ns)*p-1)/100]) / 1000 }
	return percentiles{quantile(50), quantile(95), quantile(99), quantile(100)}
}

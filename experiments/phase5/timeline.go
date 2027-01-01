package main

import (
	"bytes"
	"fmt"
	"io"
	"sync/atomic"
	"time"
)

const initialStamp = 0xfff00000
const framePeriod = int64(time.Second / fps)

var epoch = time.Now()

func now() int64 { return time.Since(epoch).Nanoseconds() }

type timeline struct {
	*stream
	sent       []atomic.Int64
	lag, write []int64
}

func loop(s *stream, frames int) *timeline {
	return &timeline{s, make([]atomic.Int64, frames), make([]int64, frames), make([]int64, frames)}
}

// Keep frame and packet numbers increasing as the 24-second video loops.
func (t *timeline) first(n int) int {
	return n/total*len(t.packets) + t.frames[n%total].first
}

func (t *timeline) render(dst []byte, n int) []byte {
	dst = append(dst[:0], t.frames[n%total].wire...)
	seq := uint16(firstSeq + t.first(n))
	for p := dst; len(p) > 0; p = p[4+int(be.Uint16(p[2:])):] {
		be.PutUint16(p[6:], seq)
		be.PutUint32(p[8:], uint32(initialStamp+n*3000))
		seq++
	}
	return dst
}

func (t *timeline) locate(p []byte, ssrc uint32) (int, int, error) {
	if len(p) < 13 || be.Uint32(p[8:]) != ssrc {
		return 0, 0, fmt.Errorf("truncated RTP or unexpected SSRC")
	}
	stamp := be.Uint32(p[4:]) - uint32(initialStamp)
	n := int(stamp / 3000)
	if stamp%3000 != 0 || n >= len(t.sent) {
		return 0, 0, fmt.Errorf("invalid RTP time at frame %d", n)
	}
	f := &t.frames[n%total]
	first := t.first(n)
	offset := int(be.Uint16(p[2:]) - uint16(firstSeq+first))
	if offset >= f.end-f.first {
		return 0, 0, fmt.Errorf("bad sequence at frame %d", n)
	}
	want := t.packets[f.first+offset]
	if p[0] != want[0] || p[1] != want[1] || !bytes.Equal(p[12:], want[12:]) {
		return 0, 0, fmt.Errorf("RTP mismatch at frame %d packet %d", n, offset)
	}
	return n, first + offset, nil
}

func (t *timeline) transmit(w io.Writer, start time.Time) error {
	out := make([]byte, 0, 65536)
	for n := range t.sent {
		out = t.render(out, n)
		target := start.Add(time.Duration(n) * time.Second / fps)
		time.Sleep(time.Until(target))
		at := now()
		t.sent[n].Store(at)
		count, err := w.Write(out)
		t.write[n] = now() - at
		t.lag[n] = at - target.Sub(epoch).Nanoseconds()
		if err != nil {
			return fmt.Errorf("write frame %d: %w", n, err)
		}
		if count != len(out) {
			return io.ErrShortWrite
		}
	}
	time.Sleep(time.Until(start.Add(time.Duration(len(t.sent)) * time.Second / fps)))
	return nil
}

// Compute nearest-rank p99 across all normal viewers in each send window.
// Count packets over the limit before rounding to determine the verdict.
const maxMicros = 100_000

type window struct {
	From, To, Packets                                     int
	MaxLagNS, MaxWriteNS, MaxGapNS, LateWrites            int64
	Received, Duplicate, Reordered, OverFrame, MaxDelayNS int64
	P99us                                                 int
	bins                                                  []atomic.Uint64
}

func (w *window) record(delay int64) {
	w.bins[min((delay+999)/1000, maxMicros+1)].Add(1)
}

func (w *window) summarize(t *timeline) {
	w.Packets = t.first(w.To) - t.first(w.From)
	for n := w.From; n < w.To; n++ {
		w.MaxLagNS = max(w.MaxLagNS, t.lag[n])
		w.MaxWriteNS = max(w.MaxWriteNS, t.write[n])
		if n > 0 {
			w.MaxGapNS = max(w.MaxGapNS, t.sent[n].Load()-t.sent[n-1].Load())
		}
		if t.lag[n] >= framePeriod {
			w.LateWrites++
		}
	}
	rank := (w.Received*99 + 99) / 100
	var count int64
	w.P99us = -1
	for us := range w.bins {
		count += int64(w.bins[us].Load())
		if w.P99us < 0 && rank > 0 && count >= rank {
			w.P99us = us
		}
	}
	if count != w.Received {
		panic("latency sample count differs from received count")
	}
}

type observations struct {
	received, duplicate, reordered, over, longest int64
}

type seen []uint64

func (s seen) add(i int) bool {
	bit := uint64(1) << (i % 64)
	fresh := s[i/64]&bit == 0
	s[i/64] |= bit
	return fresh
}

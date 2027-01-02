package main

import (
	"bufio"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"log"
	"net"
	"os"
	"time"
)

const readers = 1000

var epoch = time.Now()

func now() int64 { return time.Since(epoch).Nanoseconds() }

type publication struct {
	sender   *net.TCPConn
	sent     [total]int64
	arrivals [][]int64
}

type result struct {
	InputPackets, InputBytes, Received, AfterEnd, OverFrame int
	Bytes, BeforeDrainBytes                                 int64
	ElapsedMs, SendLagMaxUs, WriteMaxUs                     float64
	P99us, WorstPathP99us, MaxUs                            float64
}

func connect(addr, path string, sdp []byte) (*viewer, error) {
	deadline := time.Now().Add(4 * time.Second)
	dial := net.Dialer{Deadline: deadline}
	c, err := dial.Dial("tcp4", addr)
	if err != nil {
		return nil, err
	}
	v := &viewer{conn: c.(*net.TCPConn), reader: bufio.NewReaderSize(c, 16384)}
	if err = c.SetDeadline(deadline); err == nil {
		err = v.start("rtsp://"+addr+path, sdp)
	}
	if err != nil {
		c.Close()
		return nil, fmt.Errorf("%s: %w", path, err)
	}
	return v, nil
}

func offsetRTPTimestamps(wire []byte, path uint32) {
	for len(wire) > 0 {
		be.PutUint32(wire[8:], be.Uint32(wire[8:])+path)
		wire = wire[4+int(be.Uint16(wire[2:])):]
	}
}

func verify(s *stream, p []byte, ssrc, path uint32, next int) error {
	if len(p) < 13 {
		return errors.New("truncated RTP")
	}
	be.PutUint32(p[4:], be.Uint32(p[4:])-path)
	i, err := s.identify(p, ssrc)
	if err != nil {
		return err
	}
	if i != next {
		return fmt.Errorf("packet %d, expected %d", i, next)
	}
	return nil
}

func receive(v *viewer, s *stream, path uint32, arrivals []int64, deadline time.Time) error {
	if err := v.conn.SetReadDeadline(deadline); err != nil {
		return err
	}
	var buf [4100]byte
	limit := deadline.Sub(epoch).Nanoseconds()
	next := 0
	for {
		ch, p, at, err := v.readBlock(buf[:])
		if errors.Is(err, os.ErrDeadlineExceeded) {
			if next == len(arrivals) {
				return nil
			}
			return fmt.Errorf("received %d of %d packets", next, len(arrivals))
		}
		if err != nil {
			return err
		}
		if at > limit {
			return errors.New("read exceeded the drain deadline")
		}
		if ch == 1 {
			if len(p) < 8 || p[1] != 200 || be.Uint32(p[4:]) != v.ssrc {
				return errors.New("wrong RTCP sender")
			}
			continue
		}
		if err := verify(s, p, v.ssrc, path, next); err != nil {
			return err
		}
		arrivals[next] = at
		next++
	}
}

func send(s *stream, paths []publication, start time.Time, r *result) (int64, error) {
	var begin int64
	var wire []byte
	for n, f := range s.frames {
		target := start.Add(time.Duration(n) * time.Second / fps)
		time.Sleep(time.Until(target))
		if n == warm {
			fmt.Println("BEGIN")
			begin = now()
		}
		for j := range paths {
			i := (j + n) % len(paths)
			wire = append(wire[:0], f.wire...)
			offsetRTPTimestamps(wire, uint32(i))
			at := now()
			paths[i].sent[n] = at
			wrote, err := paths[i].sender.Write(wire)
			if err != nil {
				return 0, fmt.Errorf("sender %d: %w", i, err)
			}
			if wrote != len(wire) {
				return 0, io.ErrShortWrite
			}
			if n >= warm {
				r.WriteMaxUs = max(r.WriteMaxUs, float64(now()-at)/1000)
				r.SendLagMaxUs = max(r.SendLagMaxUs, float64(at-target.Sub(epoch).Nanoseconds())/1000)
			}
		}
	}
	time.Sleep(time.Until(start.Add(runTime)))
	end := now()
	fmt.Println("END")
	r.ElapsedMs = float64(end-begin) / 1e6
	return end, nil
}

func summarize(s *stream, paths []publication, end int64, r *result) error {
	first := s.frames[warm].first
	r.InputPackets = len(s.packets) - first
	for _, p := range s.packets[first:] {
		r.InputBytes += len(p)
	}
	delays := make([]int64, 0, r.InputPackets*readers)
	for i := range paths {
		path := &paths[i]
		from := len(delays)
		for _, arrivals := range path.arrivals {
			for n := warm; n < total; n++ {
				f := &s.frames[n]
				for i := f.first; i < f.end; i++ {
					at := arrivals[i]
					if at < path.sent[n] {
						return errors.New("packet arrived before send")
					}
					if at-path.sent[n] > int64(time.Second/fps) {
						r.OverFrame++
					}
					delays = append(delays, at-path.sent[n])
					size := int64(len(s.packets[i]))
					r.Bytes += size
					if at <= end {
						r.BeforeDrainBytes += size
					} else {
						r.AfterEnd++
					}
				}
			}
		}
		r.WorstPathP99us = max(r.WorstPathP99us, distribution(delays[from:]).P99us)
	}
	r.Received = len(delays)
	d := distribution(delays)
	r.P99us, r.MaxUs = d.P99us, d.MaxUs
	return nil
}

func run() error {
	port := flag.Int("port", 0, "Hakudo port on 127.0.0.1")
	count := flag.Int("paths", 0, "1 or 100 concurrent publications")
	flag.Parse()
	if *port < 1 || *port > 65535 || (*count != 1 && *count != 100) {
		return errors.New("expected a port and 1 or 100 paths")
	}
	input, err := os.ReadFile("input.rtp")
	if err != nil {
		return err
	}
	s, err := parseStream(input)
	if err != nil {
		return err
	}
	sdp, err := os.ReadFile("input.sdp")
	if err != nil {
		return err
	}
	addr := fmt.Sprintf("127.0.0.1:%d", *port)
	paths := make([]publication, *count)
	clients := make([]*viewer, 0, readers)
	perPath := readers / len(paths)
	for i := range paths {
		name := fmt.Sprintf("/cam%d", i)
		if i == 0 {
			name = "/live"
		}
		pub, err := connect(addr, name, sdp)
		if err != nil {
			return err
		}
		defer pub.conn.Close()
		paths[i].sender = pub.conn
		for range perPath {
			v, err := connect(addr, name, nil)
			if err != nil {
				return err
			}
			defer v.conn.Close()
			clients = append(clients, v)
			paths[i].arrivals = append(paths[i].arrivals, make([]int64, len(s.packets)))
		}
	}
	start := time.Now().Add(150 * time.Millisecond)
	deadline := start.Add(runTime + drain)
	for i := range paths {
		if err := paths[i].sender.SetWriteDeadline(deadline); err != nil {
			return err
		}
	}
	done := make(chan error, readers)
	for i, v := range clients {
		path := i / perPath
		go func() {
			err := receive(v, s, uint32(path), paths[path].arrivals[i%perPath], deadline)
			if err != nil {
				err = fmt.Errorf("path %d viewer %d: %w", path, i, err)
			}
			done <- err
		}()
	}
	var r result
	end, err := send(s, paths, start, &r)
	if err != nil {
		return err
	}
	for range clients {
		if err := <-done; err != nil {
			return err
		}
	}
	if err := summarize(s, paths, end, &r); err != nil {
		return err
	}
	return json.NewEncoder(os.Stdout).Encode(r)
}

func main() {
	if err := run(); err != nil {
		log.Fatal(err)
	}
}

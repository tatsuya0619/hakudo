package main

import (
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"log"
	"net"
	"os"
	"runtime"
	"time"
)

var epoch = time.Now()

func now() int64 { return time.Since(epoch).Nanoseconds() }

type sendStep struct {
	start, end int
	offset     time.Duration
	data       []byte
}

// Keep frame starts at 30 fps and preserve RTP packet boundaries.
func plan(s *stream, pattern string, span time.Duration) ([]sendStep, error) {
	if span < 0 || span >= time.Second/fps || (pattern == "frame" && span != 0) {
		return nil, errors.New("invalid span")
	}
	steps := make([]sendStep, 0, len(s.packets))
	for n, f := range s.frames {
		base := time.Duration(n) * time.Second / fps
		switch pattern {
		case "frame":
			steps = append(steps, sendStep{f.first, f.end, base, f.wire})
		case "even", "tail":
			if f.end-f.first < 2 {
				return nil, fmt.Errorf("need at least two packets for frame %d", n)
			}
			if pattern == "tail" {
				i := f.end - 1
				split := len(f.wire) - len(s.packets[i]) - 4
				steps = append(steps, sendStep{f.first, i, base, f.wire[:split]},
					sendStep{i, f.end, base + span, f.wire[split:]})
				continue
			}
			wire := f.wire
			for i := f.first; i < f.end; i++ {
				size := len(s.packets[i]) + 4
				offset := span * time.Duration(i-f.first) / time.Duration(f.end-f.first-1)
				steps = append(steps, sendStep{i, i + 1, base + offset, wire[:size]})
				wire = wire[size:]
			}
		default:
			return nil, fmt.Errorf("invalid pacing pattern %q", pattern)
		}
	}
	return steps, nil
}

// The first send ran late under light load at 25 ms. Wake early and poll until the deadline.
func waitUntil(target int64) {
	left := time.Duration(target - now())
	time.Sleep(left - left/4 - 500*time.Microsecond)
	for now() < target {
	}
}

type writeTime struct {
	Target, Start, End int64
}

func sendSteps(pub io.Writer, steps []sendStep, warmEnd int, t0 int64) ([]writeTime, int64, int64, error) {
	times := make([]writeTime, len(steps))
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()
	var begin int64
	for k, step := range steps {
		target := t0 + int64(step.offset)
		waitUntil(target)
		if step.start == warmEnd {
			fmt.Println("BEGIN")
			begin = now()
		}
		start := now()
		n, err := pub.Write(step.data)
		times[k] = writeTime{target, start, now()}
		if err != nil {
			return nil, 0, 0, err
		}
		if n != len(step.data) {
			return nil, 0, 0, io.ErrShortWrite
		}
	}
	waitUntil(t0 + int64(runTime))
	end := now()
	fmt.Println("END")
	return times, begin, end, nil
}

type pacedResult struct {
	Regular                                        group
	InputPackets, InputBytes, Writes               int
	ElapsedMs, EndLagUs                            float64
	SendLag, Write, Span, SpanError, Gap, GapError percentiles
	Packet, First, Complete, FromLast, ArrivalSpan percentiles
	CompleteFrames, Early, OverPeriod              int
	AfterDeadlineBytes                             int64
}

func distance(a, b int64) int64 {
	if a < b {
		return b - a
	}
	return a - b
}

func sourceTimes(s *stream, steps []sendStep, times []writeTime, res *pacedResult) []int64 {
	sent := make([]int64, len(s.packets))
	target := make([]int64, len(sent))
	var lag, duration, spans, spanErrors, gaps, gapErrors []int64
	for k, step := range steps {
		t := times[k]
		for i := step.start; i < step.end; i++ {
			sent[i], target[i] = t.Start, t.Target
		}
		if step.start >= s.frames[warm].first {
			res.InputPackets += step.end - step.start
			res.InputBytes += len(step.data) - 4*(step.end-step.start)
			res.Writes++
			lag = append(lag, t.Start-t.Target)
			duration = append(duration, t.End-t.Start)
		}
	}
	for n := range s.frames {
		f := &s.frames[n]
		f.sent = sent[f.first]
		if n < warm {
			continue
		}
		span := sent[f.end-1] - f.sent
		spans = append(spans, span)
		spanErrors = append(spanErrors, distance(span, target[f.end-1]-target[f.first]))
		for i := f.first + 1; i < f.end; i++ {
			gap := sent[i] - sent[i-1]
			gaps = append(gaps, gap)
			gapErrors = append(gapErrors, distance(gap, target[i]-target[i-1]))
		}
	}
	res.SendLag, res.Write = distribution(lag), distribution(duration)
	res.Span, res.SpanError = distribution(spans), distribution(spanErrors)
	res.Gap, res.GapError = distribution(gaps), distribution(gapErrors)
	return sent
}

func arrivalTimes(s *stream, clients []*reception, sent []int64, deadline int64, res *pacedResult) error {
	packets := make([]int64, 0, res.InputPackets*len(clients))
	var first, complete, fromLast, spans []int64
	for _, r := range clients {
		for _, f := range s.frames[warm:] {
			var last int64
			full := true
			for i := f.first; i < f.end; i++ {
				at := r.arrived[i]
				if at == 0 {
					full = false
					continue
				}
				if at < sent[i] {
					return errors.New("RTP arrived before its own write")
				}
				if at > deadline {
					res.AfterDeadlineBytes += int64(len(s.packets[i]))
				}
				last = max(last, at)
				packets = append(packets, at-sent[i])
			}
			if !full {
				continue
			}
			head := r.arrived[f.first]
			if head < sent[f.end-1] {
				res.Early++
			}
			if last-f.sent > int64(time.Second/fps) {
				res.OverPeriod++
			}
			first = append(first, head-f.sent)
			complete = append(complete, last-f.sent)
			fromLast = append(fromLast, last-sent[f.end-1])
			spans = append(spans, last-head)
		}
	}
	res.CompleteFrames = len(complete)
	res.Packet, res.First, res.Complete = distribution(packets), distribution(first), distribution(complete)
	res.FromLast, res.ArrivalSpan = distribution(fromLast), distribution(spans)
	return nil
}

type session struct {
	Reader, LocalPort int
	Group, Role       string
}

func saveJSON(path string, v any) error {
	data, err := json.Marshal(v)
	if err != nil {
		return err
	}
	return os.WriteFile(path, data, 0600)
}

func run() error {
	addr := flag.String("addr", "", "RTSP loopback address or direct")
	n := flag.Int("n", 1, "number of viewers")
	pattern := flag.String("pattern", "frame", "frame, even or tail")
	span := flag.Duration("span", 0, "time between first and last packet")
	flag.Parse()
	if *n != 1 && *n != 500 && *n != 1000 || *addr == "direct" && *n != 1 {
		return errors.New("expected 1, 500 or 1000 viewers, 1 for direct")
	}
	input, err := os.ReadFile("input.rtp")
	if err != nil {
		return err
	}
	s, err := parseStream(input)
	if err != nil {
		return err
	}
	steps, err := plan(s, *pattern, *span)
	if err != nil {
		return err
	}
	clients := make([]*reception, *n)
	for i := range clients {
		clients[i] = &reception{role: "normal", arrived: make([]int64, len(s.packets))}
	}
	var writer io.Writer
	if *addr == "direct" {
		writer, err = direct(clients, be.Uint32(s.packets[0][8:]))
		if err != nil {
			return err
		}
	} else {
		sdp, err := os.ReadFile("input.sdp")
		if err != nil {
			return err
		}
		pub, err := publish(*addr, sdp)
		if err != nil {
			return err
		}
		defer pub.Close()
		writer = pub
		for i, r := range clients {
			r.view, err = play(*addr)
			if err != nil {
				return fmt.Errorf("reader %d: %w", i, err)
			}
		}
		if err := pub.SetWriteDeadline(time.Now().Add(runTime + drain)); err != nil {
			return err
		}
	}
	t0 := time.Now().Add(150 * time.Millisecond)
	done := make(chan error, len(clients))
	for _, r := range clients {
		go func() { done <- r.watch(*addr, s, t0) }()
	}
	start := t0.Sub(epoch).Nanoseconds()
	times, begin, end, err := sendSteps(writer, steps, s.frames[warm].first, start)
	if err != nil {
		return err
	}
	for range clients {
		if err := <-done; err != nil {
			return err
		}
	}
	runtime.KeepAlive(writer)
	var sessions []session
	for i, r := range clients {
		sessions = append(sessions, session{i, r.view.conn.LocalAddr().(*net.TCPAddr).Port, "Regular", r.role})
		r.view.conn.Close()
	}
	if err := saveJSON("sessions.json", sessions); err != nil {
		return err
	}
	deadline := start + int64(runTime)
	res := pacedResult{ElapsedMs: float64(end-begin) / 1e6, EndLagUs: float64(end-deadline) / 1000}
	sent := sourceTimes(s, steps, times, &res)
	res.Regular, err = s.summarize(clients, start+int64(resumeAfter), end)
	if err != nil {
		return err
	}
	if err := arrivalTimes(s, clients, sent, deadline, &res); err != nil {
		return err
	}
	trace := map[string]any{"writes": times, "deadline": deadline, "end": end,
		"first": clients[0].arrived, "last": clients[len(clients)-1].arrived}
	if err := saveJSON("trace.json", trace); err != nil {
		return err
	}
	return json.NewEncoder(os.Stdout).Encode(res)
}

func main() {
	if err := run(); err != nil {
		log.Fatal(err)
	}
}

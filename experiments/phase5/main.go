package main

import (
	"encoding/json"
	"flag"
	"fmt"
	"log"
	"net"
	"os"
	"sync/atomic"
	"time"
)

func plan(mode string, viewers int, short bool) (*testRun, error) {
	if viewers < 20 || viewers > 1000 || (!short && viewers != 1000) {
		return nil, fmt.Errorf("expected 1000 viewers, or 20..1000 for a short run")
	}
	r := &testRun{mode: mode, count: viewers, span: 300}
	switch mode {
	case "steady":
		r.warmup = 300
		r.seconds = 7500
		if short {
			r.warmup = 4
			r.span = 32
			r.seconds = 68
		}
	case "churn", "slow", "stop":
		r.affected = viewers / 20
		r.rounds, r.interval = 10, 30
		if mode == "churn" {
			r.rounds, r.interval = 180, 10
		}
		if short {
			r.rounds = 1
			if mode == "churn" {
				r.rounds = 2
			}
		}
		r.seconds = r.rounds * r.interval
		r.span = min(r.span, r.seconds)
	default:
		return nil, fmt.Errorf("unknown scenario %q", mode)
	}
	for n := 0; n < r.seconds; {
		end := n + r.span
		if n < r.warmup {
			end = r.warmup
		}
		r.windows = append(r.windows, &window{From: n * fps, To: end * fps, bins: make([]atomic.Uint64, maxMicros+2)})
		n = end
	}
	return r, nil
}

type results struct {
	Mode                                        string
	Count, Affected, Publisher, Seconds, Warmup int
	BeginNS, EndNS                              int64
	Windows                                     []*window
	Connections                                 []*connection
	SentNS                                      []int64
}

func (r *testRun) run() error {
	data, err := os.ReadFile("input.rtp")
	if err != nil {
		return err
	}
	s, err := parseStream(data)
	if err != nil {
		return err
	}
	r.media = loop(s, r.seconds*fps)
	viewers := make([]*viewer, r.count)
	all := make([]audience, r.count)
	words := (r.media.first(len(r.media.sent)) + 63) / 64
	for i := range all {
		all[i] = audience{last: -1, checks: make([]observations, len(r.windows)), seen: make(seen, words)}
	}

	sdp, err := os.ReadFile("input.sdp")
	if err != nil {
		return err
	}
	pub, err := publish(r.addr, sdp)
	if err != nil {
		return err
	}
	defer pub.Close()
	for i := range all {
		viewers[i], err = r.dial(&all[i], i, 0)
		if err != nil {
			return err
		}
	}
	r.begin = time.Now().Add(400 * time.Millisecond)
	duration := time.Duration(r.seconds) * time.Second
	if err := pub.SetWriteDeadline(r.begin.Add(duration + 2*time.Second)); err != nil {
		return err
	}
	fmt.Printf("BEGIN %d %d\n", r.begin.UnixNano(), r.seconds)
	done := make(chan error, r.count+1)
	for i := range all {
		go func() { done <- r.watch(&all[i], i, viewers[i]) }()
	}
	go func() { done <- r.media.transmit(pub, r.begin) }()
	for range r.count + 1 {
		if err := <-done; err != nil {
			return err
		}
	}
	end := now()
	if err := pub.Close(); err != nil {
		return err
	}

	res := results{Mode: r.mode, Count: r.count, Affected: r.affected, Seconds: r.seconds, Warmup: r.warmup,
		Publisher: pub.LocalAddr().(*net.TCPAddr).Port, BeginNS: r.begin.Sub(epoch).Nanoseconds(), EndNS: end, Windows: r.windows}
	res.SentNS = make([]int64, len(r.media.sent))
	for n := range res.SentNS {
		res.SentNS[n] = r.media.sent[n].Load()
	}
	for i, a := range all {
		if i < r.affected {
			for _, l := range a.sessions {
				r.media.required(l, a.seen)
			}
		} else {
			for k, c := range a.checks {
				w := r.windows[k]
				w.Received += c.received
				w.Duplicate += c.duplicate
				w.Reordered += c.reordered
				w.OverFrame += c.over
				w.MaxDelayNS = max(w.MaxDelayNS, c.longest)
			}
		}
		res.Connections = append(res.Connections, a.sessions...)
	}
	for _, w := range r.windows {
		w.summarize(r.media)
	}
	file, err := os.Create("traffic.json")
	if err != nil {
		return err
	}
	if err = json.NewEncoder(file).Encode(res); err != nil {
		return err
	}
	return file.Close()
}

func main() {
	addr := flag.String("addr", "", "Hakudo on 127.0.0.1:port")
	mode := flag.String("mode", "steady", "steady, churn, slow or stop")
	count := flag.Int("n", 1000, "number of viewers")
	short := flag.Bool("short", false, "exercise the protocol without qualifying for Phase 5")
	flag.Parse()
	t, err := plan(*mode, *count, *short)
	if err != nil {
		log.Fatal(err)
	}
	t.addr = *addr
	if err := t.run(); err != nil {
		log.Fatal(err)
	}
}

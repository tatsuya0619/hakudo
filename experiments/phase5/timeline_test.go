package main

import "testing"

func singlePackets(frames int) *timeline {
	s := new(stream)
	for n := range s.frames {
		wire := []byte{'$', 0, 0, 13, 128, 224, 0, 0, 0, 0, 0, 0, 0, 0, 0, 7, 0x41}
		if n%gop == 0 {
			wire[16] = 0x65
		}
		s.frames[n] = frame{first: n, end: n + 1, wire: wire}
		s.packets = append(s.packets, wire[4:])
	}
	return loop(s, frames)
}

func TestTimeline(t *testing.T) {
	m := singlePackets(7500 * fps)
	for _, n := range []int{0, 349, 350, total - 1, total, 1535, 1536, 65536, 224999} {
		p := m.render(nil, n)[4:]
		if got, i, err := m.locate(p, 7); err != nil || got != n || i != n {
			t.Fatalf("frame %d: got %d packet %d, %v", n, got, i, err)
		}
		for _, i := range []int{0, 1, 3, 7, 8, 12} {
			p[i] ^= 1
			if _, _, err := m.locate(p, 7); err == nil {
				t.Fatalf("frame %d: accepted mismatch at %d", n, i)
			}
			p[i] ^= 1
		}
	}
}

func TestMissingFirstIDR(t *testing.T) {
	m := singlePackets(180)
	s := make(seen, 3)
	for i := range m.sent {
		m.sent[i].Store(int64(i)*100 + 1)
		if i > 60 && !s.add(i) {
			t.Fatal("first observation marked duplicate")
		}
	}
	if s.add(64) {
		t.Fatal("missed duplicate")
	}
	for _, play := range []int64{5902, 6001, 6002} {
		l := &connection{PlayNS: play, EndFrame: 180, FirstIDR: 120}
		m.required(l, s)
		if play <= 6001 {
			if l.RequiredIDR != 60 || l.Missing != 1 || l.Expected != 120 {
				t.Fatalf("completely missing IDR went unnoticed: %+v", l)
			}
		} else if l.RequiredIDR != 120 || l.Missing != 0 || l.Expected != 60 {
			t.Fatalf("held viewer responsible for previous IDR: %+v", l)
		}
	}
}

func TestWindows(t *testing.T) {
	for _, mode := range []string{"steady", "churn", "slow", "stop"} {
		r, err := plan(mode, 1000, false)
		if err != nil {
			t.Fatal(err)
		}
		for i := range r.seconds * fps {
			w := r.windows[r.bucket(i)]
			if i < w.From || i >= w.To {
				t.Fatalf("%s: frame %d in [%d,%d)", mode, i, w.From, w.To)
			}
		}
		for round := 1; round <= r.rounds; round++ {
			decoders := 0
			for id := range r.affected {
				if r.needsPicture(id, round) {
					decoders++
				}
			}
			if mode == "churn" && decoders != 1 || mode != "churn" && decoders != 5 {
				t.Fatalf("%s round %d: %d decoders", mode, round, decoders)
			}
		}
	}
}

func TestNearestRank(t *testing.T) {
	r, err := plan("churn", 20, true)
	if err != nil {
		t.Fatal(err)
	}
	m := singlePackets(r.seconds * fps)
	w := r.windows[0]
	for range 98 {
		w.record(999)
	}
	w.record(framePeriod)
	w.record(999_000_000)
	w.Received = 100
	w.summarize(m)
	if w.P99us != 33334 {
		t.Fatalf("p99 %d (want 33334, rounded upward)", w.P99us)
	}
	w.Received++
	w.record(999_000_000)
	w.summarize(m)
	if w.P99us != maxMicros+1 {
		t.Fatalf("overflow sentinel %d", w.P99us)
	}
}

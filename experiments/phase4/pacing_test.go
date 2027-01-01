package main

import (
	"bytes"
	"testing"
	"time"
)

func synthetic() *stream {
	s := &stream{}
	for n := range s.frames {
		f := &s.frames[n]
		f.first = len(s.packets)
		for k := 1; k <= 3; k++ {
			packet := bytes.Repeat([]byte{byte(n)}, k)
			f.wire = append(f.wire, '$', 0, 0, byte(k))
			f.wire = append(f.wire, packet...)
			s.packets = append(s.packets, packet)
		}
		f.end = len(s.packets)
	}
	return s
}

func TestPacingPreservesRTPAndFrameSchedule(t *testing.T) {
	s := synthetic()
	for _, test := range []struct {
		pattern string
		span    time.Duration
		offsets []time.Duration
	}{
		{"frame", 0, []time.Duration{0}},
		{"even", 0, []time.Duration{0, 0, 0}},
		{"even", 5 * time.Millisecond, []time.Duration{0, 2500 * time.Microsecond, 5 * time.Millisecond}},
		{"tail", 20 * time.Millisecond, []time.Duration{0, 20 * time.Millisecond}},
	} {
		steps, err := plan(s, test.pattern, test.span)
		size := len(test.offsets)
		if err != nil || len(steps) != size*total {
			t.Fatalf("%s: %d steps, %v", test.pattern, len(steps), err)
		}
		for n, f := range s.frames {
			var got []byte
			first := f.first
			for i, delta := range test.offsets {
				step := steps[n*size+i]
				if step.offset != time.Duration(n)*time.Second/fps+delta || step.start != first {
					t.Fatalf("%s: unexpected packet or time on frame %d", test.pattern, n)
				}
				first = step.end
				got = append(got, step.data...)
			}
			if !bytes.Equal(got, f.wire) || first != f.end {
				t.Fatalf("%s: changed frame %d", test.pattern, n)
			}
		}
	}
	if _, err := plan(s, "even", 34*time.Millisecond); err == nil {
		t.Fatal("accepted spill into next frame")
	}
	if _, err := plan(s, "frame", time.Millisecond); err == nil {
		t.Fatal("accepted nonzero width for a single write")
	}
}

func TestPacingUsesActualWritesAndRequiresAllFragments(t *testing.T) {
	s := synthetic()
	steps, err := plan(s, "even", 10*time.Millisecond)
	if err != nil {
		t.Fatal(err)
	}
	traces := make([]writeTime, len(steps))
	r := &reception{arrived: make([]int64, len(s.packets))}
	for i, step := range steps {
		target := int64(time.Second + step.offset)
		start := target + int64(i%3)*100000
		traces[i] = writeTime{target, start, start + 1000}
		r.arrived[i] = start + 2000000
	}
	var res pacedResult
	sent := sourceTimes(s, steps, traces, &res)
	if res.Writes != 1800 || res.InputBytes != 3600 || res.Span.P50us != 10200 ||
		res.SpanError.P99us != 200 || res.GapError.P99us != 100 || res.SendLag.MaxUs != 200 {
		t.Fatalf("wrong warmup or source times: %+v", res)
	}
	r.arrived[s.frames[warm].first+1] = 0
	end := r.arrived[len(sent)-1] - 1
	if err := arrivalTimes(s, []*reception{r}, sent, end, &res); err != nil {
		t.Fatal(err)
	}
	if res.CompleteFrames != 599 || res.Early != 599 || res.AfterDeadlineBytes != 3 ||
		res.Packet.P99us != 2000 || res.First.P99us != 2000 || res.FromLast.P99us != 2000 ||
		res.Complete.P99us != 12200 || res.ArrivalSpan.P50us != 10200 {
		t.Fatalf("wrong origins or incomplete frame: %+v", res)
	}
	i := s.frames[warm].end - 1
	r.arrived[i] = sent[i] - 1
	if err := arrivalTimes(s, []*reception{r}, sent, end, &pacedResult{}); err == nil {
		t.Fatal("accepted arrival before the packet was sent")
	}
}

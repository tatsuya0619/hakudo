package main

import (
	"bufio"
	"bytes"
	"io"
	"os"
	"slices"
	"testing"
	"testing/synctest"
	"time"
)

func testInput() []byte {
	var wire []byte
	seq := uint16(65000)
	for n := range total {
		count := 3
		if n%120 == 60 {
			count = 1
		}
		for i := range count {
			block := []byte{'$', 0, 0, 15, 0x80, 96, 0, 0, 0, 0, 0, 0, 0, 1, 2, 3, 0x7c, 1, 0x80}
			be.PutUint16(block[6:], seq)
			seq++
			be.PutUint32(block[8:], uint32(0xffff0000+n*3000))
			if n%60 == 0 {
				block[17] = 5
			}
			switch {
			case count == 1:
				block[16], block[17] = 0x65, 0x80 // single-NAL IDR
			case n == 0 && i == 0:
				block[16] = 6 // leading SEI
			case i == 0 || n == 0 && i == 1:
				block[17] |= 0x80
			case i == 2:
				block[17] |= 0x40
			}
			if i == count-1 {
				block[5] |= 128
			}
			wire = append(wire, block...)
		}
	}
	return wire
}

func TestMatch(t *testing.T) {
	wire := testInput()
	if _, err := parseStream(bytes.Clone(wire[:len(wire)-1])); err == nil {
		t.Fatal("accepted incomplete input")
	}
	s, err := parseStream(wire)
	if err != nil {
		t.Fatal(err)
	}
	for i, body := range s.packets {
		p := bytes.Clone(body)
		be.PutUint32(p[8:], 12345)
		if j, err := s.identify(p, 12345); err != nil || i != j {
			t.Fatalf("input %d, identified %d: %v", i, j, err)
		}
		for _, offset := range []int{0, 3, 6, 10, 12} {
			p[offset] ^= 0x80
			if _, err := s.identify(p, 12345); err == nil {
				t.Fatalf("accepted mismatch in byte %d", offset)
			}
			p[offset] ^= 0x80
		}
	}
}

func TestIncompleteInputIDR(t *testing.T) {
	const block = 4 + 15
	for _, tc := range []struct {
		packet int
		header byte
	}{{1, 5}, {1, 0xc5}, {2, 5}, {2, 0x41}} {
		wire := testInput()
		wire[tc.packet*block+17] = tc.header
		if _, err := parseStream(wire); err == nil {
			t.Fatalf("accepted FU-A header %x at packet %d", tc.header, tc.packet)
		}
	}
}

func TestCapture(t *testing.T) {
	t.Chdir(t.TempDir())
	s, err := parseStream(testInput())
	if err != nil {
		t.Fatal(err)
	}
	var wire []byte
	for _, f := range s.frames[:60] {
		wire = append(wire, f.wire...)
	}
	v := &viewer{sdp: []byte(description), ssrc: 0x010203}
	// We can still check decoding when MediaMTX omits the leading SEI.
	withoutSEI := wire[4+len(s.packets[0]):]
	v.reader = bufio.NewReader(bytes.NewReader(withoutSEI))
	var burst bytes.Buffer
	if err := s.capture(&burst, v, false); err != nil || !bytes.Equal(burst.Bytes(), wire) {
		t.Fatalf("burst capture: %v", err)
	}
	if got, err := os.ReadFile("output.rtp"); err != nil || !bytes.Equal(got, withoutSEI) {
		t.Fatalf("burst output: %v", err)
	}

	// An unbuffered pipe blocks the writer until the reader starts.
	synctest.Test(t, func(t *testing.T) {
		in, out := io.Pipe()
		v.reader = bufio.NewReader(in)
		start := time.Now()
		if err := s.capture(out, v, true); err != nil {
			t.Fatal(err)
		}
		if elapsed := time.Since(start); elapsed != 59*time.Second/30 {
			t.Fatalf("unexpected last write at %v", elapsed)
		}
	})
	for name, want := range map[string][]byte{"output.rtp": wire, "output.sdp": v.sdp} {
		if got, err := os.ReadFile(name); err != nil || !bytes.Equal(got, want) {
			t.Fatalf("paced %s: %v", name, err)
		}
	}
	for _, offset := range []int{4 + 8, 4 + 12} {
		bad := bytes.Clone(withoutSEI)
		bad[offset] ^= 1
		v.reader = bufio.NewReader(bytes.NewReader(bad))
		if err := s.capture(io.Discard, v, false); err == nil {
			t.Fatalf("accepted corrupted RTP byte %d", offset-4)
		}
	}
}

func TestMeasure(t *testing.T) {
	s := new(stream)
	r := &reception{view: &viewer{}, arrived: make([]int64, total)}
	for n := range total {
		s.frames[n] = frame{first: n, end: n + 1, sent: int64((n + 1) * 1000), idr: n%60 == 0}
		s.packets = append(s.packets, make([]byte, 13))
		r.arrived[n] = s.frames[n].sent + int64((n-warm+1)*10)
	}
	check := func() group {
		t.Helper()
		g, err := s.summarize([]*reception{r}, 700000, 725000)
		if err != nil {
			t.Fatal(err)
		}
		return g
	}
	normal := *r
	normal.view = &viewer{rcvbuf: 100000}
	r.view.rcvbuf = 200000
	pair, err := s.summarize([]*reception{r, &normal}, 700000, 725000)
	if err != nil || pair.RcvbufMin != 100000 || pair.RcvbufMax != 200000 || pair.PauseMax != 0 {
		t.Fatalf("different OS defaults: %+v, %v", pair, err)
	}
	normal.arrived = slices.Clone(r.arrived)
	normal.arrived[warm] = s.frames[warm].sent + int64(time.Second/fps)
	normal.arrived[warm+1] = s.frames[warm+1].sent + int64(time.Second/fps) + 1
	normal.arrived[warm+2], normal.arrived[warm+3] = 0, 0
	for _, readers := range [][]*reception{{r, &normal}, {&normal, r}} {
		g, err := s.summarize(readers, 700000, 725000)
		if err != nil || g.MinOnTime != 597.0/600 || g.MaxMissing != 2 || g.OverFrame != 1 ||
			g.IDRExpected != 1200 || g.IDRReceived != 1198 || g.IDRMissing != 2 {
			t.Fatalf("one delayed viewer: %+v, %v", g, err)
		}
	}
	normal.role = "slow"
	normal.beforePause = 360000
	group, err := s.summarize([]*reception{&normal}, 700000, 725000)
	if err != nil || group.PauseMin != 360000 || group.PauseMax != 360000 {
		t.Fatalf("socket before pause: %+v, %v", group, err)
	}
	g := check()
	if g.Received != 600 || g.Missing != 0 || g.Bytes != 7800 || g.AfterEnd != 1 || g.Delay != (percentiles{3, 5.7, 5.94, 6}) {
		t.Fatalf("bad window: %+v", g)
	}
	r.arrived[warm], r.arrived[total-1] = 0, 0
	g = check()
	if g.Missing != 2 || g.Received != 598 || g.ReadersMissing != 1 || g.MaxMissing != 2 {
		t.Fatalf("missed first/last: %+v", g)
	}
	r.role = "reconnect"
	r.joined = s.frames[220].sent - 1
	g = check()
	if g.Excluded != 40 || g.Missing != 2 || g.Expected != 560 || g.IDRUs == 0 {
		t.Fatalf("reconnect: %+v", g)
	}
	r.role = "late"
	g = check()
	if g.Excluded != 100 || g.Missing != 1 || g.Expected != 500 || g.IDRUs == 0 {
		t.Fatalf("join: %+v", g)
	}
	clear(r.arrived)
	r.cuts = 1
	g = check()
	if g.Received != 0 || g.Missing != 500 || g.Cuts != 1 || g.IDRUs != 0 ||
		g.IDRExpected != 480 || g.IDRMissing != 480 || g.IDRReceived != 0 || g.MinOnTime != 0 {
		t.Fatalf("no delivery: %+v", g)
	}
}

func TestCountFromFirstInputIDR(t *testing.T) {
	s := new(stream)
	s.packets = make([][]byte, 2*total)
	arrivals := make([]int64, len(s.packets))
	for n := range total {
		sent := int64(n+1) * 1000
		s.frames[n] = frame{first: 2 * n, end: 2*n + 2, sent: sent, idr: n%60 == 0}
		arrivals[2*n], arrivals[2*n+1] = sent+10, sent+20
	}
	for _, tc := range []struct {
		role              string
		excluded, missing int
	}{
		{"late", 200, 41},
		{"reconnect", 80, 42},
	} {
		r := &reception{view: &viewer{}, role: tc.role, arrived: slices.Clone(arrivals), joined: s.frames[220].sent}
		r.arrived[2*121] = 0
		clear(r.arrived[2*220 : 2*240+1])
		g, err := s.summarize([]*reception{r}, 700000, 725000)
		if err != nil || g.Excluded != tc.excluded || g.Missing != tc.missing ||
			g.WaitExpected != 40 || g.WaitMissing != 40 || g.Missing-g.WaitMissing-g.IDRMissing != tc.missing-41 ||
			g.IDRExpected != 960 || g.IDRReceived != 959 || g.IDRMissing != 1 ||
			g.IDRUs != 80.02 || g.MinOnTime != float64(1200-tc.excluded-tc.missing)/float64(1200-tc.excluded) {
			t.Fatalf("%s: %+v, %v", tc.role, g, err)
		}
	}
	r := &reception{view: &viewer{}, role: "late", arrived: arrivals, joined: s.frames[240].sent + 1}
	g, err := s.summarize([]*reception{r}, 700000, 725000)
	if err != nil || g.WaitExpected != 118 || g.WaitMissing != 0 || g.IDRExpected != 840 || g.IDRReceived != 840 || g.Missing != 0 {
		t.Fatalf("joined during IDR: %+v, %v", g, err)
	}
}

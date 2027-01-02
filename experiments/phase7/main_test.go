package main

import (
	"bytes"
	"testing"
)

func TestOffsetRTPTimestampsWrapsEveryPacket(t *testing.T) {
	packet := []byte{0x80, 96, 0xfa, 0x00, 255, 255, 255, 255, 1, 2, 3, 4, 5}
	block := append([]byte{'$', 0, 0, 13}, packet...)
	wire := append(bytes.Clone(block), block...)
	s := &stream{packets: [][]byte{packet}}
	offsetRTPTimestamps(wire, 3)
	for _, p := range [][]byte{wire[4:17], wire[21:]} {
		if be.Uint32(p[4:]) != 2 {
			t.Fatal("missing offset")
		}
		if err := verify(s, bytes.Clone(p), 0x01020304, 3, 0); err != nil {
			t.Fatal(err)
		}
		for _, test := range []struct {
			ssrc, path uint32
			index      int
		}{
			{0x01020304, 4, 0}, {0, 3, 0}, {0x01020304, 3, 1},
		} {
			if verify(s, bytes.Clone(p), test.ssrc, test.path, test.index) == nil {
				t.Fatal("accepted wrong path, SSRC or sequence")
			}
		}
	}
	if verify(s, packet[:7], 0, 0, 0) == nil {
		t.Fatal("truncated packet")
	}
}

func TestSummarizeSeparatesWorstPathAndPooledP99(t *testing.T) {
	s := &stream{}
	s.packets = make([][]byte, total)
	paths := make([]publication, 2)
	for i := range paths {
		paths[i].arrivals = [][]int64{make([]int64, total)}
	}
	for n := range total {
		s.frames[n] = frame{first: n, end: n + 1}
		s.packets[n] = make([]byte, 13)
		for i := range paths {
			sent := int64(n*100000 + 1000*i)
			paths[i].sent[n] = sent
			paths[i].arrivals[0][n] = sent + 1000
		}
	}
	for n := total - 7; n < total; n++ {
		paths[1].arrivals[0][n] += 10000
	}
	r := result{}
	if err := summarize(s, paths, paths[0].arrivals[0][total-1], &r); err != nil {
		t.Fatal(err)
	}
	if r.Received != 1200 || r.P99us != 1 || r.WorstPathP99us != 11 || r.AfterEnd != 1 || r.BeforeDrainBytes != 1199*13 {
		t.Fatalf("summary: %+v", r)
	}
	paths[1].arrivals[0][total-1] = 0
	if summarize(s, paths, 0, &result{}) == nil {
		t.Fatal("accepted missing arrival")
	}
}

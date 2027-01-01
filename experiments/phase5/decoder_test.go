package main

import (
	"os/exec"
	"testing"
)

func TestDecodeIDR(t *testing.T) {
	// Compare a 16x16 black frame encoded by libx264 with yuv420p data where Y=16 and U=V=128.
	sdp := []byte("a=fmtp:96 packetization-mode=1; sprop-parameter-sets=Z2QACqzZXsBEAAADAAQAAAMAyDxIllg=,aOvjyyLA\r\n")
	const want = "88591e7dbae97bbebd937c7884098002bf4a9a63e21a2c43122bb84e029fc302"
	packet := func(seq uint16, marker bool, payload ...byte) []byte {
		p := []byte{0x80, 96, byte(seq >> 8), byte(seq), 1, 2, 3, 4, 5, 6, 7, 8}
		if marker {
			p[1] |= 128
		}
		return append(p, payload...)
	}
	start := packet(65535, false, 0x7c, 0x85, 0x88, 0x84, 0, 0x2b)
	middle := packet(0, false, 0x7c, 5, 0xff, 0xfe, 0xf6, 0x73)
	end := packet(1, true, 0x7c, 0x45, 0x7c, 0x0a, 0x6b, 0x6d, 0xb1, 0x81)
	single := packet(1, true, 0x65, 0x88, 0x84, 0, 0x2b, 0xff, 0xfe, 0xf6, 0x73, 0x7c, 0x0a, 0x6b, 0x6d, 0xb1, 0x81)
	t.Run("ffmpeg", func(t *testing.T) {
		if _, err := exec.LookPath("ffmpeg"); err != nil {
			t.Skip("FFmpeg is only required for the live trials")
		}
		for _, packets := range [][][]byte{{start, middle, end}, {single}} {
			got, err := decodeIDR(sdp, packets)
			if err != nil || got != want {
				t.Fatalf("got %q, %v, want %q", got, err, want)
			}
		}
	})
	other := packet(0, false, middle[12:]...)
	other[8]++
	for name, packets := range map[string][][]byte{
		"empty":          nil,
		"missing start":  {middle, end},
		"different SSRC": {start, other, end},
		"gap":            {start, end},
		"missing end":    {start, middle},
		"no marker":      {start, middle, packet(1, false, end[12:]...)},
		"short":          {start, middle, end[:13]},
		"not IDR":        {packet(1, true, 0x61, 1)},
	} {
		if hash, err := decodeIDR(sdp, packets); err == nil || hash != "" {
			t.Errorf("%s: accepted incomplete IDR %q", name, hash)
		}
	}
}

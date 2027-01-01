package main

import (
	"bytes"
	"context"
	"encoding/base64"
	"encoding/hex"
	"errors"
	"fmt"
	"os/exec"
	"strings"
	"time"
)

// The Phase 2 input has one slice per frame. The first frame also carries SEI.
func idrAnnexB(sdp []byte, packets [][]byte) ([]byte, error) {
	_, tail, _ := strings.Cut(string(sdp), "a=fmtp:96 ")
	fmtp, _, _ := strings.Cut(tail, "\n")
	_, sets, _ := strings.Cut(fmtp, "sprop-parameter-sets=")
	sets, _, _ = strings.Cut(sets, ";")
	sps, pps, _ := strings.Cut(strings.TrimSpace(sets), ",")
	var data []byte
	for i, encoded := range []string{sps, pps} {
		nal, err := base64.StdEncoding.DecodeString(encoded)
		if err != nil || len(nal) == 0 || nal[0]&31 != byte(7+i) {
			return nil, errors.New("invalid SDP SPS/PPS")
		}
		data = append(data, 0, 0, 0, 1)
		data = append(data, nal...)
	}

	if len(packets) == 0 {
		return nil, errors.New("empty IDR")
	}
	for i, p := range packets {
		last := i == len(packets)-1
		if len(p) < 14 || p[0] != 0x80 || p[1]&127 != 96 || (p[1]&128 != 0) != last ||
			be.Uint16(p[2:]) != be.Uint16(packets[0][2:])+uint16(i) || !bytes.Equal(p[4:12], packets[0][4:12]) {
			return nil, fmt.Errorf("invalid IDR RTP at packet %d", i)
		}
	}
	if len(packets) > 1 && packets[0][12]&31 == 6 {
		data = append(data, 0, 0, 0, 1)
		data = append(data, packets[0][12:]...)
		packets = packets[1:]
	}

	data = append(data, 0, 0, 0, 1)
	indicator := packets[0][12]
	if len(packets) == 1 {
		if indicator&31 != 5 {
			return nil, errors.New("expected IDR")
		}
		return append(data, packets[0][12:]...), nil
	}
	data = append(data, indicator&0xe0|5)
	for i, p := range packets {
		header := byte(5)
		if i == 0 {
			header |= 0x80
		}
		if i == len(packets)-1 {
			header |= 0x40
		}
		if len(p) < 15 || p[12]&31 != 28 || p[12] != indicator || p[13] != header {
			return nil, fmt.Errorf("invalid IDR FU-A at fragment %d", i)
		}
		data = append(data, p[14:]...)
	}
	return data, nil
}

func decodeIDR(sdp []byte, packets [][]byte) (string, error) {
	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
	defer cancel()
	data, err := idrAnnexB(sdp, packets)
	if err != nil {
		return "", err
	}
	cmd := exec.CommandContext(ctx, "ffmpeg", "-nostdin", "-loglevel", "error", "-xerror",
		"-threads", "1", "-filter_threads", "1", "-f", "h264", "-i", "pipe:0",
		"-threads", "1", "-frames:v", "1", "-f", "framehash", "-hash", "sha256", "pipe:1")
	cmd.Stdin = bytes.NewReader(data)
	out, err := cmd.Output()
	if err != nil {
		if ctx.Err() != nil {
			return "", ctx.Err()
		}
		if exit, ok := err.(*exec.ExitError); ok {
			return "", fmt.Errorf("ffmpeg: %w: %s", err, exit.Stderr)
		}
		return "", err
	}
	hash := bytes.TrimSpace(out[bytes.LastIndexByte(out, ',')+1:])
	if _, err := hex.DecodeString(string(hash)); err != nil || len(hash) != 64 {
		return "", errors.New("missing FFmpeg frame SHA-256")
	}
	return strings.ToLower(string(hash)), nil
}

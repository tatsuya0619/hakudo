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

type result struct {
	Regular, Affected        group
	SendLag, Write           percentiles
	InputBytes, InputPackets int
	SetupMs, ElapsedMs       float64
}

type viewerSession struct {
	Reader      int
	Group, Role string
	LocalPort   int
}

func (r *reception) session(index int) viewerSession {
	group := "Regular"
	if r.role != "normal" {
		group = "Affected"
	}
	return viewerSession{index, group, r.role, r.view.conn.LocalAddr().(*net.TCPAddr).Port}
}

func saveSessions(path string, sessions []viewerSession) error {
	if path == "" {
		return nil
	}
	data, err := json.Marshal(sessions)
	if err != nil {
		return err
	}
	return os.WriteFile(path, data, 0600)
}

func (s *stream) send(pub io.Writer, t0 time.Time, res *result) (int64, error) {
	var begin int64
	var lag, writes [total - warm]int64
	for n := range s.frames {
		f := &s.frames[n]
		target := t0.Add(time.Duration(n) * time.Second / fps)
		time.Sleep(time.Until(target))
		if n == warm {
			fmt.Println("BEGIN")
			begin = now()
		}
		at := now()
		f.sent = at
		if _, err := pub.Write(f.wire); err != nil {
			return 0, err
		}
		if n >= warm {
			writes[n-warm] = now() - at
			lag[n-warm] = at - target.Sub(epoch).Nanoseconds()
			count := f.end - f.first
			res.InputBytes += len(f.wire) - 4*count
			res.InputPackets += count
		}
	}
	time.Sleep(time.Until(t0.Add(runTime)))
	end := now()
	fmt.Println("END")
	res.ElapsedMs = float64(end-begin) / 1e6
	res.SendLag = distribution(lag[:])
	res.Write = distribution(writes[:])
	return end, nil
}

func run() error {
	addr := flag.String("addr", "127.0.0.1:18554", "RTSP loopback host:port")
	n := flag.Int("n", 1, "total receivers")
	mode := flag.String("mode", "normal", "normal, slow, stop, late, reconnect, capture, paced-capture or direct")
	sessionPath := flag.String("sessions", "", "write viewer groups and local ports to a separate JSON file")
	flag.Parse()
	affected := 0
	switch *mode {
	case "capture", "paced-capture", "normal", "direct":
	case "late", "reconnect":
		affected = 1
	case "slow", "stop":
		affected = *n / 20
		if affected == 0 {
			return errors.New("slow and stop need at least 20 readers")
		}
	default:
		return errors.New("invalid mode")
	}
	if *n <= affected || *n > 1000 {
		return errors.New("expected 1..1000 viewers including at least one regular")
	}
	input, err := os.ReadFile("input.rtp")
	if err != nil {
		return err
	}
	s, err := parseStream(input)
	if err != nil {
		return err
	}
	count := *n
	capture := *mode == "capture" || *mode == "paced-capture"
	if capture {
		count = 1
	}
	clients := make([]*reception, count)
	for i := range clients {
		r := &reception{role: "normal", arrived: make([]int64, len(s.packets))}
		if i < affected {
			r.role = *mode
		}
		clients[i] = r
	}
	var writer io.Writer
	if *mode == "direct" {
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
			if r.role == "late" {
				continue
			}
			r.view, err = play(*addr)
			if err != nil {
				return fmt.Errorf("reader %d: %w", i, err)
			}
		}
		deadline := time.Now().Add(runTime + drain)
		if capture {
			deadline = time.Now().Add(5 * time.Second)
			if err := clients[0].view.conn.SetReadDeadline(deadline); err != nil {
				return err
			}
		}
		if err := pub.SetWriteDeadline(deadline); err != nil {
			return err
		}
	}
	var sessions []viewerSession
	if *sessionPath != "" {
		for i, r := range clients {
			if r.view != nil {
				sessions = append(sessions, r.session(i))
			}
		}
	}
	if capture {
		v := clients[0].view
		defer v.conn.Close()
		if err := s.capture(writer, v, *mode == "paced-capture"); err != nil {
			return err
		}
		return saveSessions(*sessionPath, sessions)
	}
	res := result{SetupMs: float64(now()) / 1e6}
	t0 := time.Now().Add(150 * time.Millisecond)
	done := make(chan error, len(clients))
	for _, r := range clients {
		go func() { done <- r.watch(*addr, s, t0) }()
	}
	end, err := s.send(writer, t0, &res)
	if err != nil {
		return err
	}
	for range clients {
		if err := <-done; err != nil {
			return err
		}
	}
	runtime.KeepAlive(writer)
	for i, r := range clients {
		if *sessionPath != "" && r.joined != 0 {
			sessions = append(sessions, r.session(i))
		}
		r.view.conn.Close()
	}
	if err := saveSessions(*sessionPath, sessions); err != nil {
		return err
	}
	resume := t0.Add(resumeAfter).Sub(epoch).Nanoseconds()
	res.Regular, err = s.summarize(clients[affected:], resume, end)
	if err != nil {
		return err
	}
	res.Affected, err = s.summarize(clients[:affected], resume, end)
	if err != nil {
		return err
	}
	return json.NewEncoder(os.Stdout).Encode(res)
}

func main() {
	if err := run(); err != nil {
		log.Fatal(err)
	}
}

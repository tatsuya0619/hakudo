package main

import (
	"encoding/json"
	"fmt"
	"log"
	"os"
	"time"
)

var epoch = time.Now()

func now() int64 { return time.Since(epoch).Nanoseconds() }

type delivery struct {
	Received, WarmMissing, Incomplete, MaxMissing int
	Cuts, Duplicates, Reordered, LateStarts       int
}

func (report *delivery) record(i int, r *reception, measured int, started, t0 time.Time) {
	late := started.After(t0)
	if late {
		report.LateStarts++
	}
	report.Cuts += r.cuts
	report.Duplicates += r.duplicates
	report.Reordered += r.reordered
	missing, warmMissing, first := 0, 0, -1
	for n, at := range r.arrived {
		if n < measured {
			if at == 0 {
				warmMissing++
			}
		} else if at == 0 {
			if first == -1 {
				first = n
			}
			missing++
		} else {
			report.Received++
		}
	}
	report.WarmMissing += warmMissing
	if missing > 0 {
		report.Incomplete++
		report.MaxMissing = max(report.MaxMissing, missing)
	}
	if missing > 0 || warmMissing > 1 || late || r.cuts+r.duplicates+r.reordered != 0 {
		low, high := -1, -1
		var firstAt, lastAt time.Duration
		for n, at := range r.arrived {
			if at == 0 {
				continue
			}
			if low < 0 {
				low, firstAt = n, time.Duration(at)-t0.Sub(epoch)
			}
			high, lastAt = n, time.Duration(at)-t0.Sub(epoch)
		}
		log.Printf("reader=%d addr=%v start=%v first=%d@%v last=%d@%v warm_missing=%d missing=%d first_missing=%d cuts=%d duplicate=%d reordered=%d",
			i, r.view.conn.LocalAddr(), started.Sub(t0), low, firstAt, high, lastAt, warmMissing, missing, first, r.cuts, r.duplicates, r.reordered)
	}
}

func main() {
	if len(os.Args) != 2 {
		log.Fatal("expected addr")
	}
	addr := os.Args[1]
	data, err := os.ReadFile("input.rtp")
	if err != nil {
		log.Fatal(err)
	}
	s, err := parseStream(data)
	if err != nil {
		log.Fatal(err)
	}
	clients := make([]*reception, 950)
	for i := range clients {
		v, err := play(addr)
		if err != nil {
			log.Fatal(err)
		}
		clients[i] = &reception{role: "normal", view: v, arrived: make([]int64, len(s.packets))}
	}
	fmt.Println("READY")
	var start string
	if _, err := fmt.Scanln(&start); err != nil || start != "BEGIN" {
		log.Fatal("no start signal")
	}
	t0 := time.Now().Add(150 * time.Millisecond)
	done := make(chan error, len(clients))
	started := make([]time.Time, len(clients))
	for i, r := range clients {
		go func() {
			started[i] = time.Now()
			done <- r.watch(addr, s, t0)
		}()
	}
	for range clients {
		if err := <-done; err != nil {
			log.Fatal(err)
		}
	}
	var report delivery
	for i, r := range clients {
		report.record(i, r, s.frames[warm].first, started[i], t0)
		r.view.conn.Close()
	}
	if err := json.NewEncoder(os.Stdout).Encode(report); err != nil {
		log.Fatal(err)
	}
}

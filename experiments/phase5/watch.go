package main

import (
	"bytes"
	"errors"
	"fmt"
	"io"
	"net"
	"os"
	"sort"
	"syscall"
	"time"
)

type connection struct {
	Reader, Round, Port                                 int
	StartNS, PlayNS, FirstNS                            int64
	LastFrame, EndFrame, Received, Duplicate, Reordered int
	Reports, SR                                         int
	Cut, Timeout                                        bool
	PauseNS, ResumeNS, ClosedNS                         int64
	PausedPackets, PausedExpected, PausedReadBytes      int
	ReceiveBuffer                                       int
	RequiredIDR, FirstIDR, Expected, Missing            int
	Picture                                             string
	DecodeNS                                            int64
}

type audience struct {
	checks   []observations
	sessions []*connection
	seen     seen
	last     int
}

type testRun struct {
	mode, addr                                               string
	count, affected, rounds, interval, warmup, seconds, span int
	begin                                                    time.Time
	media                                                    *timeline
	windows                                                  []*window
}

func (r *testRun) bucket(n int) int {
	if n < r.warmup*fps {
		return 0
	}
	i := (n/fps - r.warmup) / r.span
	if r.warmup != 0 {
		i++
	}
	return i
}

func (r *testRun) endFrame(round int) int {
	if round == r.rounds {
		return len(r.media.sent)
	}
	return (5 + round*r.interval) * fps
}

func (r *testRun) needsPicture(id, round int) bool {
	if round == 0 {
		return false
	}
	if r.mode == "churn" {
		return id == (round-1)%r.affected
	}
	return (id+(round-1)*5)%r.affected < 5
}

func (r *testRun) dial(a *audience, id, round int) (*viewer, error) {
	l := &connection{Reader: id, Round: round, StartNS: now(), LastFrame: -1, FirstIDR: -1, EndFrame: len(r.media.sent)}
	if id < r.affected {
		l.EndFrame = r.endFrame(round)
	}
	v, err := play(r.addr)
	if err != nil {
		return nil, fmt.Errorf("viewer %d round %d: %w", id, round, err)
	}
	l.PlayNS = now()
	l.Port = v.conn.LocalAddr().(*net.TCPAddr).Port
	a.sessions = append(a.sessions, l)
	return v, nil
}

func sendRR(v *viewer) error {
	rr := [12]byte{'$', 1, 0, 8, 0x80, 201, 0, 1}
	be.PutUint32(rr[8:], v.ssrc^0x80000000)
	_, err := v.conn.Write(rr[:])
	return err
}

func (r *testRun) observe(a *audience, l *connection, v *viewer, buf []byte) error {
	t := r.media
	impaired := l.Reader < r.affected && l.Round < r.rounds && r.mode != "churn"
	until := r.begin.Add(time.Duration(l.EndFrame)*time.Second/fps + 2*time.Second)
	if impaired {
		until = until.Add(16 * time.Second)
	}
	if err := v.conn.SetDeadline(until); err != nil {
		return err
	}
	nextReport := l.PlayNS + int64(20*time.Second)
	decode := l.Reader < r.affected && r.needsPicture(l.Reader, l.Round)
	var picture [][]byte
	for {
		ch, p, at, err := v.readBlock(buf)
		if err != nil {
			switch {
			case errors.Is(err, io.EOF), errors.Is(err, io.ErrUnexpectedEOF), errors.Is(err, syscall.ECONNRESET):
				l.Cut = true
				l.ClosedNS = now()
			case errors.Is(err, os.ErrDeadlineExceeded):
				l.Timeout = true
			default:
				return err
			}
			break
		}
		if l.PauseNS == 0 && at >= nextReport {
			if err := sendRR(v); err != nil {
				return fmt.Errorf("receiver report: %w", err)
			}
			nextReport += int64(20 * time.Second)
			l.Reports++
		}
		if ch == 1 {
			l.SR++
		} else {
			n, i, err := t.locate(p, v.ssrc)
			if err != nil {
				return err
			}
			sent := t.sent[n].Load()
			if sent == 0 || at < sent {
				return fmt.Errorf("arrival before transmission at frame %d", n)
			}
			if l.FirstNS == 0 {
				l.FirstNS = at
			}
			l.LastFrame = n
			w := r.bucket(n)
			c := &a.checks[w]
			if !a.seen.add(i) {
				l.Duplicate++
				c.duplicate++
				continue
			}
			if i < a.last {
				l.Reordered++
				c.reordered++
			}
			a.last = max(a.last, i)
			l.Received++
			if l.Reader >= r.affected {
				d := at - sent
				c.received++
				c.longest = max(c.longest, d)
				if d > framePeriod {
					c.over++
				}
				r.windows[w].record(d)
			}
			if decode && n%gop == 0 && sent >= l.PlayNS {
				picture = append(picture, bytes.Clone(p))
				if i == t.first(n+1)-1 {
					if len(picture) != t.first(n+1)-t.first(n) {
						return fmt.Errorf("incomplete IDR at frame %d", n)
					}
					l.FirstIDR = n
					l.Picture, err = decodeIDR(v.sdp, picture)
					l.DecodeNS = now()
					if err != nil {
						return fmt.Errorf("decode frame %d: %w", n, err)
					}
					decode = false
				}
			}
			if i == t.first(l.EndFrame)-1 {
				if !impaired {
					break
				}
				l.PauseNS = now()
				l.ReceiveBuffer, err = v.readBuffer()
				if err != nil {
					return err
				}
				if r.mode == "stop" {
					time.Sleep(16 * time.Second)
					l.ResumeNS = now()
				}
				continue
			}
			if l.PauseNS != 0 && l.ResumeNS == 0 && r.mode == "slow" {
				target := l.PauseNS + int64(16*time.Second)
				if at < target {
					l.PausedReadBytes += len(p) + 4
				}
				delay := int64(len(p)+4) * int64(time.Second) / 32768
				time.Sleep(time.Duration(min(delay, target-now())))
				if resumed := now(); resumed >= target {
					l.ResumeNS = resumed
				}
			}
		}
	}
	if impaired {
		if l.PauseNS == 0 {
			return fmt.Errorf("cannot start impairment")
		}
		if l.ResumeNS == 0 {
			time.Sleep(time.Duration(l.PauseNS + int64(16*time.Second) - now()))
			l.ResumeNS = now()
		}
		if !l.Cut {
			return fmt.Errorf("no disconnect after impairment, timeout=%t", l.Timeout)
		}
	}
	return nil
}

func (r *testRun) watch(a *audience, id int, v *viewer) error {
	buf := make([]byte, 65539)
	for round := 0; ; round++ {
		l := a.sessions[round]
		err := r.observe(a, l, v, buf)
		v.conn.Close()
		if l.ClosedNS == 0 {
			l.ClosedNS = now()
		}
		if err != nil {
			return fmt.Errorf("viewer %d round %d: %w", id, round, err)
		}
		if id >= r.affected || round == r.rounds {
			return nil
		}
		if r.mode == "churn" {
			time.Sleep(time.Until(r.begin.Add(time.Duration(l.EndFrame) * time.Second / fps)))
		} else {
			time.Sleep(time.Duration(max(l.ResumeNS, l.ClosedNS) + int64(100*time.Millisecond) - now()))
		}
		v, err = r.dial(a, id, round+1)
		if err != nil {
			return err
		}
	}
}

// Use publisher send times so a late joiner missing the entire first IDR still registers a loss.
func (t *timeline) required(l *connection, s seen) {
	after := func(ns int64) int {
		return sort.Search(len(t.sent), func(n int) bool { return t.sent[n].Load() >= ns })
	}
	start := (after(l.PlayNS) + gop - 1) / gop * gop
	l.RequiredIDR = start
	first, last := t.first(start), t.first(l.EndFrame)
	l.Expected = last - first
	for i := first; i < last; i++ {
		if s[i/64]&(1<<(i%64)) == 0 {
			l.Missing++
		}
	}
	if l.PauseNS > 0 {
		stop := t.first(after(l.ResumeNS))
		l.PausedExpected = stop - last
		for i := last; i < stop; i++ {
			if s[i/64]&(1<<(i%64)) != 0 {
				l.PausedPackets++
			}
		}
	}
}

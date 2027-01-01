package main

import (
	"errors"
	"fmt"
	"io"
	"os"
	"syscall"
	"time"
)

type reception struct {
	view                                 *viewer
	role                                 string
	arrived                              []int64
	joined                               int64
	duplicates, reordered, rtcp, rtcpMax int
	cuts                                 int
	beforePause                          int
}

func (r *reception) receive(s *stream, deadline time.Time, end int) error {
	if err := r.view.conn.SetReadDeadline(deadline); err != nil {
		return err
	}
	buf := make([]byte, 65539)
	last := -1
	limit := deadline.Sub(epoch).Nanoseconds()
	resume := deadline.Add(resumeAfter - runTime - drain)
	for {
		ch, p, at, err := r.view.readBlock(buf)
		if errors.Is(err, os.ErrDeadlineExceeded) {
			return nil
		}
		if errors.Is(err, io.EOF) || errors.Is(err, syscall.ECONNRESET) || errors.Is(err, io.ErrUnexpectedEOF) {
			r.cuts++
			return nil
		}
		if err != nil {
			return err
		}
		if at > limit {
			return nil
		}
		if ch == 1 {
			r.rtcp++
			r.rtcpMax = max(r.rtcpMax, len(p))
			continue
		}
		i, err := s.identify(p, r.view.ssrc)
		if err != nil {
			return err
		}
		if r.arrived[i] != 0 {
			r.duplicates++
			continue
		}
		if i < last {
			r.reordered++
		}
		last = i
		r.arrived[i] = at
		if end < len(s.packets) && i == end-1 {
			return nil
		}

		// Slow or stop reads for 16 seconds after the last warm-up frame.
		if r.beforePause == 0 && i >= s.frames[warm].first-1 && (r.role == "slow" || r.role == "stop") {
			if !time.Now().Before(resume) {
				return errors.New("missed impairment window")
			}
			r.beforePause, err = r.view.readBuffer()
			if err != nil {
				return err
			}
		}
		if r.beforePause > 0 && time.Now().Before(resume) {
			if r.role == "stop" {
				time.Sleep(time.Until(resume))
			} else {
				time.Sleep(min(time.Duration(len(p)+4)*time.Second/32768, time.Until(resume)))
			}
		}
	}
}

func (r *reception) watch(addr string, s *stream, t0 time.Time) error {
	deadline := t0.Add(runTime + drain)
	if r.role == "reconnect" {
		if err := r.receive(s, t0.Add(6500*time.Millisecond), s.frames[6*fps].first); err != nil {
			return err
		}
		r.view.conn.Close()
	}
	if r.role == "late" || r.role == "reconnect" {
		time.Sleep(time.Until(t0.Add(7250 * time.Millisecond)))
		v, err := play(addr)
		if err != nil {
			return fmt.Errorf("join: %w", err)
		}
		r.joined = now()
		r.view = v
	}
	return r.receive(s, deadline, len(s.packets))
}

type group struct {
	RcvbufMin, RcvbufMax, PauseMin, PauseMax                              int
	Readers, Expected, Received, Missing, AfterEnd, WarmMissing, Excluded int
	Bytes, BeforeResumeBytes, LastFourBytes                               int64
	Cuts, Duplicate, Reordered, RTCP, MaxRTCP                             int
	Delay                                                                 percentiles
	OverFrame, ReadersMissing, MaxMissing                                 int
	FirstUs, IDRUs                                                        float64
	IDRExpected, IDRReceived, IDRMissing                                  int
	WaitExpected, WaitMissing                                             int
	MinOnTime                                                             float64
}

// Derive expected counts from the full input so missing starts, ends, and entire streams count as loss.
func (s *stream) summarize(readers []*reception, resume, end int64) (group, error) {
	var g group
	ns := make([]int64, 0, len(readers)*len(s.packets))
	for _, r := range readers {
		// macOS can resize the receive buffer after connection. Record its size again before limiting reads.
		if g.Readers == 0 || r.view.rcvbuf < g.RcvbufMin {
			g.RcvbufMin = r.view.rcvbuf
		}
		g.RcvbufMax = max(g.RcvbufMax, r.view.rcvbuf)
		if g.Readers == 0 || r.beforePause < g.PauseMin {
			g.PauseMin = r.beforePause
		}
		g.PauseMax = max(g.PauseMax, r.beforePause)
		g.Readers++
		g.Duplicate += r.duplicates
		g.Reordered += r.reordered
		g.RTCP += r.rtcp
		g.MaxRTCP = max(g.MaxRTCP, r.rtcpMax)
		g.Cuts += r.cuts
		if (r.role == "slow" || r.role == "stop") && r.beforePause == 0 {
			return g, errors.New("reader impairment did not start")
		}
		var expected, received, overFrame int
		fromIDR := r.joined == 0
		for n := range s.frames {
			f := &s.frames[n]
			sent := f.sent
			if sent == 0 {
				return g, errors.New("missing send timestamp")
			}
			joined := r.joined != 0 && sent >= r.joined
			if r.joined != 0 && !joined && (r.role == "late" || n >= 6*fps) {
				if n >= warm {
					g.Excluded += f.end - f.first
				}
				continue
			}
			if joined && f.idr {
				fromIDR = true
			}
			complete := true
			for i := f.first; i < f.end; i++ {
				at := r.arrived[i]
				if n < warm {
					if at == 0 {
						g.WarmMissing++
					}
					continue
				}
				expected++
				if fromIDR {
					g.IDRExpected++
				} else if joined {
					g.WaitExpected++
				}
				if at == 0 {
					complete = false
					if fromIDR {
						g.IDRMissing++
					} else if joined {
						g.WaitMissing++
					}
					continue
				}
				if at < sent {
					return g, errors.New("arrival before transmission")
				}
				received++
				size := int64(len(s.packets[i]))
				g.Bytes += size
				if at > end {
					g.AfterEnd++
				} else if at < resume {
					g.BeforeResumeBytes += size
				} else {
					g.LastFourBytes += size
				}
				if at-sent > int64(time.Second/fps) {
					overFrame++
				}
				ns = append(ns, at-sent)
				if joined && g.FirstUs == 0 {
					g.FirstUs = float64(at-r.joined) / 1000
				}
			}
			if joined && f.idr && complete && g.IDRUs == 0 {
				g.IDRUs = float64(r.arrived[f.end-1]-r.joined) / 1000
			}
		}
		g.Expected += expected
		g.Received += received
		g.OverFrame += overFrame
		if missing := expected - received; missing > 0 {
			g.ReadersMissing++
			g.MaxMissing = max(g.MaxMissing, missing)
		}
		if expected > 0 {
			onTime := float64(received-overFrame) / float64(expected)
			if g.Readers == 1 || onTime < g.MinOnTime {
				g.MinOnTime = onTime
			}
		}
	}
	g.Missing = g.Expected - g.Received
	g.IDRReceived = g.IDRExpected - g.IDRMissing
	g.Delay = distribution(ns)
	return g, nil
}

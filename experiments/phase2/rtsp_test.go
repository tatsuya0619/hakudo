package main

import (
	"encoding/json"
	"fmt"
	"io"
	"maps"
	"net"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

const description = "v=0\r\na=control:trackID=0\r\n"
const describe = "DESCRIBE @ RTSP/1.0\r\nCSeq: 1\r\nAccept: application/sdp\r\n\r\n"
const transport = "Transport: RTP/AVP/TCP;unicast;interleaved=0-1"
const setupPlay = "SETUP @/trackID=0 RTSP/1.0\r\nCSeq: 2\r\n" + transport + "\r\n\r\n"
const setupReply = "RTSP/1.0 200 OK\r\nCSeq: 2\r\nSession: id;timeout=55\r\n" + transport
const startReply = "RTSP/1.0 200 OK\r\nCSeq: 3\r\n\r\n"

var describeReply = fmt.Sprintf("RTSP/1.0 200 OK\r\nCSeq: 1\r\nContent-Length: %d\r\n\r\n%s", len(description), description)

// @ stands for the test listener URL. Check that the client disconnects after the final response.
func scriptedRTSP(t *testing.T, steps ...[2]string) string {
	t.Helper()
	l, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	addr := l.Addr().String()
	done := make(chan struct{})
	t.Cleanup(func() {
		l.Close()
		<-done
	})
	go func() {
		defer close(done)
		c, err := l.Accept()
		if err != nil {
			t.Error(err)
			return
		}
		defer c.Close()
		c.SetDeadline(time.Now().Add(2 * time.Second))
		for _, step := range steps {
			want := strings.ReplaceAll(step[0], "@", "rtsp://"+addr+"/live")
			buf := make([]byte, len(want))
			if _, err := io.ReadFull(c, buf); err != nil || string(buf) != want {
				t.Errorf("request %q (err %v), want %q", buf, err, want)
				return
			}
			if _, err := io.WriteString(c, step[1]); err != nil {
				t.Error(err)
				return
			}
		}
		if n, err := c.Read(make([]byte, 1)); err != io.EOF || n != 0 {
			t.Errorf("expected EOF, got %d bytes, %v", n, err)
		}
	}()
	return addr
}

func TestPlayPreservesMedia(t *testing.T) {
	const frame = "$\x00\x00\x03rtp"
	addr := scriptedRTSP(t,
		[2]string{describe, describeReply},
		[2]string{setupPlay, setupReply + ";ssrc=01AB23cd\r\n\r\n"},
		[2]string{"PLAY @/ RTSP/1.0\r\nCSeq: 3\r\nSession: id\r\n\r\n", startReply + frame})
	v, err := play(addr)
	if err != nil {
		t.Fatal(err)
	}
	defer v.conn.Close()
	if string(v.sdp) != description || v.ssrc != 0x01ab23cd || v.rcvbuf <= 0 {
		t.Fatalf("unexpected reader: %+v", v)
	}
	v.conn.SetReadDeadline(time.Now().Add(time.Second))
	buf := make([]byte, len(frame))
	if _, err := io.ReadFull(v.reader, buf); err != nil || string(buf) != frame {
		t.Fatalf("first media block %q: %v", buf, err)
	}
}

func TestPublish(t *testing.T) {
	addr := scriptedRTSP(t,
		[2]string{"ANNOUNCE @ RTSP/1.0\r\nCSeq: 1\r\nContent-Type: application/sdp\r\nContent-Length: 5\r\n\r\nv=0\r\n", "RTSP/1.0 200 OK\r\nCSeq: 1\r\n\r\n"},
		[2]string{"SETUP @/streamid=0 RTSP/1.0\r\nCSeq: 2\r\n" + transport + ";mode=record\r\n\r\n", setupReply + "\r\n\r\n"},
		[2]string{"RECORD @ RTSP/1.0\r\nCSeq: 3\r\nSession: id\r\n\r\n", startReply})
	c, err := publish(addr, []byte("v=0\r\n"))
	if err != nil {
		t.Fatal(err)
	}
	c.Close()
}

func TestSessionPorts(t *testing.T) {
	var sessions []viewerSession
	var want []map[string]any
	for _, tc := range []struct {
		reader      int
		group, role string
	}{{0, "Affected", "reconnect"}, {1, "Regular", "normal"}, {0, "Affected", "reconnect"}} {
		addr := scriptedRTSP(t,
			[2]string{describe, describeReply},
			[2]string{setupPlay, setupReply + ";ssrc=01AB23cd\r\n\r\n"},
			[2]string{"PLAY @/ RTSP/1.0\r\nCSeq: 3\r\nSession: id\r\n\r\n", startReply})
		v, err := play(addr)
		if err != nil {
			t.Fatal(err)
		}
		r := &reception{view: v, role: tc.role}
		sessions = append(sessions, r.session(tc.reader))
		want = append(want, map[string]any{
			"Reader": float64(tc.reader), "Group": tc.group, "Role": tc.role,
			"LocalPort": float64(v.conn.LocalAddr().(*net.TCPAddr).Port),
		})
		v.conn.Close()
	}
	path := filepath.Join(t.TempDir(), "sessions.json")
	if err := saveSessions(path, sessions); err != nil {
		t.Fatal(err)
	}
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	var got []map[string]any
	if err := json.Unmarshal(data, &got); err != nil || len(got) != len(want) {
		t.Fatalf("sessions %s: %v", data, err)
	}
	for i := range want {
		if !maps.Equal(got[i], want[i]) {
			t.Fatalf("session %d: %v, want %v", i, got[i], want[i])
		}
	}
}

func TestPlayRejectsInvalidReplies(t *testing.T) {
	for _, reply := range []string{
		"RTSP/1.0 404 Not Found\r\nCSeq: 1\r\n\r\n",
		strings.Replace(describeReply, "CSeq: 1", "CSeq: 2", 1),
		"RTSP/1.0 200 OK\r\nCSeq: 1\r\nContent-Length: -1\r\n\r\n",
	} {
		if _, err := play(scriptedRTSP(t, [2]string{describe, reply})); err == nil {
			t.Errorf("accepted invalid reply %q", reply)
		}
	}
	for _, reply := range []string{
		setupReply + "\r\n\r\n",
		strings.Replace(setupReply, "0-1", "2-3", 1) + ";ssrc=12991122\r\n\r\n",
	} {
		addr := scriptedRTSP(t, [2]string{describe, describeReply}, [2]string{setupPlay, reply})
		if _, err := play(addr); err == nil {
			t.Errorf("accepted invalid transport %q", reply)
		}
	}
}

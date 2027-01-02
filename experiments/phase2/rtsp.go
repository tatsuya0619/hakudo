package main

import (
	"bufio"
	"bytes"
	"fmt"
	"io"
	"net"
	"net/textproto"
	"slices"
	"strconv"
	"strings"
	"syscall"
	"time"
)

type viewer struct {
	conn   net.Conn
	reader *bufio.Reader
	sdp    []byte
	ssrc   uint32
	rcvbuf int
}

func publish(addr string, sdp []byte) (net.Conn, error) {
	if len(sdp) == 0 {
		return nil, fmt.Errorf("empty publisher SDP")
	}
	v, err := handshake(addr, sdp)
	if err != nil {
		return nil, err
	}
	return v.conn, nil
}

func play(addr string) (*viewer, error) {
	return handshake(addr, nil)
}

// Support only the single track at /live and TCP channels 0 and 1 verified in Phase 1.
func handshake(addr string, sdp []byte) (*viewer, error) {
	host, _, err := net.SplitHostPort(addr)
	if err != nil || host != "127.0.0.1" {
		return nil, fmt.Errorf("expected 127.0.0.1:port, got %q", addr)
	}
	deadline := time.Now().Add(4 * time.Second)
	dialer := net.Dialer{Deadline: deadline}
	conn, err := dialer.Dial("tcp4", addr)
	if err != nil {
		return nil, err
	}
	v := &viewer{conn: conn, reader: bufio.NewReaderSize(conn, 16384)}
	if err = conn.SetDeadline(deadline); err == nil {
		err = v.start("rtsp://"+addr+"/live", sdp)
	}
	if err == nil {
		err = conn.SetDeadline(time.Time{})
	}
	if err != nil {
		conn.Close()
		return nil, err
	}
	return v, nil
}

func (v *viewer) readBuffer() (int, error) {
	conn := v.conn
	if wrapped, ok := conn.(interface{ NetConn() net.Conn }); ok {
		conn = wrapped.NetConn()
	}
	tcp, ok := conn.(*net.TCPConn)
	if !ok {
		return 0, fmt.Errorf("expected TCP socket, got %T", conn)
	}
	raw, err := tcp.SyscallConn()
	if err != nil {
		return 0, err
	}
	var size int
	var sockErr error
	if err := raw.Control(func(fd uintptr) {
		size, sockErr = syscall.GetsockoptInt(int(fd), syscall.SOL_SOCKET, syscall.SO_RCVBUF)
	}); err != nil {
		return 0, err
	}
	return size, sockErr
}

func (v *viewer) start(url string, sdp []byte) error {
	track, method, target := "/trackID=0", "PLAY", url+"/"
	transport := "Transport: RTP/AVP/TCP;unicast;interleaved=0-1"
	if sdp != nil {
		track, method, target = "/streamid=0", "RECORD", url
		transport += ";mode=record"
		headers := fmt.Sprintf("Content-Type: application/sdp\r\nContent-Length: %d", len(sdp))
		if _, _, err := v.request(1, "ANNOUNCE", url, headers, sdp); err != nil {
			return err
		}
	} else {
		_, desc, err := v.request(1, "DESCRIBE", url, "Accept: application/sdp", nil)
		if err != nil {
			return err
		}
		if !bytes.Contains(desc, []byte("a=control:trackID=0\r\n")) {
			return fmt.Errorf("expected trackID=0 in SDP")
		}
		v.sdp = desc
	}
	reply, _, err := v.request(2, "SETUP", url+track, transport, nil)
	if err != nil {
		return err
	}
	session, _, _ := strings.Cut(reply.Get("Session"), ";")
	params := strings.Split(reply.Get("Transport"), ";")
	if session == "" || params[0] != "RTP/AVP/TCP" || !slices.Contains(params, "interleaved=0-1") {
		return fmt.Errorf("unexpected SETUP session or transport: %v", reply)
	}
	if sdp == nil {
		var hex string
		for _, p := range params {
			if value, ok := strings.CutPrefix(p, "ssrc="); ok {
				hex = value
			}
		}
		ssrc, err := strconv.ParseUint(hex, 16, 32)
		if err != nil {
			return fmt.Errorf("invalid SETUP SSRC: %w", err)
		}
		v.ssrc = uint32(ssrc)
	}
	_, _, err = v.request(3, method, target, "Session: "+session, nil)
	if err == nil && sdp == nil {
		v.rcvbuf, err = v.readBuffer()
	}
	return err
}

func (v *viewer) request(seq int, method, url, headers string, body []byte) (textproto.MIMEHeader, []byte, error) {
	if _, err := fmt.Fprintf(v.conn, "%s %s RTSP/1.0\r\nCSeq: %d\r\n%s\r\n\r\n%s", method, url, seq, headers, body); err != nil {
		return nil, nil, err
	}
	// Reuse the Reader to keep any RTP packets buffered with the PLAY response.
	r := textproto.NewReader(v.reader)
	status, err := r.ReadLine()
	if err != nil {
		return nil, nil, err
	}
	if status != "RTSP/1.0 200 OK" {
		return nil, nil, fmt.Errorf("%s: %s", method, status)
	}
	reply, err := r.ReadMIMEHeader()
	if err != nil {
		return nil, nil, err
	}
	if reply.Get("CSeq") != strconv.Itoa(seq) {
		return nil, nil, fmt.Errorf("%s: wrong CSeq %q", method, reply.Get("CSeq"))
	}
	var data []byte
	if n := reply.Get("Content-Length"); n != "" {
		size, err := strconv.Atoi(n)
		if err != nil || size < 0 || size > 8192 {
			return nil, nil, fmt.Errorf("%s: invalid Content-Length %q", method, n)
		}
		data = make([]byte, size)
		if _, err := io.ReadFull(v.reader, data); err != nil {
			return nil, nil, err
		}
	}
	return reply, data, nil
}

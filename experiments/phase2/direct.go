package main

import (
	"bufio"
	"io"
	"net"
	"time"
)

// Use the same TCP reader and packet checks for the control. Send each frame in one Write.
// Writes follow connection order, so subtraction cannot isolate MediaMTX processing time.
func direct(clients []*reception, ssrc uint32) (io.Writer, error) {
	listener, err := net.ListenTCP("tcp4", &net.TCPAddr{IP: net.IPv4(127, 0, 0, 1)})
	if err != nil {
		return nil, err
	}
	defer listener.Close()
	if err := listener.SetDeadline(time.Now().Add(4 * time.Second)); err != nil {
		return nil, err
	}
	writers := make([]io.Writer, len(clients))
	for i, r := range clients {
		c, err := net.DialTCP("tcp4", nil, listener.Addr().(*net.TCPAddr))
		if err != nil {
			return nil, err
		}
		w, err := listener.AcceptTCP()
		if err != nil {
			return nil, err
		}
		if err := w.SetWriteDeadline(time.Now().Add(30 * time.Second)); err != nil {
			return nil, err
		}
		r.view = &viewer{conn: c, reader: bufio.NewReaderSize(c, 16384), ssrc: ssrc}
		if r.view.rcvbuf, err = r.view.readBuffer(); err != nil {
			return nil, err
		}
		writers[i] = w
	}
	return io.MultiWriter(writers...), nil
}

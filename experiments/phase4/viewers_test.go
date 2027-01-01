package main

import (
	"net"
	"testing"
	"time"
)

func TestDeliverySeparatesWarmupLossFromIncompleteViewers(t *testing.T) {
	var got delivery
	v := &viewer{conn: new(net.TCPConn)}
	first := &reception{view: v, arrived: []int64{0, 1, 2, 3, 4}}
	got.record(0, first, 2, epoch, epoch)
	if want := (delivery{WarmMissing: 1, Received: 3}); got != want {
		t.Fatalf("warmup: got %+v, want %+v", got, want)
	}

	second := &reception{view: v, arrived: []int64{0, 0, 2, 0, 0}, cuts: 1}
	third := &reception{view: v, arrived: []int64{1, 2, 0, 4, 5}, duplicates: 2, reordered: 1}
	got.record(1, second, 2, epoch.Add(time.Millisecond), epoch)
	got.record(2, third, 2, epoch.Add(-time.Millisecond), epoch)
	want := delivery{
		WarmMissing: 3, Received: 6, Incomplete: 2, MaxMissing: 2,
		Cuts: 1, LateStarts: 1, Duplicates: 2, Reordered: 1,
	}
	if got != want {
		t.Fatalf("combined: got %+v, want %+v", got, want)
	}
}

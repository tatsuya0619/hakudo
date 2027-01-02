import argparse
import os
import resource
import select
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import ExitStack, closing
from pathlib import Path

from host import BINARY, entries, relay, wait_for
from load import macos
from wire import DELTA, KEY, SDP, SSRC, Client, block, bye, rtp


def fd_count(pid):
    if sys.platform == "linux":
        return len(os.listdir(f"/proc/{pid}/fd"))
    return macos.process(pid)[2]


def connection_bytes(ready):
    return 2048 + int(ready["queue_slots"]) * int(ready["slot_size"]) + int(ready["control_bytes"])


def single_path_bytes(ready):
    return int(ready["bytes"]) - (int(ready["path_slots"]) - 1) * int(ready["path_size"])


requires_resync = unittest.skipUnless(sys.platform == "darwin", "--resync 1 requires macOS")


class RelayTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.stack = self.enterContext(ExitStack())
        self.directory = self.base / "run"

    def start(self, *flags):
        self.port, self.server = self.stack.enter_context(relay(BINARY, self.directory, *flags))

    def client(self, channel=0, **kwargs):
        peer = Client(self.port, channel, **kwargs)
        self.stack.callback(peer.close)
        return peer

    def closed(self, peer):
        try:
            self.assertEqual(peer.file.read(1), b"")
        except ConnectionResetError:
            pass

    def reason(self, peer):
        until = time.monotonic() + 3
        while time.monotonic() < until:
            for row in entries(self.directory, "closed"):
                if int(row["port"]) == peer.port:
                    return row["reason"]
            time.sleep(0.005)
        self.fail(f"missing disconnect for {peer.port}")

    def test_fragment_pipeline_play_before_input_and_channels(self):
        self.start()
        source = self.client(6)
        head = source.request("ANNOUNCE", body=SDP.replace(b"No Name", b"A$B"))
        for octet in head:
            source.socket.sendall(bytes([octet]))
        source.reply()
        self.client().call("DESCRIBE", 404)
        self.client().call("ANNOUNCE", 455, body=SDP)
        source.setup(True)
        source.call("RECORD")
        a, b = self.client(4).play(), self.client(254).play()
        self.assertEqual(a.ssrc, b.ssrc)
        self.assertNotEqual(a.session, b.session)
        self.assertNotEqual(a.session, source.session)
        a.socket.sendall(a.request("OPTIONS") + a.request("GET_PARAMETER"))
        a.reply(seq=4)
        a.reply(seq=5)
        source.socket.sendall(source.request("GET_PARAMETER") + block(6, rtp(65535, timestamp=0xFFFFFFF0)))
        source.reply()
        source.send(rtp(0, DELTA, timestamp=0x20))
        for client in (a, b):
            client.expect(rtp(65535, timestamp=0xFFFFFFF0), rtp(0, DELTA, timestamp=0x20))
        a.call("TEARDOWN")
        self.closed(a)
        source.send(rtp(1, DELTA, timestamp=0x30))
        b.expect(rtp(1, DELTA, timestamp=0x30))
        source.call("TEARDOWN")
        self.closed(source)
        self.closed(b)
        self.assertEqual(self.reason(b), "source_end")

    def test_payload_type_follows_the_publisher_across_generations(self):
        self.start()
        for generation, pt in enumerate((97, 127, 96), 1):
            with self.subTest(pt=pt):
                number = str(pt).encode()
                offer = SDP.replace(b"AVP 96", b"AVP " + number).replace(b":96 ", b":" + number + b" ")
                if pt == 127:
                    offer = offer.replace(b"H264", b"h264").replace(b"packetization-mode", b"Packetization-Mode")
                source = self.client(6).publish(offer)
                viewers = self.client(4).play(), self.client(254).play()
                start = rtp(1, b"\x7c\x85\x80", marker=False, payload_type=pt)
                end = rtp(2, b"\x7c\x45\x0a", timestamp=3000, payload_type=pt)
                source.send(start, end)
                for viewer in viewers:
                    self.assertIn(b"m=video 0 RTP/AVP " + number + b"\r\n", viewer.sdp)
                    self.assertIn(b"a=rtpmap:" + number + b" H264/90000\r\n", viewer.sdp)
                    self.assertIn(b"a=fmtp:" + number + b" packetization-mode=1;", viewer.sdp)
                    viewer.expect(start, end)
                source.send(rtp(3, DELTA, payload_type=96 if pt != 96 else 97))
                for viewer in viewers:
                    self.closed(viewer)
                self.assertEqual(self.reason(source), "payload_type_mismatch")
                wait_for(self.directory, "idle", generation)

    def test_announce_reports_bounded_reasons_without_echoing_sdp(self):
        self.start()
        name = b"example-private-H265-m=audio"
        offer = SDP.replace(b"No Name", name)
        for body, reason in (
            (offer + b"m=audio 0 RTP/AVP 97\r\na=rtpmap:97 MPEG4-GENERIC/48000/2\r\n", "unsupported_audio"),
            (offer.replace(b"H264", b"VP9"), "unsupported_codec"),
            (offer.replace(b"H264", b"H265"), "invalid_sdp"),
            (offer + b"m=video 0 RTP/AVP 97\r\n", "unsupported_tracks"),
            (offer.replace(b"AVP 96", b"AVP 95"), "unsupported_payload_type"),
            (offer.replace(b"fmtp:96", b"fmtp:97"), "invalid_sdp"),
            (offer, "unsupported_content_type"),
        ):
            with self.subTest(reason=reason):
                source = self.client()
                request = source.request("ANNOUNCE", body=body)
                if reason == "unsupported_content_type":
                    request = request.replace(b"application/sdp", b"text/plain")
                source.socket.sendall(request)
                headers, response = source.reply(415)
                self.assertNotIn(name.decode(), str(headers))
                self.assertEqual(response, b"")
                self.closed(source)
                self.assertEqual(self.reason(source), reason)
        self.client().publish(offer)
        self.assertNotIn(name, self.client().play().sdp)
        self.assertNotIn(name, (self.directory / "server.log").read_bytes())

    def test_paths_isolate_media_partial_frames_and_new_generations(self):
        self.start()
        name = "/floor/Cam-2"
        first = self.client().publish()
        second = self.client(6, path=name).publish(SDP.replace(b"96", b"127"))
        a = self.client(4).play()
        b = self.client(254, path=name).play()
        self.assertIn(b"a=rtpmap:127 H264", b.sdp)
        self.assertIn(b"a=rtpmap:96 H264", a.sdp)
        self.client(path=name + "/").call("ANNOUNCE", 455, body=SDP)
        self.client(path=name.lower()).call("DESCRIBE", 404)
        left = rtp(1, b"\x7c\x85\x80", marker=False)
        right = rtp(2, b"\x7c\x45\x01", timestamp=3000)
        first.send(left)
        packet = rtp(1, KEY + b"second", payload_type=127)
        second.send(packet)
        b.expect(packet)
        first.send(right)
        a.expect(left, right)
        old = self.client()
        old.call("DESCRIBE")
        first.call("TEARDOWN")
        self.closed(a)
        self.closed(old)
        self.client().call("DESCRIBE", 404)
        for n in range(2, 6):
            source = self.client().publish()
            fresh = self.client().play()
            one = rtp(1, KEY + bytes([n]))
            two = rtp(n, DELTA + bytes([n]), payload_type=127)
            source.send(one)
            second.send(two)
            fresh.expect(one)
            b.expect(two)
            source.call("TEARDOWN")
            self.closed(fresh)
        second.call("TEARDOWN")
        self.closed(b)
        wait_for(self.directory, "idle")
        ends = entries(self.directory, "source_end")
        self.assertEqual(len({e["gen"] for e in ends}), 6)
        self.assertEqual(ends[-1]["frames"], "5")
        self.assertNotIn(name, (self.directory / "server.log").read_text())

    def test_health_deadlines_without_socket_activity(self):
        self.start("--health-ms", 100, "--publisher-ms", 700)
        self.client(path="/reserved").call("ANNOUNCE", body=SDP)
        source = self.client().publish()
        self.closed(source)
        self.assertEqual(self.reason(source), "publisher_timeout")
        rows = entries(self.directory, "health")
        self.assertTrue(rows)
        self.assertEqual(len({r["gen"] for r in rows}), 1)
        self.assertEqual(rows[-1]["state"], "stalled")
        self.assertEqual({(r["frames"], r["viewers"]) for r in rows}, {("0", "0")})
        ages = [int(r["frame_age_ms"]) for r in rows]
        self.assertGreaterEqual(ages[0], 100)
        self.assertGreaterEqual(ages[-1], 200)
        self.assertTrue(all(b - a >= 100 for a, b in zip(ages, ages[1:])))

    def test_health_distinguishes_stalled_and_flowing_paths_and_recovers(self):
        self.start("--health-ms", 100)
        name = "/private/camera-A"
        source = self.client(path=name).publish(SDP.replace(b"No Name", b"private-title"))
        viewer = self.client(path=name).play()
        self.client(path=name).call("DESCRIBE")
        other = self.client().publish()
        reader = self.client().play()
        tokens = {int(r["port"]): r["token"] for r in entries(self.directory, "accepted")}

        def latest(peer):
            rows = entries(self.directory, "health")
            return next((r for r in reversed(rows) if r["gen"] == tokens[peer.port]), {})

        source.send(rtp(1), rtp(2, b"\x7c\x85\x80", marker=False), rtp(4, b"\x7c\x45\x00", timestamp=6000))
        viewer.expect(rtp(1))
        seq = 0
        until = time.monotonic() + 3
        while time.monotonic() < until:
            seq += 1
            source.send(rtp(4))
            other.send(rtp(seq))
            reader.expect(rtp(seq))
            stalled = latest(source)
            flowing = latest(other)
            if (
                stalled.get("state") == "stalled"
                and int(stalled["duplicate"]) > 0
                and flowing.get("state") == "flowing"
            ):
                break
            time.sleep(0.02)
        else:
            self.fail(f"missing simultaneous health snapshots: {entries(self.directory, 'health')}")
        self.assertEqual([stalled[k] for k in ("frames", "idr", "missing", "damaged", "incomplete")], ["1"] * 5)
        self.assertGreater(int(stalled["duplicate"]), 0)
        self.assertEqual(int(stalled["rtp"]), 3 + int(stalled["duplicate"]))
        self.assertGreaterEqual(int(stalled["frame_age_ms"]), 200)
        self.assertEqual(stalled["viewers"], "1")
        self.assertEqual(flowing["viewers"], "1")
        self.assertEqual(flowing["rtp"], flowing["frames"])
        other.call("TEARDOWN")
        self.closed(reader)
        before = len(entries(self.directory, "health"))
        source.send(rtp(5))
        viewer.expect(rtp(5))
        until = time.monotonic() + 3
        while time.monotonic() < until:
            rows = entries(self.directory, "health")[before:]
            recovered = [r for r in rows if r["gen"] == tokens[source.port] and r["state"] == "flowing"]
            if recovered:
                break
            time.sleep(0.01)
        else:
            self.fail(f"no recovery after a complete frame: {rows}")
        self.assertEqual((recovered[0]["frames"], recovered[0]["idr"]), ("2", "2"))
        self.assertEqual({r["path_id"] for r in entries(self.directory, "health")}, {"0"})
        log = (self.directory / "server.log").read_text()
        for private in (name, "private-title", source.session, viewer.session):
            self.assertNotIn(private, log)

    def test_deferred_viewers_receive_complete_frames_on_both_paths(self):
        self.start()
        groups = []
        for name in ("/live", "/b"):
            source = self.client(path=name).publish()
            viewers = [self.client(i * 2, path=name).play() for i in range(10)]
            packets = [
                rtp(n, b"\x7c" + bytes([flag, 0x80]) + name.encode(), timestamp=3000, marker=n == 120)
                for n, flag in enumerate([0x85] + [0x05] * 118 + [0x45], 1)
            ]
            groups.append((source, viewers, packets))
        for source, _, packets in groups:
            source.send(*packets, rtp(121, DELTA))
        for _, viewers, packets in groups:
            for viewer in viewers:
                viewer.expect(*packets, rtp(121, DELTA))

    def test_bound_requests_cannot_switch_paths(self):
        self.start()
        first = self.client().publish()
        second = self.client(path="/live/other").publish()
        reader = self.client(path="/live/other").play()
        pending = self.client()
        pending.call("DESCRIBE")
        pending.url = second.url
        pending.setup(False, 404)
        reader2 = self.client().play()
        reader2.url = second.url
        reader2.call("TEARDOWN", 404)
        first.url = second.url
        first.call("TEARDOWN", 404)
        second.send(rtp(1))
        reader.expect(rtp(1))
        self.assertEqual(self.reason(first), "rtsp_error")

    def test_one_path_exhausts_its_media_budget_while_another_sends(self):
        with relay(BINARY, self.base / "layout"):
            layout = wait_for(self.base / "layout", "ready")
        packet = rtp(1)
        cap = int(layout["stream"]) + 2 * 128 * int(layout["slot_size"]) + len(packet) + int(layout["overhead"])
        self.start("--stream-bytes", cap)
        a = self.client().publish()
        b = self.client(path="/b").publish()
        av = self.client().play()
        bv = self.client(path="/b").play()
        a.send(packet)
        av.expect(packet)
        b.send(packet)
        bv.expect(packet)
        a.send(rtp(2, DELTA + b"x"))
        self.closed(av)
        self.assertEqual(self.reason(a), "stream_limit")
        b.send(rtp(2, DELTA))
        bv.expect(rtp(2, DELTA))
        b.call("TEARDOWN")
        self.closed(bv)
        idle = wait_for(self.directory, "idle")
        self.assertEqual(int(idle["peak_stream"]), cap)

    def test_response_codes_and_rejected_reader_leave_others_intact(self):
        self.start()
        self.client().call("PLAY", 455)
        self.client().call("PAUSE", 501)
        self.client().call("DESCRIBE", 404, track="/other")
        for request, code in (
            (b"OPTIONS * RTSP/2.0\r\nCSeq: 1\r\n\r\n", 505),
            (b"OPTIONS * RTSP/1.0\r\nCSeq: 1\r\nContent-Length: -1\r\n\r\n", 400),
            (b"ANNOUNCE /live RTSP/1.0\r\nCSeq: 1\r\nContent-Length: 65537\r\n\r\n", 400),
            (b"OPTIONS * RTSP/1.0\r\nCSeq: 1\r\nContent-Length: 1\r\ncontent-length: 1\r\n\r\n", 400),
        ):
            peer = self.client()
            peer.socket.sendall(request)
            peer.reply(code, seq=1)
            self.closed(peer)
        source = self.client().publish()
        good = self.client(6).play()
        self.client().call("ANNOUNCE", 455, body=SDP)
        self.client().call("SETUP", 461, track="/trackID=0", fields="Transport: RTP/AVP;unicast\r\n")
        self.client().play().call("GET_PARAMETER", 454, session=good.session)
        again = self.client()
        again.call("OPTIONS")
        again.socket.sendall(b"OPTIONS * RTSP/1.0\r\nCSeq: 1\r\n\r\n")
        again.reply(400)
        for raw, end in (
            (block(7, b"invalid"), "channel"),
            (block(0, rtp(1)), "channel"),
            (block(1, b"invalid"), "invalid_rtcp"),
            (b"$\x01\x00\x00", "block_length"),
            (b"$\x01\x10\x01", "rtcp_too_large"),
        ):
            peer = self.client().play()
            peer.socket.sendall(raw)
            self.closed(peer)
            self.assertEqual(self.reason(peer), end)
        source.send(rtp(1))
        good.expect(rtp(1))

    def test_decode_order_survives_reordered_presentation_times_and_wrap(self):
        self.start()
        source = self.client().publish()
        reader = self.client().play()
        packets = (
            rtp(65534, timestamp=0xFFFFF000),
            rtp(65535, DELTA, timestamp=4904),
            rtp(0, DELTA, timestamp=0xFFFFFBB8),
            rtp(1, DELTA, timestamp=1904),
        )
        source.send(*packets)
        source.call("TEARDOWN")
        reader.expect(*packets)
        self.closed(reader)
        event = wait_for(self.directory, "source_end")
        self.assertEqual((event["frames"], event["late"], event["damaged"]), ("4", "0", "0"))

    def test_join_mid_fragment_and_recover_at_next_complete_idr(self):
        self.start()
        source = self.client().publish()
        first = self.client().play()
        a = rtp(1, b"\x7c\x85\x80", marker=False)
        z = rtp(2, b"\x7c\x45\x0a", timestamp=3000)
        source.send(a)
        source.call("GET_PARAMETER")
        second = self.client(2).play()
        source.send(z, rtp(3, DELTA), rtp(4))
        first.expect(a, z, rtp(3, DELTA), rtp(4))
        second.expect(rtp(4))
        source.send(
            rtp(4), rtp(3), rtp(5, b"\x7c\x85\x80", marker=False), rtp(7, b"\x7c\x45\x00", timestamp=15000)
        )
        source.send(rtp(8, DELTA), rtp(9, b"\x7c\x85\x80", marker=False), rtp(10, DELTA))
        stap = rtp(11, b"\x18\x00\x02\x09\xf0\x00\x02" + KEY)
        source.send(stap)
        first.expect(stap)
        second.expect(stap)
        source.close()
        self.closed(first)
        row = wait_for(self.directory, "source_end")
        self.assertEqual(
            [int(row[k]) for k in ("duplicate", "late", "missing", "damaged", "incomplete")], [1, 1, 1, 1, 2]
        )

    def test_republish_while_old_viewer_drains(self):
        self.start(
            "--send-buffer", 4096, "--queue-ms", 3000, "--queue-packets", 512, "--queue-bytes", 524288,
            "--health-ms", 100,
        )
        source = self.client().publish()
        old = self.client(rcvbuf=4096).play()
        packets = [rtp(n, KEY + bytes(1186)) for n in range(1, 251)]
        source.send(*packets)
        source.call("TEARDOWN")
        ended = wait_for(self.directory, "source_end")
        self.assertEqual(ended["frames"], "250")
        self.assertNotIn(str(old.port), [r["port"] for r in entries(self.directory, "closed")])
        replacement = self.client().publish(SDP.replace(b"96", b"127"))
        fresh = self.client().play()
        packet = rtp(1, KEY + b"new", payload_type=127)
        replacement.send(packet)
        fresh.expect(packet)
        row = wait_for(self.directory, "health", len(entries(self.directory, "health")) + 1)
        self.assertNotEqual(row["gen"], ended["gen"])
        self.assertEqual((row["viewers"], row["frames"], row["rtp"]), ("1", "1", "1"))
        old.expect(*packets)
        self.closed(old)
        self.assertEqual(self.reason(old), "source_end")
        packet = rtp(2, DELTA, payload_type=127)
        replacement.send(packet)
        fresh.expect(packet)
        replacement.call("TEARDOWN")
        self.closed(fresh)
        wait_for(self.directory, "idle")
        self.assertEqual(len({e["gen"] for e in entries(self.directory, "source_end")}), 2)

    def test_reports_follow_each_path_across_slot_reuse(self):
        self.start("--rtcp-ms", 200)
        a = self.client().publish()
        b = self.client(path="/b").publish()
        one = self.client().play()
        two = self.client(path="/b").play()

        def send(source, ssrc, ntp, seq):
            sr = struct.pack("!BBHIIIIII", 128, 200, 6, ssrc, ntp, 456, 789, seq, seq * 2)
            source.socket.sendall(block(1, sr) + block(0, rtp(seq, ssrc=ssrc)))

        def report(source, viewer, ssrc, ntp):
            rr = source.read_block(report=True)
            self.assertEqual(rr[1], 201)
            self.assertEqual(struct.unpack_from("!II", rr, 4), (viewer.ssrc, ssrc))
            self.assertEqual(struct.unpack_from("!I", rr, 24)[0], ntp << 16)

        send(a, 101, 21, 1)
        send(b, 102, 22, 1)
        one.expect(rtp(1, ssrc=101))
        two.expect(rtp(1, ssrc=102))
        report(a, one, 101, 21)
        report(b, two, 102, 22)
        a.socket.sendall(block(1, bye(101)))
        self.assertEqual(self.reason(one), "source_end")
        c = self.client(path="/c").publish()
        three = self.client(path="/c").play()
        send(b, 102, 23, 2)
        send(c, 103, 24, 1)
        report(b, two, 102, 23)
        report(c, three, 103, 24)

    def test_reports_terminate_at_socket_and_bye_is_scoped(self):
        self.start("--rtcp-ms", 120)
        source = self.client(6).publish()
        a, b = self.client(2).play(), self.client(8).play()
        sr = struct.pack("!BBHIIIIII", 128, 200, 6, SSRC, 123, 456, 789, 1, 2)
        source.socket.sendall(block(7, sr) + block(6, rtp(9)))
        a.expect(rtp(9))
        b.expect(rtp(9))
        receiver = source.read_block(report=True)
        self.assertEqual((receiver[1], receiver[32 + 1]), (201, 202))
        self.assertEqual(int.from_bytes(receiver[8:12], "big"), SSRC)
        self.assertEqual(int.from_bytes(receiver[24:28], "big"), 123 << 16)
        for reader in (a, b):
            report = reader.read_block(report=True)
            self.assertEqual((report[1], report[29]), (200, 202))
            self.assertEqual(int.from_bytes(report[4:8], "big"), reader.ssrc)
            self.assertEqual(struct.unpack_from("!II", report, 20), (1, 2))
        rr = struct.pack("!BBHII", 129, 201, 7, 3, a.ssrc) + bytes(20)
        a.socket.sendall(block(3, rr + bye(3)))
        self.closed(a)
        self.assertEqual(self.reason(a), "bye")
        source.send(rtp(10, DELTA))
        b.expect(rtp(10, DELTA))
        source.socket.sendall(block(7, sr + bye()))
        self.closed(b)
        self.assertEqual(self.reason(source), "bye")
        self.assertEqual(self.reason(b), "source_end")

    def test_eof_rst_and_invalid_input_invalidate_the_generation(self):
        self.start()
        old = self.client()
        old.call("ANNOUNCE", body=SDP)
        old.close()
        wait_for(self.directory, "idle")
        last_session = last_ssrc = None
        for i, end in enumerate(("eof", "reset", "invalid_rtp", "invalid_rtcp", "rtp_too_large", "bye")):
            sdp = SDP if i % 2 == 0 else SDP.replace(b"aO88sA==", b"aO88sQ==")
            source = self.client(4).publish(sdp)
            reader = self.client().play()
            self.assertNotEqual(reader.ssrc, last_ssrc)
            self.assertIn(sdp.split(b",")[1].split(b";")[0], reader.sdp)
            if last_session:
                self.client().play().call("GET_PARAMETER", 454, session=last_session)
            last_session, last_ssrc = reader.session, reader.ssrc
            source.send(rtp(1, DELTA), rtp(2))
            reader.expect(rtp(2))
            if end in ("reset", "eof"):
                if end == "reset":
                    source.socket.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
                source.close()
            elif end == "invalid_rtp":
                source.send(rtp(3, ssrc=42))
            elif end == "invalid_rtcp":
                source.socket.sendall(block(5, bye(999)))
            elif end == "rtp_too_large":
                source.socket.sendall(struct.pack("!BBH", 36, 4, 1473))
            else:
                source.socket.sendall(block(5, bye()))
            self.closed(reader)
            self.assertEqual(self.reason(source), "read_error" if end == "reset" else end)
            wait_for(self.directory, "idle", i + 2)
        self.client().call("DESCRIBE", 404)

    def test_timeout_does_not_need_a_second_event(self):
        self.start("--request-ms", 130, "--session-ms", 400, "--idr-ms", 150, "--publisher-ms", 650)
        partial = self.client()
        partial.socket.sendall(b"OPT")
        self.closed(partial)
        self.assertEqual(self.reason(partial), "request_timeout")
        source = self.client().publish()
        waiting = self.client().play()
        time.sleep(0.18)
        waiting.call("GET_PARAMETER")
        source.send(rtp(1, DELTA))
        self.closed(waiting)
        self.assertEqual(self.reason(waiting), "idr_timeout")
        viewer = self.client().play()
        source.send(rtp(2))
        viewer.expect(rtp(2))
        self.closed(viewer)
        self.assertEqual(self.reason(viewer), "session_timeout")
        source.call("OPTIONS")
        last = self.client().play()
        self.closed(source)
        self.closed(last)
        self.assertEqual(self.reason(source), "publisher_timeout")
        self.assertEqual(self.reason(last), "source_end")
        self.assertEqual(entries(self.directory, "health"), [])
        self.client().publish()

    def test_connection_limit_and_reuse(self):
        self.check_connection_limit(2)

    def test_more_than_1024_viewers(self):
        limit = 1026
        soft, _ = resource.getrlimit(resource.RLIMIT_NOFILE)
        if soft != resource.RLIM_INFINITY and soft < limit + 64:
            self.skipTest(f"requires ulimit -n >= {limit + 64}")
        self.check_connection_limit(limit)

    def check_connection_limit(self, limit):
        self.start("--max-connections", limit, "--publisher-ms", 60000)
        self.assertEqual(int(wait_for(self.directory, "ready")["max"]), limit)
        source = self.client().publish()
        viewers = [self.client().play() for _ in range(limit - 1)]
        self.closed(self.client())
        self.assertEqual(wait_for(self.directory, "refused")["reason"], "connection_limit")
        source.send(rtp(1))
        for viewer in viewers:
            viewer.expect(rtp(1))
        leaving = viewers.pop()
        leaving.call("TEARDOWN")
        self.closed(leaving)
        viewers.append(self.client().play())
        source.send(rtp(2))
        for viewer in viewers:
            viewer.expect(rtp(2))

    def test_connection_slots_must_fit_the_process_budget(self):
        flags = ["--max-connections", "10000"]
        with relay(BINARY, self.base / "layout", *flags):
            ready = wait_for(self.base / "layout", "ready")
        fixed = single_path_bytes(ready)
        flags.extend(["--stream-bytes", ready["stream"], "--process-bytes"])
        command = [BINARY, "--port", "0", *flags, str(fixed - 1)]
        result = subprocess.run(command, capture_output=True, timeout=5, check=False)
        self.assertEqual(result.returncode, 2)
        self.assertNotIn(b"event=ready", result.stdout)
        self.assertIn(b"--max-connections", result.stderr)
        self.assertIn(b"--process-bytes", result.stderr)
        self.start(*flags, fixed)
        exact = wait_for(self.directory, "ready")
        self.assertEqual(int(exact["bytes"]), fixed)
        self.assertEqual(int(exact["path_slots"]), 1)
        self.assertEqual(int(exact["process_limit"]), fixed)
        self.assertEqual(exact["stream_limit"], ready["stream"])
        self.closed(self.client())
        self.assertEqual(wait_for(self.directory, "refused")["reason"], "memory_limit")

    def test_large_control_boundaries(self):
        self.start()
        for size in (16383, 16384, 16385):
            peer = self.client()
            prefix = b"OPTIONS * RTSP/1.0\r\nCSeq: 1\r\nX-Pad: "
            request = prefix + b"a" * (size - len(prefix) - 4) + b"\r\n\r\n"
            peer.socket.sendall(request[:2048])
            peer.socket.sendall(request[2048:])
            if size > 16384:
                peer.reply(400, seq=1)
            else:
                peer.reply(seq=1)
            peer.close()
        for size in (65535, 65536):
            sdp = SDP.replace(b"No Name", b"N" * (size - len(SDP) + 7))
            self.assertEqual(len(sdp), size)
            source = self.client().publish(sdp)
            source.call("TEARDOWN")
            self.closed(source)

    def test_unread_log_pipe_does_not_stop_playback(self):
        with subprocess.Popen(
            [BINARY, "--port", "0", "--health-ms", "100"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=self.base
        ) as server:
            try:
                self.assertTrue(select.select([server.stdout], [], [], 5)[0])
                ready = dict(field.split("=") for field in server.stdout.readline().decode().split())
                self.assertEqual(ready["event"], "ready")
                port = int(ready["port"])
                with closing(Client(port)) as source, closing(Client(port)) as viewer:
                    source.publish()
                    viewer.play()
                    for seq in range(1, 51):
                        for _ in range(10):
                            with closing(Client(port)) as extra:
                                extra.call("OPTIONS")
                        source.send(rtp(seq))
                        viewer.expect(rtp(seq))
                    time.sleep(0.15)
                    source.send(rtp(51))
                    viewer.expect(rtp(51))
                    source.call("TEARDOWN")
                    self.closed(viewer)
            finally:
                server.terminate()
                try:
                    server.wait(3)
                except subprocess.TimeoutExpired:
                    server.kill()
                    raise
            self.assertEqual(server.returncode, 0)
            self.assertLess(server.stdout.read().count(b"event=accepted "), 502)

    def test_invalid_command_does_not_open_a_port(self):
        invalid = [["--listen", "0.0.0.0"], ["--port", 65536], ["--stream-bytes", 1], ["--resync", 2]]
        invalid.extend([["--health-ms", 99], ["--health-ms", 100, "--publisher-ms", 300]])
        if sys.platform == "linux":
            invalid.append(["--resync", 1])
        for args in invalid:
            result = subprocess.run([BINARY, *map(str, args)], capture_output=True, timeout=5, check=False)
            self.assertEqual(result.returncode, 2)
            self.assertNotIn(b"ready", result.stdout)

    def test_fd_recovery_across_64_generations(self):
        self.start("--max-connections", 3)
        idle_fds = fd_count(self.server.pid)
        for generation in range(1, 65):
            with (
                closing(Client(self.port)) as source,
                closing(Client(self.port)) as one,
                closing(Client(self.port)) as two,
            ):
                source.publish()
                one.play()
                two.play()
                complete = rtp(generation)
                source.send(complete, rtp(generation + 1, b"\x7c\x85\x80", marker=False))
                one.expect(complete)
                two.expect(complete)
                source.call("GET_PARAMETER")
                self.assertEqual(fd_count(self.server.pid), idle_fds + 3)
                if generation % 2:
                    source.call("TEARDOWN")
                else:
                    source.close()
                self.closed(one)
                self.closed(two)
            idle = wait_for(self.directory, "idle", generation)
            self.assertEqual(int(idle["closed"]), generation * 3)
            self.assertEqual(fd_count(self.server.pid), idle_fds)
        self.assertEqual([s["incomplete"] for s in entries(self.directory, "source_end")], ["1"] * 64)

    def test_repeated_stop_and_restart_same_port(self):
        port = 0
        for n in range(6):
            directory = self.base / str(n)
            with relay(BINARY, directory, port=port, stop=(signal.SIGINT if n % 2 else signal.SIGTERM)) as (
                bound,
                _,
            ):
                if port:
                    self.assertEqual(bound, port)
                self.port = port = bound
                source = self.client().publish()
                viewer = self.client().play()
                source.send(rtp(5))
                viewer.expect(rtp(5))
                source.send(rtp(6, b"\x7c\x85\x80", marker=False))
                source.call("GET_PARAMETER")
            self.closed(viewer)
            self.closed(source)
            self.assertEqual(wait_for(directory, "source_end")["incomplete"], "1")

    def test_duplicate_needs_no_space_at_stream_budget_boundary(self):
        with relay(BINARY, self.base / "layout"):
            layout = wait_for(self.base / "layout", "ready")
        fixed = int(layout["stream"]) + 2 * 128 * int(layout["slot_size"])
        first = rtp(1, b"\x7c\x85\x80" + bytes(1185), marker=False)
        last = rtp(2, b"\x7c\x45\x01", timestamp=3000)
        exact = fixed + len(first) + len(last) + 2 * int(layout["overhead"])
        for slack in (-1, 0, 1):
            directory = self.base / str(slack)
            with relay(BINARY, directory, "--stream-bytes", exact + slack) as (port, _):
                self.port = port
                source = self.client().publish()
                reader = self.client().play()
                source.send(first, first, last)
                if slack < 0:
                    self.closed(reader)
                    self.closed(source)
                else:
                    reader.expect(first, last)
                    source.call("TEARDOWN")
                    self.closed(reader)
                wait_for(directory, "idle")
            report = entries(directory, "source_end")[0]
            self.assertEqual(report["duplicate"], "1")
            self.assertEqual(report["rtp"], "3")
            final = entries(directory, "stopped")[0]
            self.assertLessEqual(int(final["peak_stream"]), exact + slack)
            if slack < 0:
                self.assertIn("stream_limit", [r["reason"] for r in entries(directory, "closed")])
            else:
                self.assertEqual(int(final["peak_stream"]), exact)

    def test_path_slots_follow_the_process_budget_and_are_reusable(self):
        with relay(BINARY, self.base / "layout"):
            layout = wait_for(self.base / "layout", "ready")
        connection = connection_bytes(layout)
        cap = single_path_bytes(layout) + int(layout["path_size"]) + int(layout["stream"])
        cap += 2 * int(layout["frame_reserve"]) + 5 * connection
        self.start("--process-bytes", cap, "--stream-bytes", cap)
        self.assertEqual(wait_for(self.directory, "ready")["path_slots"], "2")
        a = self.client().publish()
        b = self.client(path="/b").publish()
        av = self.client().play()
        bv = self.client(path="/b").play()
        third = self.client(path="/c")
        third.call("ANNOUNCE", 503, body=SDP)
        self.assertEqual(self.reason(third), "process_limit")
        a.call("TEARDOWN")
        self.closed(av)
        c = self.client(path="/c").publish()
        cv = self.client(path="/c").play()
        b.send(rtp(1))
        c.send(rtp(1, KEY + b"new"))
        bv.expect(rtp(1))
        cv.expect(rtp(1, KEY + b"new"))
        b.call("TEARDOWN")
        c.call("TEARDOWN")
        self.assertEqual(int(wait_for(self.directory, "idle")["peak"]), cap)

    def test_full_process_still_sends_video_keepalives_and_reports(self):
        with relay(BINARY, self.base / "layout"):
            layout = wait_for(self.base / "layout", "ready")
        connection = connection_bytes(layout)
        cap = single_path_bytes(layout) + int(layout["frame_reserve"]) + 3 * connection
        self.start("--process-bytes", cap, "--stream-bytes", cap, "--rtcp-ms", 250)
        source = self.client().publish()
        reader = self.client().play()
        source.send(rtp(1))
        reader.expect(rtp(1))
        pending = self.client(path="/another")
        wait_for(self.directory, "accepted", 3)
        self.closed(self.client())
        self.assertEqual(wait_for(self.directory, "refused")["reason"], "memory_limit")
        source.call("GET_PARAMETER")
        report = reader.read_block(report=True)
        self.assertEqual(struct.unpack_from("!I", report, 4)[0], reader.ssrc)
        pending.call("ANNOUNCE", 503, body=SDP)
        self.assertEqual(self.reason(pending), "process_limit")
        source.send(rtp(2, DELTA))
        reader.expect(rtp(2, DELTA))
        source.call("TEARDOWN")
        self.closed(reader)
        idle = wait_for(self.directory, "idle")
        self.assertEqual(int(idle["peak"]), cap)

    def test_process_budget_declines_a_new_connection(self):
        with relay(BINARY, self.base / "layout"):
            ready = wait_for(self.base / "layout", "ready")
        initial_input = 2048
        cap = single_path_bytes(ready) + connection_bytes(ready) + 1024
        self.start("--process-bytes", cap, "--stream-bytes", cap)
        first = self.client()
        first.call("OPTIONS")
        self.closed(self.client())
        self.assertEqual(wait_for(self.directory, "refused")["reason"], "memory_limit")
        first.call("OPTIONS")
        partial = b"OPTIONS * RTSP/1.0\r\nCSeq: 3\r\nX-Pad: "
        first.socket.sendall(partial.ljust(initial_input, b"a"))
        self.closed(first)
        self.assertEqual(self.reason(first), "process_limit")
        idle = wait_for(self.directory, "idle")
        self.assertLessEqual(int(idle["peak"]), cap)
        self.client().call("OPTIONS")

    def test_default_packet_limit_accepts_ffmpeg_and_rejects_an_oversize_header(self):
        self.start()
        source = self.client().publish()
        reader = self.client().play()
        for size in (1471, 1472):
            packet = rtp(size, KEY + bytes(size - 14))
            source.send(packet)
            reader.expect(packet)
        source.socket.sendall(struct.pack("!BBH", 36, source.channel, 1473))
        self.closed(reader)
        self.assertEqual(self.reason(source), "rtp_too_large")

    def test_large_sdp_then_frame_at_packet_and_frame_limits(self):
        self.start(
            "--header-bytes", 1472, "--rtcp-bytes", 512, "--rtp-bytes", 1200, "--frame-bytes", 1204
        )
        sdp = SDP.replace(b"No Name", b"N" * (1500 - len(SDP) + 7))
        self.assertEqual(len(sdp), 1500)
        source = self.client().publish(sdp)
        viewer = self.client().play()
        packet = rtp(1, KEY + b"\x55" * (1200 - 14))
        source.send(packet)
        viewer.expect(packet)
        source.call("TEARDOWN")
        self.closed(viewer)
        wait_for(self.directory, "idle")

    def test_frame_and_packet_limits(self):
        self.start("--rtp-bytes", 1452, "--frame-bytes", 1456)
        source = self.client().publish()
        reader = self.client().play()
        for size in (1451, 1452):
            packet = rtp(size, KEY + bytes(size - 14))
            source.send(packet)
            reader.expect(packet)
        source.send(rtp(1453, KEY + bytes(1439)))
        self.closed(reader)
        self.assertEqual(self.reason(source), "rtp_too_large")
        for length in (1455, 1456, 1457):
            source = self.client().publish()
            reader = self.client().play()
            a = rtp(1, b"\x7c\x85\x80" + bytes(length - 38), marker=False)
            z = rtp(2, b"\x7c\x45\x12", timestamp=3000)
            self.assertEqual(len(a) + len(z) + 8, length)
            source.send(a, z)
            if length <= 1456:
                reader.expect(a, z)
                source.call("TEARDOWN")
            else:
                self.closed(source)
                self.assertEqual(self.reason(source), "frame_bytes")
            self.closed(reader)

    def test_vector_capacity_is_separate_from_logical_limits(self):
        for n in (1, 3, 5, 7, 17):
            directory = self.base / str(n)
            with relay(
                BINARY, directory, "--max-connections", 3, "--queue-packets", n, "--frame-bytes", 17 * n + 1
            ) as (port, _):
                self.port = port
                ready = wait_for(directory, "ready")
                for name in ("queue_slots", "frame_slots"):
                    self.assertGreaterEqual(int(ready[name]), n)
                self.assertEqual(ready["max"], "3")
                self.assertGreaterEqual(int(ready["peer_slots"]), 3)
                source = self.client().publish()
                viewer = self.client().play()
                extra = self.client()
                extra.call("OPTIONS")
                self.closed(self.client())
                self.assertEqual(wait_for(directory, "refused")["reason"], "connection_limit")
                source.send(rtp(1))
                viewer.expect(rtp(1))

    def test_preparing_peer_yields_when_the_first_packet_does_not_fit(self):
        with relay(BINARY, self.base / "layout"):
            layout = wait_for(self.base / "layout", "ready")
        cap = int(layout["stream"]) + 3 * 128 * int(layout["slot_size"])
        cap += len(rtp(1)) + int(layout["overhead"])
        self.start("--stream-bytes", cap)
        source = self.client().publish()
        viewer = self.client().play()
        extra = self.client()
        extra.call("DESCRIBE")
        idle = self.client()
        idle.call("OPTIONS")
        packet = rtp(1, KEY + b"x")
        source.send(packet)
        viewer.expect(packet)
        self.closed(extra)
        self.assertEqual(self.reason(extra), "stream_pressure")
        idle.call("OPTIONS")
        source.call("TEARDOWN")
        self.closed(viewer)
        event = wait_for(self.directory, "source_end")
        self.assertEqual((event["rtp"], event["duplicate"], event["frames"]), ("1", "0", "1"))

    def test_extra_connection_cannot_spend_the_current_stream_budget(self):
        with relay(BINARY, self.base / "layout"):
            layout = wait_for(self.base / "layout", "ready")
        cap = int(layout["stream"]) + 3 * 128 * int(layout["slot_size"])
        self.start("--stream-bytes", cap)
        source = self.client().publish()
        viewer = self.client().play()
        self.client().call("DESCRIBE", 503)
        source.send(rtp(1))
        viewer.expect(rtp(1))
        extra = self.client()
        extra.call("DESCRIBE", 503)
        self.closed(extra)
        self.assertEqual(self.reason(extra), "stream_limit")
        other = self.client(path="/b").publish()
        viewer_b = self.client(path="/b").play()
        other.send(rtp(1))
        viewer_b.expect(rtp(1))
        source.send(rtp(2, DELTA))
        viewer.expect(rtp(2, DELTA))

    def test_sps_change_is_fatal_even_with_a_missing_fragment(self):
        self.start()
        source = self.client().publish()
        viewer = self.client().play()
        source.send(rtp(1, b"\x06\x01", marker=False), rtp(3, b"\x67\x64\x00\x1f", timestamp=3000))
        self.closed(viewer)
        self.assertEqual(self.reason(source), "invalid_rtp")

    def test_broken_nal_does_not_hide_new_parameters(self):
        self.start()
        self.client().call("ANNOUNCE", 415, body=SDP.replace(b"aO88sA==", b"aMA="))
        for start, change, ts in (
            (b"\x7c\x85\x80", b"\x68\xef", 3000),
            (b"\x06\x05", b"\x18\x00\x02\x65\x01\x00\x02\x68\xef", 3000),
            (b"\x06\x05", b"\x68\xef", 2999),
        ):
            source = self.client().publish()
            viewer = self.client().play()
            source.send(rtp(1, start, marker=False), rtp(2, change, timestamp=ts), rtp(3))
            self.closed(viewer)
            self.assertEqual(self.reason(source), "invalid_rtp")

    def test_slow_viewer_bounds_and_reconnect(self):
        self.start("--send-buffer", 4096, "--queue-packets", 8, "--queue-ms", 1000)
        source = self.client().publish()
        fast = self.client(2).play()
        slow = self.client(6, rcvbuf=4096).play()
        for n in range(1, 1501):
            packet = rtp(n, KEY + bytes(1186))
            source.send(packet)
            fast.expect(packet)
            if n % 10 == 0 and entries(self.directory, "closed"):
                break
        self.assertEqual(self.reason(slow), "queue_packets")
        row = entries(self.directory, "closed")[0]
        self.assertEqual((int(row["peak_n"]), int(row["peak_bytes"])), (8, 8 * 1204))
        self.assertEqual(int(row["pending"]), 8)
        replacement = self.client(8).play()
        source.send(rtp(n + 1, DELTA), rtp(n + 2))
        fast.expect(rtp(n + 1, DELTA), rtp(n + 2))
        replacement.expect(rtp(n + 2))

    @requires_resync
    def test_resume_on_complete_idr_in_the_same_session(self):
        self.start("--resync", 1, "--send-buffer", 8192, "--queue-ms", 250)
        source = self.client().publish()
        fast = self.client(2).play()
        slow = self.client(6, rcvbuf=4096).play()
        other = self.client(path="/b").publish()
        viewer = self.client(path="/b").play()
        other.send(rtp(1))
        viewer.expect(rtp(1))
        for n in range(1, 301):
            packet = rtp(n, (KEY if n == 1 else DELTA) + bytes(1186))
            source.send(packet)
            fast.expect(packet)
        time.sleep(0.3)
        slow.socket.sendall(slow.request("GET_PARAMETER"))
        received = 0
        while slow.file.peek(1)[:1] == b"$":
            received += 1
            slow.expect(rtp(received, (KEY if received == 1 else DELTA) + bytes(1186)))
        slow.reply()
        other.send(rtp(2, DELTA))
        viewer.expect(rtp(2, DELTA))
        self.assertLess(received, 300)
        self.assertGreater(received, 0)
        first = rtp(302, b"\x7c\x85\x80", marker=False)
        last = rtp(303, b"\x7c\x45\x01", timestamp=302 * 3000)
        source.send(rtp(301, DELTA), first, last, rtp(304, DELTA))
        fast.expect(rtp(301, DELTA), first, last, rtp(304, DELTA))
        slow.expect(first, last, rtp(304, DELTA))
        slow.call("TEARDOWN")
        self.assertEqual(self.reason(slow), "teardown")
        row = next(r for r in entries(self.directory, "closed") if int(r["port"]) == slow.port)
        self.assertEqual(int(row["skipped"]), 301 - received)
        self.assertEqual(int(row["resumes"]), 1)
        self.assertEqual(int(row["rtp"]), received + 3)
        other.send(rtp(3, DELTA))
        viewer.expect(rtp(3, DELTA))

    @requires_resync
    def test_resync_does_not_keep_a_stalled_session_forever(self):
        self.start("--resync", 1, "--send-buffer", 8192, "--session-ms", 600, "--queue-ms", 150)
        source = self.client().publish()
        slow = self.client(rcvbuf=4096).play()
        for n in range(1, 301):
            source.send(rtp(n, (KEY if n == 1 else DELTA) + bytes(1186)))
        self.assertEqual(self.reason(slow), "session_timeout")
        source.call("GET_PARAMETER")

    @requires_resync
    def test_resync_deadline_survives_receiver_reports(self):
        self.start("--resync", 1, "--send-buffer", 8192, "--session-ms", 900, "--queue-ms", 120)
        source = self.client().publish()
        slow = self.client(rcvbuf=4096).play()
        for n in range(1, 301):
            source.send(rtp(n, (KEY if n == 1 else DELTA) + bytes(1186)))
        source.call("GET_PARAMETER")
        time.sleep(0.35)
        rr = struct.pack("!BBHII", 129, 201, 7, 3, slow.ssrc) + bytes(20)
        slow.socket.sendall(block(1, rr))
        self.assertEqual(self.reason(slow), "resync_timeout")
        source.call("GET_PARAMETER")

    @requires_resync
    def test_resync_rejects_a_frame_too_large_for_an_empty_queue(self):
        self.start("--resync", 1, "--queue-packets", 1)
        source = self.client().publish()
        peer = self.client().play()
        first = rtp(1, b"\x7c\x85\x80", marker=False)
        last = rtp(2, b"\x7c\x45\x01", timestamp=3000)
        source.send(first, last)
        self.assertEqual(self.reason(peer), "queue_packets")
        replacement = self.client().play()
        source.send(rtp(3))
        replacement.expect(rtp(3))

    def test_slow_session_is_released_while_no_new_frames_arrive(self):
        self.start("--send-buffer", 4096, "--queue-ms", 120, "--queue-packets", 512, "--queue-bytes", 524288)
        source = self.client().publish()
        slow = self.client(rcvbuf=4096).play()
        for n in range(1, 251):
            source.send(rtp(n, KEY + bytes(1186)))
        source.call("GET_PARAMETER")
        slow.socket.shutdown(socket.SHUT_WR)
        self.assertEqual(self.reason(slow), "queue_timeout")
        source.call("GET_PARAMETER")

    def test_stop_after_byte_limit_and_drain_others(self):
        self.start("--send-buffer", 4096, "--queue-bytes", 2408, "--queue-ms", 2000)
        source = self.client().publish()
        healthy = self.client().play()
        stuck = self.client(rcvbuf=4096).play()
        other = self.client(path="/room/b").publish()
        second = self.client(path="/room/b").play()
        for n in range(1, 1501):
            data = rtp(n, KEY + bytes(1186))
            source.send(data)
            healthy.expect(data)
            other.send(rtp(n))
            second.expect(rtp(n))
            if n % 10 == 0 and entries(self.directory, "closed"):
                break
        self.assertEqual(self.reason(stuck), "queue_bytes")
        self.assertEqual(int(entries(self.directory, "closed")[0]["peak_bytes"]), 2408)
        source.call("TEARDOWN")
        self.closed(healthy)
        other.send(rtp(n + 1, DELTA))
        second.expect(rtp(n + 1, DELTA))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", type=Path, default=BINARY)
    BINARY = parser.parse_args().binary.resolve(strict=True)
    unittest.main(argv=[sys.argv[0]], verbosity=2)

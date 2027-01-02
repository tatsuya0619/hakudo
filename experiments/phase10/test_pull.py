"""Exercise the pull client with a loopback RTSP source and real viewers."""

import select
import socket
import struct
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

EXPERIMENTS = Path(__file__).resolve().parents[1]
sys.path.extend([str(EXPERIMENTS / "phase3"), str(EXPERIMENTS / "phase8")])
from credentials import client_context, flags, issue
from host import BINARY, entries, relay, wait_for
from wire import DELTA, SDP, SSRC, Client, block, bye, rtp

VIDEO = SDP.replace(b"No Name", b"private-title").replace(b"streamid=0", b"trackID=8")
AAC = (
    b"m=audio 0 RTP/AVP 97\r\na=control:microphone\r\na=rtpmap:97 MPEG4-GENERIC/48000/2\r\n"
    b"a=fmtp:97 mode=AAC-hbr;sizelength=13;indexlength=3;indexdeltalength=3;config=1190\r\n"
)
SESSION = "Session: private-id\r\n"
TCP = "Transport: RTP/AVP/TCP;unicast;interleaved="


def reply(n, fields="", body=b"", status="200 OK"):
    header = f"RTSP/1.0 {status}\r\nCSeq: {n}\r\n{fields}Content-Length: {len(body)}\r\n\r\n"
    return header.encode() + body


def report(channel, ssrc, seconds, tick):
    return block(channel, struct.pack("!BBHIQIII", 128, 200, 6, ssrc, seconds << 32, tick, 1, 2))


class PullTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.file = self.root / "pulls"
        self.listener = self.enterContext(socket.socket())
        self.listener.settimeout(4)
        self.listener.bind(("127.0.0.1", 0))
        self.base = f"rtsp://127.0.0.1:{self.listener.getsockname()[1]}/private-camera/"
        self.url = self.base + "stream?channel=1"
        self.file.write_text(f"/live {self.url}\n")

    def start(self, *args, listen=True):
        if listen:
            self.listener.listen()
        self.port, self.process = self.enterContext(relay(BINARY, self.root, "--pulls", self.file, *args))

    def request(self, n, method, target, session=True):
        line = self.reader.readline(4096)
        self.assertEqual(line, f"{method} {target} RTSP/1.0\r\n".encode())
        headers = {}
        while (field := self.reader.readline(4096)) != b"\r\n":
            name, value = field.decode().split(":", 1)
            headers[name.lower()] = value.strip()
        self.assertEqual(headers["cseq"], str(n))
        self.assertEqual(headers.get("session"), "private-id" if session else None)
        return headers

    def accept(self):
        connection, _ = self.listener.accept()
        self.camera = self.enterContext(connection)
        self.camera.settimeout(3)
        self.reader = self.enterContext(self.camera.makefile("rb"))
        head = self.request(1, "DESCRIBE", self.url, session=False)
        self.assertEqual(head["accept"], "application/sdp")

    def describe(self, body=VIDEO):
        head = f"Content-Type: application/sdp\r\nContent-Base: {self.base}\r\n"
        data = reply(1, head, body)
        self.camera.sendall(data[:9])
        self.camera.sendall(data[9:-10])
        self.camera.sendall(data[-10:])
        fields = self.request(2, "SETUP", self.base + "trackID=8", session=False)
        self.assertIn("interleaved=0-1", fields["transport"])

    def setup_video(self, timeout=60):
        fields = f"Session: private-id;timeout={timeout}\r\n{TCP}6-7;ssrc={SSRC:08X}\r\n"
        self.camera.sendall(reply(2, fields))

    def play(self, timeout=60, first=b""):
        self.accept()
        self.describe()
        self.setup_video(timeout)
        self.request(3, "PLAY", self.base)
        self.camera.sendall(reply(3, SESSION) + first)
        return wait_for(self.root, "pull_live")

    def retry(self, reason, count=1):
        record = wait_for(self.root, "pull_retry", count)
        self.assertEqual(record["reason"], reason)
        return int(record["delay_ms"])

    def test_failed_connect_recovers_then_bye_resets_backoff(self):
        self.start("--request-ms", 750, listen=False)
        failure = wait_for(self.root, "pull_retry")
        self.assertIn(failure["reason"], {"connect", "connect_timeout"})
        self.assertEqual(failure["delay_ms"], "1000")
        self.listener.listen()
        self.play(first=block(6, rtp(1)))
        with closing(Client(self.port)) as viewer:
            viewer.play()
            self.assertNotIn(b"private", viewer.sdp)
            self.camera.sendall(block(6, rtp(2)) + block(7, bye()))
            viewer.expect(rtp(2))
            self.assertEqual(viewer.file.read(1), b"")
        self.assertEqual(self.retry("bye", 2), 1000)
        self.assertEqual(wait_for(self.root, "source_end")["frames"], "2")
        self.assertNotIn("private", (self.root / "server.log").read_text())

    def test_keepalive_does_not_replace_rtp_or_extend_media_timeout(self):
        self.start("--publisher-ms", 1800)
        self.play(timeout=1)
        for n in (4, 5):
            self.request(n, "OPTIONS", self.base)
            self.camera.sendall(reply(n))
        self.retry("publisher_timeout")

    def test_media_does_not_extend_keepalive_deadline(self):
        self.start("--request-ms", 400)
        self.play(timeout=1)
        self.request(4, "OPTIONS", self.base)
        for seq in range(1, 31):
            self.camera.sendall(block(6, rtp(seq)))
            if select.select([self.camera], [], [], 0.05)[0]:
                break
        else:
            self.fail("incoming video kept an unanswered OPTIONS request alive")
        self.retry("keepalive_timeout")

    def play_av(self, count=1):
        self.accept()
        self.describe(VIDEO + AAC)
        self.camera.sendall(reply(2, SESSION + TCP + "3-4\r\n"))
        headers = self.request(3, "SETUP", self.base + "microphone")
        pair = headers["transport"].split("interleaved=")[1].split(";")[0]
        self.assertTrue({3, 4}.isdisjoint(map(int, pair.split("-"))))
        self.camera.sendall(reply(3, SESSION + TCP + "10-11\r\n"))
        self.request(4, "PLAY", self.base)
        self.camera.sendall(reply(4, SESSION))
        wait_for(self.root, "pull_live", count)

    def test_upstream_can_change_channel_numbers_for_both_tracks(self):
        self.start()
        self.play_av()
        with closing(Client(self.port)) as viewer, closing(Client(self.port, channel=6)) as audio:
            viewer.play()
            audio.call("DESCRIBE")
            headers, _ = audio.call("SETUP", track="/trackID=1", fields=TCP + "6-7\r\n")
            audio.session = headers["session"].split(";")[0]
            audio.ssrc = int(headers["transport"].split("ssrc=")[1], 16)
            audio.call("PLAY")
            sample = rtp(1, b"\x00\x10\x00\x18abc", payload_type=97, ssrc=SSRC + 1)
            self.camera.sendall(block(3, rtp(1)) + block(10, sample))
            viewer.expect(rtp(1))
            audio.expect(sample)

    def audio_offset(self, viewer):
        viewer.channel = 0
        video = viewer.read_block(report=True)
        viewer.channel = 2
        audio = viewer.read_block(report=True)
        self.assertEqual((video[1], audio[1]), (200, 200))
        self.assertEqual(video[8:16], audio[8:16])
        return int.from_bytes(audio[16:20], "big") - int.from_bytes(video[16:20], "big") * 48000 / 90000

    def setup_av(self, viewer):
        viewer.call("DESCRIBE")
        viewer.setup(False)
        viewer.call("SETUP", track="/trackID=1", fields=TCP + "2-3\r\n")
        viewer.call("PLAY")

    def test_paired_viewer_tracks_small_corrections_without_following_clock_jumps(self):
        self.start("--rtcp-ms", 250)
        self.play_av()
        with closing(Client(self.port)) as viewer:
            self.setup_av(viewer)
            start = 1200
            self.camera.sendall(report(4, SSRC, 100, 0) + report(11, SSRC + 1, 100, start))
            last = self.audio_offset(viewer)
            self.assertAlmostEqual(last, start, delta=1)
            sample = rtp(1, b"\x00\x10\x00\x18abc", payload_type=97, ssrc=SSRC + 1, timestamp=1024)
            self.camera.sendall(block(3, rtp(1)) + block(10, sample))
            for channel, packet in ((0, rtp(1)), (2, sample)):
                viewer.channel = channel
                data = viewer.read_block()
                self.assertEqual((data[:8], data[12:]), (packet[:8], packet[12:]))

            # Reproduce the 452 ms discontinuity and the 9 ms adjustment seen on loopback.
            for seconds, change in ((110, 21714), (120, -21714)):
                tick = start + (seconds - 100) * 48000 + change
                self.camera.sendall(report(11, SSRC + 1, seconds, tick))
                self.assertAlmostEqual(self.audio_offset(viewer), start, delta=1)

            self.camera.sendall(report(11, SSRC + 1, 130, start + 30 * 48000 + 434))
            for _ in range(11):
                current = self.audio_offset(viewer)
                self.assertLessEqual(abs(current - last), 96 + 2)  # 2 ms plus rounding at both ends
                last = current
            self.assertAlmostEqual(last, start + 434, delta=1)

            # The source advances both tracks together, by 81 ms and 79 ms respectively.
            self.camera.sendall(
                report(4, SSRC, 140, 40 * 90000 + 81 * 90)
                + report(11, SSRC + 1, 140, start + 40 * 48000 + 434 + 79 * 48)
            )
            for _ in range(3):
                last = self.audio_offset(viewer)
            self.assertAlmostEqual(last, start + 434 - 2 * 48, delta=2)

    def test_clock_choice_is_per_pull_and_resets_after_reconnect(self):
        self.file.write_text(f"/live {self.url} clock=arrival\n/other {self.url} clock=sender\n")
        self.start("--rtcp-ms", 200)
        for generation, stamp in enumerate((0, 48000)):
            sources = []
            for number in (1, 2):
                self.play_av(2 * generation + number)
                sources.append((self.camera, self.reader))

            group = struct.pack("!H", 24 * 16) + b"\x00\x08" * 24 + b"a" * 24
            sample = rtp(1, group, payload_type=97, ssrc=SSRC + 1, timestamp=stamp)
            for camera, reader in sources:
                camera.sendall(
                    block(3, rtp(1, timestamp=0)) + block(10, sample)
                    + report(4, SSRC, 100, 0) + report(11, SSRC + 1, 100, 1200)
                )
                self.expect_feedback(reader, 4, SSRC, 100)
                self.expect_feedback(reader, 11, SSRC + 1, 100)

            with closing(Client(self.port)) as estimated, closing(Client(self.port, path="/other")) as sender:
                self.setup_av(estimated)
                self.setup_av(sender)
                self.assertAlmostEqual(self.audio_offset(estimated), stamp + 24 * 1024, delta=80 * 48)
                self.assertAlmostEqual(self.audio_offset(sender), 1200, delta=1)
            if generation == 0:
                for camera, _ in sources:
                    camera.shutdown(socket.SHUT_RDWR)
                wait_for(self.root, "pull_retry", 2)

    def test_setup_validates_session_and_remapped_pairs_before_play(self):
        self.start()
        self.accept()
        self.describe(VIDEO + AAC)
        self.setup_video()
        self.request(3, "SETUP", self.base + "microphone")
        self.camera.sendall(reply(3, SESSION + TCP + "7-8\r\n"))
        self.assertEqual(self.retry("pull_transport"), 1000)
        self.accept()
        self.describe()
        self.setup_video()
        self.request(3, "PLAY", self.base)
        self.camera.sendall(reply(3, "Session: changed\r\n"))
        self.assertEqual(self.retry("pull_session", 2), 2000)
        self.assertEqual(entries(self.root, "pull_live"), [])

    def test_keepalive_between_media_blocks_and_teardown_on_shutdown(self):
        self.start()
        self.play(timeout=1)
        with closing(Client(self.port)) as viewer:
            viewer.play()
            self.request(4, "OPTIONS", self.base)
            self.camera.sendall(block(6, rtp(4)) + reply(4, SESSION) + block(6, rtp(5, DELTA)))
            viewer.expect(rtp(4), rtp(5, DELTA))
            self.process.terminate()
            self.request(5, "TEARDOWN", self.base)
        self.assertEqual(self.process.wait(timeout=3), 0)
        self.assertEqual(entries(self.root, "pull_retry"), [])

    def expect_feedback(self, reader, channel, ssrc, seconds):
        magic, actual, size = struct.unpack("!BBH", reader.read(4))
        self.assertEqual((magic, actual), (36, channel))
        received = reader.read(size)
        self.assertEqual(received[:2], b"\x81\xc9")
        self.assertEqual(int.from_bytes(received[8:12], "big"), ssrc)
        self.assertEqual(int.from_bytes(received[24:28], "big"), seconds << 16)

    def test_receiver_report_uses_the_upstream_ssrc_and_channel(self):
        self.start("--rtcp-ms", 100)
        self.play(first=block(6, rtp(1)) + report(7, SSRC, 7, 3000))
        self.expect_feedback(self.reader, 7, SSRC, 7)

    def test_protected_view_requires_grant_and_reports_the_local_id(self):
        keys = self.root / "keys"
        issue(keys)
        self.start(*flags(keys), "--health-ms", 100)
        live = self.play()
        self.assertEqual(live["path_id"], "1")
        with closing(Client(self.port, tls=client_context(keys, "other"))) as denied:
            denied.call("DESCRIBE", 403)
        with closing(Client(self.port, tls=client_context(keys, "publisher"))) as source:
            source.call("ANNOUNCE", 455, body=SDP)
        with closing(Client(self.port, tls=client_context(keys, "viewer"))) as viewer:
            viewer.play()
            self.camera.sendall(block(6, rtp(3)))
            viewer.expect(rtp(3))
        self.assertEqual(wait_for(self.root, "health")["path_id"], "1")

    def test_silent_upstream_does_not_block_a_local_publisher(self):
        self.start("--request-ms", 500)
        self.accept()
        self.camera.sendall(b"RTSP/1.0 200")
        with closing(Client(self.port, path="/other")) as source, closing(Client(self.port, path="/other")) as viewer:
            source.publish()
            viewer.play()
            source.send(rtp(1))
            viewer.expect(rtp(1))
            self.retry("request_timeout")
            source.send(rtp(2, DELTA))
            viewer.expect(rtp(2, DELTA))

    def test_reply_must_match_the_request(self):
        self.start()
        self.accept()
        self.camera.sendall(reply(2))
        self.retry("pull_sequence")
        self.assertEqual(entries(self.root, "pull_live"), [])

    def test_no_viewer_before_play_and_no_delta_before_the_first_keyframe(self):
        self.start()
        self.accept()
        self.describe()
        self.setup_video()
        self.request(3, "PLAY", self.base)
        with closing(Client(self.port)) as waiting:
            waiting.call("DESCRIBE", 404)
        self.camera.sendall(reply(3, SESSION))
        wait_for(self.root, "pull_live")
        with closing(Client(self.port)) as viewer:
            viewer.play()
            self.camera.sendall(block(6, rtp(1, DELTA)) + block(6, rtp(2)))
            viewer.expect(rtp(2))

    def test_redirect_and_auth_challenge_retry_the_original_source(self):
        self.start()
        self.accept()
        self.camera.sendall(reply(1, f"Location: {self.base}other\r\n", status="302 Found"))
        self.assertEqual(self.retry("pull_status"), 1000)
        self.accept()
        self.camera.sendall(reply(1, 'WWW-Authenticate: Basic realm="private"\r\n', status="401 Unauthorized"))
        self.assertEqual(self.retry("pull_status", 2), 2000)
        self.assertEqual([row["status"] for row in entries(self.root, "closed")], ["302", "401"])
        self.assertNotIn("private", (self.root / "server.log").read_text())

    def test_upstream_never_selects_a_different_authority(self):
        self.start()
        self.accept()
        self.camera.sendall(reply(1, "Content-Base: rtsp://10.0.0.9/other/\r\nContent-Type: application/sdp\r\n", VIDEO))
        self.retry("pull_control")
        self.assertEqual(self.reader.read(1), b"")

    def test_upstream_cannot_submit_requests(self):
        self.start()
        self.accept()
        self.camera.sendall(b"OPTIONS * RTSP/1.0\r\nCSeq: 1\r\n\r\n")
        self.retry("pull_response")
        self.assertEqual(self.reader.read(1), b"")

    def test_pull_budget_leaves_one_viewer_slot(self):
        args = ("--max-connections", 2, "--stream-bytes", 1500000, "--pulls", self.file)
        with relay(BINARY, self.root, *args):
            ready = entries(self.root, "ready")[0]
        table = (int(ready["path_slots"]) - 1) * int(ready["path_size"])
        peer = 2048 + int(ready["queue_slots"]) * int(ready["slot_size"]) + int(ready["control_bytes"])
        minimum = int(ready["bytes"]) - table + peer
        limited = (*args, "--process-bytes")
        result = subprocess.run(
            [BINARY, "--port", "0", *map(str, limited), str(minimum - 1)], capture_output=True, timeout=2,
        )
        self.assertEqual(result.returncode, 2)
        self.assertNotIn(b"event=ready", result.stdout)
        self.start("--max-connections", 2, "--stream-bytes", 1500000, "--process-bytes", minimum)
        self.play()
        with closing(Client(self.port)) as viewer:
            viewer.play()
            self.camera.sendall(block(6, rtp(1)))
            viewer.expect(rtp(1))

    def test_invalid_configuration_fails_before_readiness(self):
        def reject(*args):
            result = subprocess.run(
                [BINARY, "--port", "0", "--pulls", self.file, *args], capture_output=True, timeout=3,
            )
            self.assertEqual(result.returncode, 2)
            self.assertNotIn(b"event=ready", result.stdout)
            self.assertNotIn(b"private-camera", result.stdout + result.stderr)
            self.assertNotIn(b"user:private", result.stdout + result.stderr)

        reject("--max-connections", "1")
        reject("--pulls", self.file)
        reject("--stream-bytes", "1500000", "--process-bytes", "3400000")
        keys = self.root / "keys"
        issue(keys)
        for text in ("", f"/bad {self.url}\n/bad {self.url}", f"/live {self.url} junk",
                     f"/live {self.url} clock=auto", f"/live {self.url} clock=sender clock=arrival",
                     "/live rtsp://user:private@10.0.0.2/abc", "/live rtsp://example.invalid/path",
                     "/live rtsp://192.0.2.12/live", "/live rtsps://127.0.0.1/live", "/live rtsp:///live",
                     "/live rtsp://:554/x", "/live rtsp://127.0.0.1:/x", "#" * 65537):
            self.file.write_text(text)
            reject()
        self.file.write_text(f"/missing {self.url}")
        reject(*flags(keys))
        self.file.unlink()
        reject()

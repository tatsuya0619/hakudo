"""Check the interleaved H.264 and AAC wire contract on loopback."""

import resource
import struct
import sys
import tempfile
import time
import unittest
from pathlib import Path

EXPERIMENTS = Path(__file__).resolve().parents[1]
sys.path.extend([str(EXPERIMENTS / "phase3"), str(EXPERIMENTS / "phase8")])
from credentials import client_context, flags, issue
from host import BINARY, entries, relay, wait_for
from wire import DELTA, KEY, SDP, SSRC, Client, block, bye, rtp


VIDEO, AUDIO = 0, 1
PUBLISH = (6, 2)
VIEW = (4, 10)
AUDIO_SSRC = 0x50607080
AAC = (
    b"m=audio 0 RTP/AVP 97\r\na=rtpmap:97 MPEG4-GENERIC/48000/2\r\n"
    b"a=fmtp:97 profile-level-id=1;mode=AAC-hbr;sizelength=13;indexlength=3;"
    b"indexdeltalength=3; config=119056E500\r\na=control:streamid=1\r\n"
)


def offer(audio_first):
    if not audio_first:
        return SDP + AAC
    session, _, video = SDP.partition(b"m=video")
    audio = AAC.replace(b"97", b"96").replace(b"streamid=1", b"streamid=0")
    video = video.replace(b"96", b"97").replace(b"streamid=0", b"streamid=1")
    return session + audio + b"m=video" + video


def video(seq, *args, **kwargs):
    return VIDEO, rtp(seq, *args, **kwargs)


def audio(seq, data=b"abc", *, total=None, marker=True, timestamp=None, pt=97, ssrc=AUDIO_SSRC):
    # Each fragment repeats the complete access unit's size in its 13-bit AU-size field.
    header = struct.pack("!HH", 16, (len(data) if total is None else total) << 3)
    stamp = seq * 1024 if timestamp is None else timestamp
    return AUDIO, rtp(seq, header + data, timestamp=stamp, marker=marker, payload_type=pt, ssrc=ssrc)


def clock_pair():
    return b"".join(
        block(ch + 1, struct.pack("!BBHIQIII", 128, 200, 6, ssrc, 7 << 32, 0, 0, 0))
        for ch, ssrc in zip(PUBLISH, (SSRC, AUDIO_SSRC), strict=True)
    )


def send(source, *packets):
    source.socket.sendall(b"".join(block(PUBLISH[track], data) for track, data in packets))


def expect(viewer, *packets):
    for track, data in packets:
        viewer.channel = VIEW[track]
        viewer.ssrc = viewer.outputs[track]
        viewer.expect(data)


class AudioRelay(unittest.TestCase):
    def start(self, *flags):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.port, _ = self.enterContext(relay(BINARY, self.directory, *flags))

    def client(self, *, tls=None, path="/live", rcvbuf=None):
        peer = Client(self.port, tls=tls, path=path, rcvbuf=rcvbuf)
        self.addCleanup(peer.close)
        return peer

    def setup_track(self, peer, track, channel, *, record=False, status=200, session=None):
        target = f"/streamid={track}" if record else f"/trackID={track}"
        pair = f"interleaved={channel}-{channel + 1}"
        mode = ';mode="RECORD"' if record else ""
        fields = f"Transport: RTP/AVP/TCP;unicast;{pair}{mode}\r\n"
        headers, _ = peer.call("SETUP", status, track=target, fields=fields, session=session)
        if status != 200:
            return
        peer.session = headers["session"].split(";")[0]
        self.assertTrue(peer.session)
        transport = headers["transport"].split(";")
        self.assertIn(pair, transport)
        if not record:
            value, = [item[5:] for item in transport if item.startswith("ssrc=")]
            self.assertRegex(value, r"^[a-fA-F0-9]{8}$")
            return int(value, 16)

    def publish(self, audio_first=False, *, tls=None):
        peer = self.client(tls=tls)
        peer.call("ANNOUNCE", body=offer(audio_first))
        for track in (VIDEO, AUDIO):
            streamid = 1 - track if audio_first else track
            self.setup_track(peer, streamid, PUBLISH[track], record=True)
        peer.call("RECORD")
        return peer

    def play(self, *tracks, tls=None, rcvbuf=None):
        peer = self.client(tls=tls, rcvbuf=rcvbuf)
        _, peer.sdp = peer.call("DESCRIBE")
        peer.outputs = {track: self.setup_track(peer, track, VIEW[track]) for track in tracks}
        peer.call("PLAY", track="/")
        return peer

    def test_record_needs_both_tracks_in_one_session_on_distinct_channels(self):
        self.start()
        for second, channel, session, status in (
            (1, 2, "", 454),
            (1, 7, None, 461),
            (1, 5, None, 461),
            (0, 2, None, 455),
            (None, None, None, 455),
        ):
            with self.subTest(track=second, channel=channel, session=session):
                source = self.client()
                source.call("ANNOUNCE", body=offer(False))
                self.setup_track(source, 0, 6, record=True)
                if second is None:
                    source.call("RECORD", status)
                else:
                    self.setup_track(source, second, channel, record=True, status=status, session=session)
                self.assertEqual(source.file.read(1), b"")

    def test_second_setup_rechecks_the_role_and_path_grant(self):
        keys = Path(self.enterContext(tempfile.TemporaryDirectory()))
        issue(keys)
        self.start(*flags(keys))
        source = self.publish(tls=client_context(keys, "publisher"))
        view = client_context(keys, "viewer")
        sound = self.play(AUDIO, tls=view)
        for path, target, mode in (("/other", "trackID", ""), ("/live", "streamid", ";mode=record")):
            peer = self.client(tls=view)
            peer.call("DESCRIBE")
            self.setup_track(peer, VIDEO, 0)
            peer.url = peer.url.replace("/live", path)
            fields = f"Transport: RTP/AVP/TCP;unicast;interleaved=2-3{mode}\r\n"
            headers, body = peer.call("SETUP", 403, track=f"/{target}=1", fields=fields)
            self.assertEqual(headers, {"cseq": str(peer.cseq), "content-length": "0"})
            self.assertFalse(body)
            self.assertEqual(peer.file.read(1), b"")
        send(source, audio(1))
        expect(sound, audio(1))

    def test_video_only_rejects_a_second_track_and_unsupported_audio_never_reserves_the_path(self):
        self.start()
        opus = b"m=audio 0 RTP/AVP 97\r\na=rtpmap:97 opus/48000/2\r\na=control:streamid=1\r\n"
        self.client().call("ANNOUNCE", 415, body=SDP + opus)
        source = self.client().publish()
        viewer = self.client()
        viewer.call("DESCRIBE")
        self.setup_track(viewer, AUDIO, 0, status=404)
        normal = self.client().play()
        source.send(rtp(1))
        normal.expect(rtp(1))

    def test_audio_first_offer_and_independent_subscriptions(self):
        self.start()
        source = self.publish(audio_first=True)
        incomplete = self.client()
        incomplete.call("DESCRIBE")
        self.setup_track(incomplete, AUDIO, 0)
        self.setup_track(incomplete, VIDEO, 2, session="", status=454)

        both = self.play(AUDIO, VIDEO)
        picture, sound = self.play(VIDEO), self.play(AUDIO)
        _, h264, aac = both.sdp.split(b"\r\nm=")
        self.assertTrue(h264.startswith(b"video 0 RTP/AVP 97\r\n"))
        self.assertIn(b"a=control:trackID=0", h264)
        self.assertTrue(aac.startswith(b"audio 0 RTP/AVP 96\r\n"))
        self.assertIn(b"a=control:trackID=1", aac)
        self.assertIn(b"a=rtpmap:96 mpeg4-generic/48000/2", aac.lower())
        self.assertTrue(aac.lower().endswith(b"config=1190\r\n"))
        self.assertNotEqual(both.outputs[VIDEO], both.outputs[AUDIO])
        self.assertEqual(both.outputs, picture.outputs | sound.outputs)
        key = video(3, payload_type=97)
        before, after = audio(2, pt=96), audio(3, pt=96)
        delta = video(4, DELTA, payload_type=97)
        send(source, before, key, after, delta)
        expect(both, key, after, delta)
        expect(sound, before, after)
        expect(picture, key, delta)
        for peer in (picture, sound):
            peer.call("GET_PARAMETER")

    def test_mid_idr_join_and_video_damage_gate_only_viewers_waiting_for_video(self):
        self.start()
        source = self.publish()
        sound = self.play(AUDIO)
        send(source, video(1, b"\x7c\x85\x80", marker=False))
        source.call("GET_PARAMETER")
        both = self.play(VIDEO, AUDIO)
        tail = video(2, b"\x7c\x45\x01", timestamp=3000)
        send(source, audio(1), tail, video(3, DELTA), audio(2), video(4), audio(3))
        expect(both, video(4), audio(3))
        expect(sound, audio(1), audio(2), audio(3))

        broken = video(5, b"\x7c\x81\x80", marker=False)
        end = video(7, b"\x7c\x41\x01", timestamp=15000)
        send(source, broken, end, audio(4), video(8, DELTA), audio(5), video(9), audio(6))
        expect(both, video(9), audio(6))
        expect(sound, audio(4), audio(5), audio(6))

    def test_audio_loss_and_duplicate_leave_a_partial_picture_intact(self):
        self.start("--health-ms", 100)
        source = self.publish()
        both = self.play(VIDEO, AUDIO)
        start = video(2, b"\x7c\x81\x80", marker=False)
        end = video(3, b"\x7c\x41\x01", timestamp=6000)
        first = audio(65534, timestamp=0xFFFFFF00)
        next_au = audio(0, timestamp=0x700)
        late = audio(65535, timestamp=0x300)
        send(source, video(1), first, start, next_au, next_au, late, end, audio(1, timestamp=0xB00))
        expect(both, video(1), first, next_au, start, end, audio(1, timestamp=0xB00))
        count = len(entries(self.directory, "audio_health"))
        snapshot = wait_for(self.directory, "audio_health", count + 1)
        picture = entries(self.directory, "health")[-1]
        self.assertEqual(snapshot["gen"], picture["gen"])
        self.assertEqual((picture["frames"], picture["missing"]), ("2", "0"))
        fields = ("rtp", "aus", "missing", "duplicate", "late", "damaged", "incomplete")
        self.assertEqual([int(snapshot[k]) for k in fields], [5, 3, 1, 1, 1, 0, 0])

    def test_forward_only_complete_audio_units_and_recover_without_an_idr(self):
        self.start()
        source = self.publish()
        both = self.play(VIDEO, AUDIO)
        send(source, video(1))
        expect(both, video(1))
        fragments = (
            audio(1, b"abc", total=9, marker=False, timestamp=1024),
            audio(2, b"def", total=9, marker=False, timestamp=1024),
            audio(3, b"ghi", total=9, timestamp=1024),
        )
        send(source, *fragments[:2], video(2, DELTA))
        expect(both, video(2, DELTA))
        send(source, fragments[2])
        expect(both, *fragments)

        send(
            source,
            audio(4, total=9, marker=False, timestamp=2048),
            audio(6, total=9, timestamp=2048),
            audio(7, total=9, marker=False, timestamp=3072),
            audio(8, total=8, marker=False, timestamp=3072),
            audio(9, total=9, timestamp=3072),
            audio(10, timestamp=4096),
            video(3, DELTA),
        )
        expect(both, audio(10, timestamp=4096), video(3, DELTA))
        payload = struct.pack("!HHH", 32, 3 << 3, 4 << 3) + b"abcdefg"
        packed = AUDIO, rtp(11, payload, timestamp=5120, payload_type=97, ssrc=AUDIO_SSRC)
        send(source, packed)
        expect(both, packed)

    def test_no_join_mid_audio_fragment_and_no_unbounded_group(self):
        self.start()
        source = self.publish()
        send(source, audio(1, total=6, marker=False))
        source.call("GET_PARAMETER")
        sound = self.play(AUDIO)
        send(source, audio(2, total=6, timestamp=1024), audio(3))
        expect(sound, audio(3))
        for count in (64, 65):
            packets = [audio(i + count * 100, b"x", total=count, timestamp=count * 1024,
                             marker=i == count - 1) for i in range(count)]
            send(source, *packets)
            if count == 64:
                expect(sound, *packets)
        send(source, audio(6600))
        expect(sound, audio(6600))
        source.call("TEARDOWN")
        end = wait_for(self.directory, "source_end")
        self.assertEqual((end["audio_aus"], end["audio_damaged"]), ("4", "1"))

    def test_group_limit_charges_rtp_padding_and_interleaved_headers(self):
        self.start()
        source = self.publish()
        sound = self.play(AUDIO)
        for group in (0, 1):
            packets = []
            for fragment in range(64):
                _, packet = audio(64 * group + fragment, b"x", total=64, timestamp=group * 1024,
                                  marker=fragment == 63)
                padding = 256 - 4 - len(packet) + (group == 1 and fragment == 63)
                padded = bytes([packet[0] | 32]) + packet[1:] + bytes(padding - 1) + bytes([padding])
                packets.append((AUDIO, padded))
            self.assertEqual(sum(4 + len(packet) for _, packet in packets), 16384 + group)
            send(source, *packets)
            if group == 0:
                expect(sound, *packets)
        send(source, audio(128, timestamp=2048))
        expect(sound, audio(128, timestamp=2048))
        source.call("TEARDOWN")
        row = wait_for(self.directory, "source_end")
        self.assertEqual((row["audio_aus"], row["audio_damaged"]), ("2", "1"))

    def test_deferred_audio_reaches_every_subscriber_once_between_video_fragments(self):
        self.start()
        source = self.publish()
        viewers = [self.play(VIDEO, AUDIO) for _ in range(17)]
        parts = [audio(i, b"x", total=64, timestamp=1024, marker=i == 64) for i in range(1, 65)]
        start = video(2, b"\x7c\x85\x80", marker=False)
        end = video(3, b"\x7c\x45\x01", timestamp=6000)
        send(source, video(1), start, *parts, end, audio(65))
        for peer in viewers:
            expect(peer, video(1), *parts, start, end, audio(65))

    def test_1000_mixed_subscriptions_keep_track_selection_during_fanout(self):
        soft, _ = resource.getrlimit(resource.RLIMIT_NOFILE)
        if soft != resource.RLIM_INFINITY and soft < 1065:
            self.skipTest("requires ulimit -n >= 1065")
        self.start("--publisher-ms", 60000, "--rtcp-ms", 60000)
        source = self.publish()
        choices = ((VIDEO, AUDIO), (VIDEO,), (AUDIO, VIDEO), (AUDIO,))
        viewers = [self.play(*choices[i % 4]) for i in range(1000)]
        before = audio(1)
        idr, delta = video(1), video(2, DELTA)
        parts = [audio(i, total=9, timestamp=2048, marker=i == 4) for i in (2, 3, 4)]
        send(source, before, idr, *parts, delta)
        for viewer in viewers:
            if VIDEO not in viewer.outputs:
                expect(viewer, before, *parts)
            elif AUDIO not in viewer.outputs:
                expect(viewer, idr, delta)
            else:
                expect(viewer, idr, *parts, delta)
        source.call("TEARDOWN")
        for viewer in viewers:
            self.assertEqual(viewer.file.read(1), b"")
        self.assertEqual(wait_for(self.directory, "idle")["closed"], "1001")

    def test_blocked_viewer_shares_one_bounded_queue_and_can_rejoin(self):
        self.start("--send-buffer", 4096, "--queue-packets", 8, "--queue-ms", 1000)
        source = self.publish()
        fast = self.play(AUDIO, VIDEO)
        slow = self.play(VIDEO, AUDIO, rcvbuf=4096)
        for n in range(1, 751):
            pair = video(n, KEY + bytes(1186)), audio(n, bytes(1184))
            send(source, *pair)
            expect(fast, *pair)
            if n % 5 == 0 and entries(self.directory, "closed"):
                break
        closed = wait_for(self.directory, "closed")
        self.assertEqual((int(closed["port"]), closed["reason"]), (slow.port, "queue_packets"))
        self.assertEqual((int(closed["pending"]), int(closed["peak_bytes"])), (8, 8 * 1204))
        reconnected = self.play(VIDEO, AUDIO)
        early = audio(n + 1), video(n + 1, DELTA)
        fresh = video(n + 2), audio(n + 2)
        send(source, *early, *fresh)
        expect(fast, *early, *fresh)
        expect(reconnected, *fresh)

    @unittest.skipUnless(sys.platform == "darwin", "experimental resync uses macOS socket counters")
    def test_slow_audio_only_viewer_resumes_on_a_whole_unit_without_a_keyframe(self):
        self.start("--resync", 1, "--send-buffer", 8192, "--queue-packets", 8, "--queue-ms", 2000)
        source = self.publish()
        fast = self.play(VIDEO, AUDIO)
        slow = self.play(AUDIO, rcvbuf=4096)
        send(source, video(1))
        expect(fast, video(1))
        groups = 150
        for i in range(groups):
            first = audio(i * 2, bytes(1184), total=2368, marker=False, timestamp=i * 1024)
            last = audio(i * 2 + 1, bytes(1184), total=2368, timestamp=i * 1024)
            send(source, first, last)
            expect(fast, first, last)
        slow.socket.sendall(slow.request("GET_PARAMETER"))
        slow.channel, slow.ssrc = VIEW[AUDIO], slow.outputs[AUDIO]
        received, previous = 0, -1
        while slow.file.peek(1)[:1] == b"$":
            packet = slow.read_block()
            seq = struct.unpack_from("!H", packet, 2)[0]
            self.assertEqual((seq % 2, packet[1] >> 7), (0, 0))
            self.assertGreater(seq, previous)
            slow.expect(audio(seq + 1, bytes(1184), total=2368, timestamp=seq // 2 * 1024)[1])
            previous = seq
            received += 1
        slow.reply()
        self.assertTrue(0 < received < groups)
        fresh = audio(groups * 2, timestamp=groups * 1024)
        send(source, video(2, DELTA), fresh)
        expect(fast, video(2, DELTA), fresh)
        expect(slow, fresh)
        slow.call("TEARDOWN")
        row = wait_for(self.directory, "closed")
        self.assertEqual((int(row["port"]), row["reason"]), (slow.port, "teardown"))
        self.assertEqual((row["skipped"], row["resumes"]), ("0", "0"))
        self.assertEqual(int(row["audio_skipped"]), groups - received)

    def test_pressure_retries_a_fragment_once_with_a_pending_picture(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        with relay(BINARY, root):
            layout = wait_for(root, "ready")
        start = video(2, b"\x7c\x81\x80", marker=False)
        end = video(3, b"\x7c\x41\x01", timestamp=6000)
        first, last = audio(1, total=6, marker=False), audio(2, total=6, timestamp=1024)
        cost = sum(len(packet) + int(layout["overhead"]) for _, packet in (start, first, last))
        cap = int(layout["stream"]) + 3 * 128 * int(layout["slot_size"]) + cost - 1
        self.start("--stream-bytes", cap)
        source = self.publish()
        both = self.play(VIDEO, AUDIO)
        extra = self.client()
        extra.call("DESCRIBE")
        send(source, video(1), start, first, last, end)
        expect(both, video(1), first, last, start, end)
        self.assertEqual(extra.file.read(1), b"")
        self.assertEqual(wait_for(self.directory, "closed")["reason"], "stream_pressure")
        source.call("TEARDOWN")
        row = wait_for(self.directory, "source_end")
        self.assertEqual((row["audio_rtp"], row["audio_aus"], row["frames"]), ("2", "1", "2"))

    def test_bad_audio_ends_only_its_publication_and_reader_reports_stay_private(self):
        self.start()
        source = self.publish()
        sound = self.play(AUDIO)
        both = self.play(VIDEO, AUDIO)
        other = self.client(path="/other").publish()
        observer = self.client(path="/other").play()
        send(source, video(1), audio(1))
        expect(sound, audio(1))
        expect(both, video(1), audio(1))
        sound.socket.sendall(block(VIEW[AUDIO] + 1, bye(33)))
        self.assertEqual(sound.file.read(1), b"")
        send(source, audio(2))
        expect(both, audio(2))
        send(source, audio(3, ssrc=AUDIO_SSRC + 1))
        self.assertEqual(both.file.read(1), b"")
        self.assertEqual(self.client().call("DESCRIBE", 404)[1], b"")
        source = self.publish()
        send(source, audio(1, pt=96))
        self.assertEqual(source.file.read(1), b"")
        other.send(rtp(1))
        observer.expect(rtp(1))
        reasons = {int(row["port"]): row["reason"] for row in entries(self.directory, "closed")}
        self.assertEqual(reasons[sound.port], "bye")
        self.assertIn("invalid_rtp", reasons.values())
        self.assertEqual(reasons[source.port], "payload_type_mismatch")

    def test_reusing_the_path_releases_partial_units_and_starts_new_clocks(self):
        self.start()
        source = self.publish()
        old = self.play(VIDEO, AUDIO)
        send(source, video(1), audio(1), video(2, b"\x7c\x85\x80", marker=False),
             audio(2, total=6, marker=False))
        expect(old, video(1), audio(1))
        source.call("TEARDOWN")
        self.assertEqual(old.file.read(1), b"")
        wait_for(self.directory, "idle")
        source = self.publish()
        new = self.play(VIDEO, AUDIO)
        self.assertNotEqual(old.session, new.session)
        for track in (VIDEO, AUDIO):
            self.assertNotEqual(old.outputs[track], new.outputs[track])
        fresh = video(1, ssrc=101), audio(1, b"new", ssrc=102)
        send(source, *fresh)
        expect(new, *fresh)

    def reports(self, peer, channels, kind):
        tracks = {channel + 1: track for track, channel in enumerate(channels)}
        result = {}
        for _ in tracks:
            tag, channel, size = struct.unpack("!BBH", peer.file.read(4))
            self.assertEqual(tag, 36)
            track = tracks[channel]
            self.assertNotIn(track, result)
            data = peer.file.read(size)
            self.assertEqual(len(data), size)
            self.assertEqual(data[1], kind)
            result[track] = data
        return result

    def test_known_clocks_reach_a_joining_viewer_while_both_tracks_are_idle(self):
        self.start("--queue-packets", 1)
        source = self.publish()
        source.socket.sendall(clock_pair())
        source.call("GET_PARAMETER")
        peer = self.play(AUDIO, VIDEO)
        peer.socket.settimeout(0.7)
        initial = self.reports(peer, VIEW, 200)
        clocks = []
        for track, rate in ((VIDEO, 90000), (AUDIO, 48000)):
            ntp, stamp, packets, octets = struct.unpack_from("!QIII", initial[track], 8)
            self.assertEqual((packets, octets), (0, 0))
            clocks.append(ntp / 2**32 - stamp / rate)
        self.assertAlmostEqual(*clocks, delta=0.001)

    def test_first_reports_share_a_tiny_queue_with_a_ready_idr(self):
        for slots in (1, 2):
            with self.subTest(slots=slots):
                self.start("--queue-packets", slots)
                source = self.publish()
                both = self.play(VIDEO, AUDIO)
                source.socket.sendall(clock_pair() + block(PUBLISH[VIDEO], rtp(1)))
                self.reports(both, VIEW, 200)
                expect(both, video(1))
                send(source, audio(1))
                expect(both, audio(1))

    def test_reports_use_per_track_counts_and_preserve_the_common_sender_clock(self):
        self.start("--rtcp-ms", 400)
        source = self.publish()
        both = self.play(AUDIO, VIDEO)
        origin = ((int(time.time()) + 2208988800) & 0xFFFFFFFF) << 32
        base = (0xFFFFFFF0, 0xFFFFFF00)
        ntp = (origin, origin + (1 << 30))
        upstream = (SSRC, AUDIO_SSRC)
        for track in (AUDIO, VIDEO):
            stamp = base[track] + (12000 if track == AUDIO else 0)
            sr = struct.pack("!BBHIQIII", 128, 200, 6, upstream[track], ntp[track], stamp & 0xFFFFFFFF, 0, 0)
            source.socket.sendall(block(PUBLISH[track] + 1, sr))
            if track == AUDIO:
                source.call("GET_PARAMETER")
                time.sleep(0.06)

        initial = self.reports(both, VIEW, 200)
        for track in (VIDEO, AUDIO):
            self.assertEqual(struct.unpack_from("!I", initial[track], 4)[0], both.outputs[track])
            self.assertEqual(struct.unpack_from("!II", initial[track], 20), (0, 0))
        packets = (
            video(65535, timestamp=base[VIDEO]), audio(65534, timestamp=base[AUDIO] + 6000),
            video(0, DELTA, timestamp=base[VIDEO] + 3000), audio(0, timestamp=base[AUDIO] + 8048),
            audio(1, timestamp=base[AUDIO] + 9072),
        )
        send(source, *packets)
        expect(both, *packets)
        rr = self.reports(source, PUBLISH, 201)
        sr = self.reports(both, VIEW, 200)
        origins = []
        for track, rate in ((VIDEO, 90000), (AUDIO, 48000)):
            self.assertEqual(struct.unpack_from("!II", rr[track], 4), (both.outputs[track], upstream[track]))
            self.assertEqual(int.from_bytes(rr[track][13:16], "big"), (0, 1)[track])
            self.assertEqual(struct.unpack_from("!I", rr[track], 16)[0], (65536, 65537)[track])
            self.assertEqual(struct.unpack_from("!I", rr[track], 24)[0], (ntp[track] >> 16) & 0xFFFFFFFF)
            ssrc, wall, stamp, count, octets = struct.unpack_from("!IQIII", sr[track], 4)
            self.assertEqual(ssrc, both.outputs[track])
            media = [data for index, data in packets if index == track]
            self.assertEqual((count, octets), (len(media), sum(len(data) - 12 for data in media)))
            ticks = ((stamp - base[track] + 2**31) % 2**32) - 2**31
            origins.append((wall - origin) / 2**32 - ticks / rate)
            feedback = struct.pack("!BBHII", 129, 201, 7, 100 + track, ssrc) + bytes(20)
            both.socket.sendall(block(VIEW[track] + 1, feedback))
        self.assertAlmostEqual(*origins, delta=0.001)
        both.call("GET_PARAMETER")


if __name__ == "__main__":
    unittest.main(verbosity=2)

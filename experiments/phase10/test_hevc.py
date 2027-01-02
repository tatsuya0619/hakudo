"""Check video routing, recovery and source replacement over interleaved TCP."""

import sys
import tempfile
import unittest
from base64 import b64decode
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / "phase3"))
from host import BINARY, entries, relay, wait_for
from wire import DELTA, SDP, Client, rtp

VPS = b"QAEMAf//AWAAAAMAkAAAAwAAAwA/lZQJ"
SPS = b"QgEBAWAAAAMAkAAAAwAAAwA/oAUCAXHy5ZWVKTC8BaAgAAADACAAAAMDwQ=="
PPS = b"RAHAc8CJ"
HEVC = (
    SDP.split(b"m=video")[0]
    + b"m=video 0 RTP/AVP 96\r\na=rtpmap:96 H265/90000\r\n"
    + b"a=fmtp:96 sprop-pps=" + PPS + b"; sprop-sps=" + SPS + b"; sprop-vps=" + VPS
    + b"\r\na=control:streamid=0\r\n"
)
IDR = b"\x28\x01\xaf"
CRA = b"\x2a\x01\xac"
RASL = b"\x12\x01\xc0"
RADL = b"\x0e\x01\xc0"
TRAIL = b"\x02\x01\xc0"


def aggregate(*nals):
    return b"\x60\x01" + b"".join(len(nal).to_bytes(2, "big") + nal for nal in nals)


class HevcTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.port, _ = self.enterContext(relay(BINARY, self.root))

    def peer(self, path="/live", port=None):
        client = Client(port or self.port, path=path)
        self.addCleanup(client.close)
        return client

    def test_same_payload_type_and_ssrc_on_different_paths(self):
        avc = self.peer("/avc").publish()
        hevc = self.peer().publish(HEVC)
        a = self.peer("/avc").play()
        b = self.peer().play()
        self.assertIn(b"H264/90000", a.sdp)
        self.assertNotIn(b"sprop-vps", a.sdp)
        self.assertIn(b"H265/90000", b.sdp)
        for value in (VPS, SPS, PPS):
            self.assertIn(value, b.sdp)
        sets = aggregate(*map(b64decode, (VPS, SPS, PPS)))
        first = rtp(65534, sets, marker=False, timestamp=0xfffff000)
        start = rtp(65535, b"\x62\x01\x94\xaf", marker=False, timestamp=0xfffff000)
        last = rtp(0, b"\x62\x01\x54\x22", timestamp=0xfffff000)
        hevc.send(first, start)
        hevc.call("GET_PARAMETER")
        avc.send(rtp(65534))
        a.expect(rtp(65534))
        late = self.peer().play()
        hevc.send(last, rtp(1, TRAIL), rtp(2, CRA))
        b.expect(first, start, last, rtp(1, TRAIL), rtp(2, CRA))
        late.expect(rtp(2, CRA))
        changed = b64decode(VPS)[:-1] + b"\x07"
        hevc.send(rtp(3, aggregate(b"\x02\x01\x00", changed)))
        self.assertEqual(b.file.read(1), b"")
        self.assertEqual(late.file.read(1), b"")
        self.assertIn("invalid_rtp", [row["reason"] for row in entries(self.root, "closed")])
        avc.send(rtp(65535, DELTA))
        a.expect(rtp(65535, DELTA))

    def test_join_and_recovery_skip_only_rasl_for_their_first_cra(self):
        source = self.peer().publish(HEVC)
        existing = self.peer().play()
        source.send(rtp(1, IDR))
        existing.expect(rtp(1, IDR))
        source.send(
            rtp(2, b"\x62\x01\x95\xac", marker=False),
            rtp(4, b"\x62\x01\x55\x22", timestamp=6000),
            rtp(5, TRAIL),
        )
        source.call("GET_PARAMETER")
        fresh = self.peer().play()
        key = rtp(6, CRA, timestamp=27000)
        leading = rtp(7, RASL, timestamp=18000)
        both = (
            rtp(8, RADL), rtp(9, TRAIL, timestamp=30000), rtp(10, CRA, timestamp=36000),
            rtp(11, RASL, timestamp=33000), rtp(12, TRAIL, timestamp=39000),
        )
        source.send(key, leading, *both)
        existing.expect(key, *both)
        fresh.expect(key, *both)
        source.call("TEARDOWN")
        row = wait_for(self.root, "source_end")
        self.assertEqual([row[k] for k in ("idr", "cra", "missing", "incomplete")], ["1", "2", "1", "1"])

    def test_pull_replaces_h265_with_h264_on_a_new_session(self):
        source = self.peer().publish(HEVC.replace(b"96", b"127"))
        pulls = self.root / "pulls"
        pulls.write_text(f"/edge {source.url}\n")
        edge = self.root / "edge"
        port, _ = self.enterContext(relay(BINARY, edge, "--pulls", pulls))
        wait_for(edge, "pull_live")
        old = self.peer("/edge", port).play()
        self.assertIn(b"a=rtpmap:127 H265/90000", old.sdp)
        first = [rtp(i, payload, payload_type=127) for i, payload in enumerate((CRA, RASL, TRAIL))]
        source.send(*first)
        old.expect(first[0], first[2])
        source.call("TEARDOWN")
        self.assertEqual(old.file.read(1), b"")
        wait_for(edge, "pull_retry")
        [end] = entries(edge, "source_end")
        self.assertEqual((end["frames"], end["missing"]), ("3", "0"))
        new = self.peer().publish()
        wait_for(edge, "pull_live", 2)
        viewer = self.peer("/edge", port).play()
        self.assertIn(b"a=rtpmap:96 H264/90000", viewer.sdp)
        self.assertNotIn(b"sprop-vps", viewer.sdp)
        new.send(rtp(0, DELTA), rtp(1))
        viewer.expect(rtp(1))

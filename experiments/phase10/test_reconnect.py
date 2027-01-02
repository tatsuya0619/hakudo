"""Check independent RTSP pulls between two Hakudo processes on loopback."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / "phase3"))
from host import BINARY, entries, relay, wait_for
from wire import DELTA, KEY, SDP, Client, rtp


class PullReconnect(unittest.TestCase):
    def client(self, port, path):
        peer = Client(port, path=path)
        self.addCleanup(peer.close)
        return peer

    def test_replacement_requires_a_new_viewer_and_leaves_the_other_pull_live(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        origin, _ = self.enterContext(relay(BINARY, root / "origin", "--rtcp-ms", 200))
        source = self.client(origin, "/source").publish()
        other = self.client(origin, "/other").publish()
        pulls = root / "pulls"
        pulls.write_text(f"/local {source.url}\n/steady {other.url}\n")
        edge = root / "edge"
        port, _ = self.enterContext(relay(BINARY, edge, "--pulls", pulls, "--max-connections", 4))
        wait_for(edge, "pull_live", 2)
        old = self.client(port, "/local").play()
        steady = self.client(port, "/steady").play()
        source.send(rtp(1, KEY + b"old"))
        other.send(rtp(20))
        old.expect(rtp(1, KEY + b"old"))
        steady.expect(rtp(20))

        source.close()
        self.assertEqual(old.file.read(1), b"")
        self.assertEqual(wait_for(edge, "pull_retry")["pull"], "1")
        self.client(port, "/local").call("DESCRIBE", 404)
        self.client(port, "/local").call("ANNOUNCE", 455, body=SDP)
        other.send(rtp(21, DELTA))
        steady.expect(rtp(21, DELTA))

        # Leave the source offline for one retry. Its slot still counts against the limit.
        self.assertEqual(wait_for(edge, "pull_retry", 2)["pull"], "1")
        pending = self.client(port, "/steady")
        pending.call("OPTIONS")
        self.assertEqual(self.client(port, "/steady").file.read(1), b"")
        self.assertEqual(wait_for(edge, "refused")["reason"], "connection_limit")
        pending.close()

        replacement = self.client(origin, "/source").publish(SDP.replace(b"96", b"127"))
        resumed = wait_for(edge, "pull_live", 3)
        self.assertEqual(resumed["pull"], "1")
        self.assertEqual(len({row["token"] for row in entries(edge, "pull_live")}), 3)
        fresh = self.client(port, "/local").play()
        self.assertIn(b"m=video 0 RTP/AVP 127\r\n", fresh.sdp)
        self.assertNotEqual(fresh.session, old.session)
        key = rtp(2, KEY + b"new", payload_type=127)
        replacement.send(rtp(1, DELTA, payload_type=127), key)
        fresh.expect(key)
        other.send(rtp(22, DELTA))
        steady.expect(rtp(22, DELTA))

import signal
import subprocess
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from experiments.phase3.host import BINARY, relay, wait_for
from experiments.phase3.wire import DELTA, KEY, SDP, Client, rtp


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def client(self, port):
        return self.enterContext(closing(Client(port)))

    def assert_closed(self, peer):
        try:
            self.assertEqual(peer.file.read(1), b"")
        except ConnectionResetError:
            pass

    def check_republish(self, port, old_source, old_viewer):
        self.client(port).call("DESCRIBE", 404)
        source = self.client(port).publish(SDP.replace(b"aO88sA==", b"aO88sQ=="))
        viewer = self.client(port).play()
        self.assertIn(b"aO88sQ==", viewer.sdp)
        self.assertNotIn(b"aO88sA==", viewer.sdp)
        self.assertNotEqual(source.session, old_source.session)
        self.assertNotEqual(viewer.session, old_viewer.session)
        self.client(port).call("GET_PARAMETER", 454, session=old_viewer.session)
        fresh = rtp(2, KEY + b"fresh")
        source.send(rtp(1, DELTA), fresh)
        viewer.expect(fresh)

    def test_restart_after_kill_on_same_port(self):
        with (
            (self.base / "server.log").open("wb") as out,
            subprocess.Popen(
                [BINARY, "--port", "0"], cwd=self.base, stdout=out, stderr=subprocess.STDOUT
            ) as process,
        ):
            try:
                port = int(wait_for(self.base, "ready")["port"])
                source = self.client(port).publish()
                viewer = self.client(port).play()
                source.send(rtp(1))
                viewer.expect(rtp(1))
            finally:
                process.kill()
                process.wait(timeout=3)
        self.assertEqual(process.returncode, -signal.SIGKILL)
        self.assert_closed(source)
        self.assert_closed(viewer)
        with relay(BINARY, self.base / "restart", port=port) as (bound, _):
            self.assertEqual(bound, port)
            self.check_republish(bound, source, viewer)

    def test_refusal_and_source_loss_leave_other_relay_playing(self):
        limited = self.base / "limited"
        with (
            relay(BINARY, limited, "--max-connections", 3) as (port, _),
            relay(BINARY, self.base / "other") as (other, _),
        ):
            independent = self.client(other).publish()
            watching = self.client(other).play()
            independent.send(rtp(20))
            watching.expect(rtp(20))

            source = self.client(port).publish()
            viewer = self.client(port).play()
            preparing = self.client(port)
            preparing.call("DESCRIBE")
            self.assert_closed(self.client(port))
            self.assertEqual(wait_for(limited, "refused")["reason"], "connection_limit")
            source.send(rtp(1), rtp(2, KEY + b"old", marker=False))
            viewer.expect(rtp(1))
            source.call("GET_PARAMETER")
            independent.send(rtp(21, DELTA))
            watching.expect(rtp(21, DELTA))

            source.close()
            self.assert_closed(viewer)
            self.assert_closed(preparing)
            self.assertEqual(wait_for(limited, "source_end")["incomplete"], "1")
            wait_for(limited, "idle")
            self.check_republish(port, source, viewer)
            independent.send(rtp(22, DELTA))
            watching.expect(rtp(22, DELTA))

    def test_viewer_reconnect_omits_sessions_and_client_content_from_logs(self):
        title = b"private-stream-title"
        agent = "private-viewer-agent"
        rejected = "private-rejected-agent"
        payload = b"private-frame-content"
        with relay(BINARY, self.base) as (port, _):
            source = self.client(port).publish(SDP.replace(b"No Name", title))
            viewer = self.client(port).play()
            viewer.call("GET_PARAMETER", fields=f"User-Agent: {agent}\r\n")
            packet = rtp(1, KEY + payload)
            source.send(packet)
            viewer.expect(packet)
            viewer.close()
            wait_for(self.base, "closed")
            replacement = self.client(port).play()
            self.assertNotEqual(replacement.session, viewer.session)
            self.client(port).call(
                "GET_PARAMETER", 454, session=viewer.session, fields=f"User-Agent: {rejected}\r\n"
            )
            source.send(rtp(2, DELTA), rtp(3))
            replacement.expect(rtp(3))
            source.call("TEARDOWN")
            self.assert_closed(replacement)
            wait_for(self.base, "idle")
        log = (self.base / "server.log").read_bytes()
        for peer in (source, viewer, replacement):
            self.assertNotIn(peer.session.encode(), log)
        for value in (title, agent.encode(), rejected.encode(), payload):
            self.assertNotIn(value, log)

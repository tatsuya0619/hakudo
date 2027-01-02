"""Exercise Hakudo's two listener modes with disposable certificates on loopback."""

import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import ExitStack, closing
from pathlib import Path

from credentials import client_context, fingerprint, flags, issue

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "phase3"))
from host import BINARY, entries, relay, wait_for
from wire import KEY, SDP, Client, block, rtp


def fragmented_idrs(frames):
    # Cross two TLS record boundaries per frame and distinguish every fragment.
    return [
        rtp(frame * 32 + i, bytes([0x7C, 0x85 if i == 1 else 0x45 if i == 32 else 5, 0x80, frame, i])
            + bytes(1173), timestamp=3000 * (frame + 1), marker=i == 32, ssrc=101)
        for frame in range(frames) for i in range(1, 33)
    ]


class ProtectedAccess(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.keys = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        issue(cls.keys)
        cls.untrusted = cls.keys / "untrusted"
        issue(cls.untrusted)
        cls.config = flags(cls.keys)
        cls.publish = fingerprint(cls.keys, "publisher")
        cls.view = fingerprint(cls.keys, "viewer")

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.directory = self.root / "server"
        self.grants = self.root / "grants.txt"
        self.grants.write_text(
            f"11 /live publish {self.publish}\n11 /live view {self.view}\n"
            f"29 /hall/west publish {self.view}\n29 /hall/west view {self.publish}\n"
        )
        self.args = [*self.config[:-1], self.grants]
        self.stack = self.enterContext(ExitStack())

    def start(self, *extra):
        self.port, _ = self.stack.enter_context(relay(BINARY, self.directory, *self.args, *extra))
        ready = entries(self.directory, "ready")[0]
        self.assertEqual(ready["transport"], "rtsps")
        return ready

    def client(self, name, **kw):
        peer = Client(self.port, tls=client_context(self.keys, name), **kw)
        self.stack.callback(peer.close)
        self.assertEqual(peer.socket.version(), "TLSv1.3")
        return peer

    def raw(self):
        return self.stack.enter_context(socket.create_connection(("127.0.0.1", self.port), timeout=3))

    def rejected(self, *args):
        result = subprocess.run(
            [BINARY, "--port", "0", *args], stdin=subprocess.DEVNULL, capture_output=True, timeout=4,
        )
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, b"")
        self.assertNotIn(str(self.keys).encode(), result.stderr)
        self.assertNotIn(self.publish.encode(), result.stderr)

    def forbidden(self, peer, method, **kwargs):
        headers, data = peer.call(method, 403, **kwargs)
        self.assertEqual(headers, {"cseq": str(peer.cseq), "content-length": "0"})
        self.assertEqual(data, b"")
        self.assertEqual(peer.file.read(1), b"")

    def test_disposable_setup_requires_a_new_directory_and_matches_the_requested_ip(self):
        keys = self.root / "keys"
        cli = [sys.executable, "-B", Path(__file__).with_name("credentials.py"), keys, "--ip"]

        def run(ip):
            return subprocess.run([*cli, ip], capture_output=True, timeout=10).returncode

        self.assertEqual(run("0.0.0.0"), 2)
        self.assertFalse(keys.exists())
        self.assertEqual(run("192.168.1.42"), 0)
        self.assertEqual(keys.stat().st_mode & 0o077, 0)
        original = fingerprint(keys, "publisher")
        self.assertIn(f"1 /live publish {original}", (keys / "grants.txt").read_text())
        self.assertEqual(run("127.0.0.1"), 2)
        self.assertEqual(fingerprint(keys, "publisher"), original)
        self.rejected(*flags(keys))  # These flags use loopback, outside the certificate's IP SAN.

    def test_no_partial_configuration_or_plaintext_fallback(self):
        for pos in range(0, len(self.args), 2):
            with self.subTest(omitted=self.args[pos]):
                self.rejected(*self.args[:pos], *self.args[pos + 2:])
        self.rejected(*self.args, "--listen", "127.0.0.1")
        self.rejected(*self.args, "--resync", "1")
        self.rejected("--listen", "0.0.0.0", *self.args[2:])
        combined = self.root / "combined.pem"
        combined.write_bytes((self.keys / "ca.crt").read_bytes() * 2)
        for flag, bad in (
            ("--tls-cert", self.keys / "publisher.crt"),
            ("--tls-key", self.keys / "viewer.key"),
            ("--client-ca", self.keys / "server.crt"),
            ("--client-ca", combined),
            ("--grants", self.root / "no-such-file"),
        ):
            with self.subTest(flag=flag):
                args = self.args.copy()
                args[args.index(flag) + 1] = bad
                self.rejected(*args)
        conflict = self.grants.read_bytes() + b"12 /live view " + self.view.encode()
        for data in (b"", b"1 /live publish *\n", b"#" * 131073, b"\xff", conflict):
            self.grants.write_bytes(data)
            self.rejected(*self.args)

    def test_clients_must_trust_each_other_before_rtsp(self):
        self.start()
        request = b"OPTIONS * RTSP/1.0\r\nCSeq: 1\r\n\r\n"
        with self.raw() as plain:
            plain.sendall(request)
            try:
                self.assertFalse(plain.recv(1024).startswith(b"RTSP/"))
            except ConnectionResetError:
                pass
        for name, directory in ((None, self.keys), ("publisher", self.untrusted), ("server", self.keys)):
            ctx = client_context(directory, name)
            if directory == self.untrusted:
                ctx.load_verify_locations(self.keys / "ca.crt")
            with self.subTest(client=name), self.raw() as raw:
                try:
                    with ctx.wrap_socket(raw, server_hostname="127.0.0.1") as peer:
                        peer.sendall(request)
                        self.assertEqual(peer.recv(1024), b"")
                except (ssl.SSLError, ConnectionError):
                    pass
        for directory, host in ((self.keys, "localhost"), (self.untrusted, "127.0.0.1")):
            ctx = client_context(directory, "viewer")
            with self.raw() as raw, self.assertRaises(ssl.SSLCertVerificationError):
                ctx.wrap_socket(raw, server_hostname=host)
        ctx = client_context(self.keys, "viewer")
        ctx.maximum_version = ssl.TLSVersion.TLSv1_2
        with self.raw() as raw, self.assertRaises(ssl.SSLError):
            ctx.wrap_socket(raw, server_hostname="127.0.0.1")
        closed = wait_for(self.directory, "closed", 7)
        self.assertEqual(closed["status"], "0")
        for row in entries(self.directory, "closed"):
            self.assertEqual((row["reason"], row["rx"], row["tx"]), ("tls_handshake", "0", "0"))
        self.client("publisher").publish().call("TEARDOWN")

    def test_deny_before_lookup_and_slot_reservation(self):
        self.start()
        for occupied in (False, True):
            if occupied:
                source = self.client("publisher").publish()
            for name in ("viewer", "other"):
                secret = SDP.replace(b"No Name", b"SAMPLE-SECRET")
                self.forbidden(self.client(name), "ANNOUNCE", body=secret)
            for name in ("publisher", "other"):
                self.forbidden(self.client(name), "DESCRIBE")
            if not occupied:
                self.client("viewer").call("DESCRIBE", 404)
        self.client("publisher").call("ANNOUNCE", 455, body=SDP)
        reader = self.client("viewer").play()
        source.send(rtp(1))
        reader.expect(rtp(1))
        source.call("TEARDOWN")
        self.assertEqual(reader.file.read(1), b"")
        wait_for(self.directory, "idle")
        log = (self.directory / "server.log").read_text()
        for secret in (self.publish, self.view, "SAMPLE-SECRET", "/live", str(self.keys), reader.session, source.session):
            self.assertNotIn(secret, log)

    def test_bound_requests_still_check_path_and_role(self):
        self.start()
        source = self.client("publisher").publish()
        peer = self.client("viewer")
        peer.call("DESCRIBE")
        peer.url = peer.url.replace("/live", "/hall/west")
        peer.setup(False, 403)
        for method in ("PLAY", "GET_PARAMETER", "TEARDOWN"):
            peer = self.client("viewer")
            peer.call("DESCRIBE")
            peer.setup(False)
            peer.url = peer.url.replace("/live", "/hall/west")
            self.forbidden(peer, method)
        self.forbidden(self.client("viewer").play(), "RECORD")
        self.forbidden(self.client("viewer").play(), "ANNOUNCE", body=SDP)
        live = self.client("viewer").play()
        source.send(rtp(1))
        live.expect(rtp(1))

    def test_exact_request_origin_and_fragmented_input(self):
        self.start()
        for bad in ("rtsp://127.0.0.1:8554/live", f"rtsps://127.0.0.1:{self.port + 1}/live", "/live"):
            peer = self.client("viewer")
            peer.url = bad
            peer.call("DESCRIBE", 404)
        peer = self.client("publisher")
        requests = peer.request("OPTIONS") + peer.request("ANNOUNCE", body=SDP)
        for start in range(0, len(requests), 7):
            peer.socket.sendall(requests[start:start + 7])
        peer.reply(seq=1)
        peer.reply(seq=2)
        peer.setup(True)
        peer.call("RECORD")
        peer.call("TEARDOWN")
        self.assertEqual(peer.file.read(1), b"")

    def health(self, peer, path_id, frames):
        token = next(row["token"] for row in entries(self.directory, "accepted") if int(row["port"]) == peer.port)
        until = time.monotonic() + 3
        while time.monotonic() < until:
            for row in entries(self.directory, "health"):
                if row["gen"] == token and int(row["frames"]) == frames and row["viewers"] == "1":
                    self.assertEqual(int(row["path_id"]), path_id)
                    return token
            time.sleep(0.01)
        self.fail(f"missing health record for generation {token}")

    def test_two_paths_reuse_and_replacement_while_an_old_viewer_drains(self):
        self.start("--health-ms", 100, "--send-buffer", 4096, "--queue-ms", 4000,
                   "--queue-packets", 512, "--queue-bytes", 524288)
        source = self.client("publisher").publish()
        old = self.client("viewer", rcvbuf=4096).play()
        other = self.client("viewer", path="/hall/west").publish()
        reader = self.client("publisher", path="/hall/west").play()
        packets = fragmented_idrs(10)
        source.send(*packets)
        other.send(rtp(1, KEY + b"other"))
        reader.expect(rtp(1, KEY + b"other"))
        first = self.health(source, 11, 10)
        self.health(other, 29, 1)
        source.call("TEARDOWN")
        self.assertEqual(wait_for(self.directory, "source_end")["gen"], first)
        self.assertNotIn(str(old.port), [row["port"] for row in entries(self.directory, "closed")])
        self.forbidden(self.client("viewer"), "ANNOUNCE", body=SDP)
        replacement = self.client("publisher").publish()
        fresh = self.client("viewer").play()
        replacement.send(rtp(1, KEY + b"new"))
        fresh.expect(rtp(1, KEY + b"new"))
        self.assertNotEqual(self.health(replacement, 11, 1), first)
        old.expect(*packets)
        self.assertEqual(old.file.read(1), b"")
        replacement.call("TEARDOWN")
        self.assertEqual(fresh.file.read(1), b"")
        wait_for(self.directory, "source_end", 2)
        other.send(rtp(2))
        reader.expect(rtp(2))
        self.health(other, 29, 2)
        self.forbidden(self.client("viewer", path="/hall/west"), "DESCRIBE")
        other.call("TEARDOWN")
        self.assertEqual(reader.file.read(1), b"")
        wait_for(self.directory, "idle")
        log = (self.directory / "server.log").read_text()
        self.assertNotIn("/hall/west", log)
        self.assertNotIn(self.view, log)

    def test_grants_are_loaded_once_and_removed_on_restart(self):
        with relay(BINARY, self.root / "before", *self.args) as (port, _):
            self.grants.write_text(f"11 /live view {self.view}\n")
            with closing(Client(port, tls=client_context(self.keys, "publisher"))) as peer:
                peer.publish().call("TEARDOWN")
        self.start()
        self.forbidden(self.client("publisher"), "ANNOUNCE", body=SDP)
        self.client("viewer").call("DESCRIBE", 404)

    def test_unfinished_handshake_counts_toward_slots_and_times_out(self):
        self.start("--max-connections", 2, "--request-ms", 600)
        silent = self.raw()
        source = self.client("publisher").publish()
        with self.raw():
            self.assertEqual(wait_for(self.directory, "refused")["reason"], "connection_limit")
        source.call("GET_PARAMETER")
        self.assertEqual(silent.recv(1), b"")
        self.assertEqual(wait_for(self.directory, "closed")["reason"], "handshake_timeout")
        reader = self.client("viewer").play()
        source.send(rtp(1))
        reader.expect(rtp(1))

    def test_authentication_releases_the_handshake_reservation(self):
        opts = ["--stream-bytes", 4194304, "--max-connections", 3]
        base = self.root / "layout"
        with relay(BINARY, base, *self.args, *opts):
            row = entries(base, "ready")[0]
        fixed = int(row["bytes"]) - (int(row["path_slots"]) - 1) * int(row["path_size"])
        peer = 2048 + int(row["queue_slots"]) * int(row["slot_size"]) + int(row["control_bytes"]) + int(row["tls_peer"])
        cap = fixed + 2 * peer + int(row["tls_handshake"])
        self.start(*opts, "--process-bytes", cap)
        raw = self.raw()
        with self.raw():
            self.assertEqual(wait_for(self.directory, "refused")["reason"], "memory_limit")
        ctx = client_context(self.keys, "viewer")
        with ctx.wrap_socket(raw, server_hostname="127.0.0.1") as first:
            first.sendall(b"OPTIONS * RTSP/1.0\r\nCSeq: 1\r\n\r\n")
            self.assertTrue(first.recv(512).startswith(b"RTSP/1.0 200 "))
            with self.raw() as second:
                wait_for(self.directory, "accepted", 2)
                self.assertNotEqual(first.getsockname(), second.getsockname())
        self.assertEqual(int(wait_for(self.directory, "idle")["peak"]), cap)
        self.client("viewer").call("OPTIONS")

    def test_rtcp_and_a_frame_spanning_multiple_encrypted_records(self):
        self.start("--rtcp-ms", 500)
        source = self.client("publisher", channel=6).publish()
        readers = [self.client("viewer", channel=n).play() for n in (2, 254)]
        sr = struct.pack("!BBHIIIIII", 128, 200, 6, 101, 21, 456, 789, 1, 2)
        source.socket.sendall(block(7, sr))
        packets = fragmented_idrs(1)
        source.send(*packets)
        for reader in readers:
            reader.expect(*packets)
        report = source.read_block(report=True)
        self.assertEqual(report[1], 201)
        self.assertEqual(struct.unpack_from("!II", report, 4), (readers[0].ssrc, 101))
        self.assertEqual(struct.unpack_from("!I", report, 24)[0], 21 << 16)
        for reader in readers:
            self.assertEqual(reader.read_block(report=True)[1], 200)

    def test_slow_reader_is_bounded_while_healthy_viewer_keeps_playing(self):
        self.start("--send-buffer", 4096, "--queue-ms", 2000, "--queue-bytes", 2408)
        source = self.client("publisher").publish()
        healthy = self.client("viewer").play()
        slow = self.client("viewer", rcvbuf=4096).play()
        for n in range(1, 1501):
            packet = rtp(n, KEY + bytes(1186))
            source.send(packet)
            healthy.expect(packet)
            if n % 10 == 0 and entries(self.directory, "closed"):
                break
        closed = wait_for(self.directory, "closed")
        self.assertEqual(int(closed["port"]), slow.port)
        self.assertEqual(closed["reason"], "queue_bytes")
        self.assertEqual(int(closed["peak_bytes"]), 2408)
        replacement = self.client("viewer").play()
        packet = rtp(n + 1)
        source.send(packet)
        healthy.expect(packet)
        replacement.expect(packet)

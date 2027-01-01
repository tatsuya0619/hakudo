"""Compare two viewer connections to a local MediaMTX v1.23.0 server with the same input."""

import socket
import struct
from collections import Counter
from contextlib import ExitStack

ADDRESS = ("127.0.0.1", 18554)
URL = "rtsp://127.0.0.1:18554/live"


class Connection:
    def __init__(self, stack):
        self.sock = stack.enter_context(socket.create_connection(ADDRESS, timeout=5))
        self.src = stack.enter_context(self.sock.makefile("rb"))
        self.session = None
        self.ssrc = None
        self.cseq = 0

    def request(self, method, suffix="", headers="", body=b""):
        self.cseq += 1
        head = f"{method} {URL}{suffix} RTSP/1.0\r\nCSeq: {self.cseq}\r\n"
        if self.session:
            head += f"Session: {self.session}\r\n"
        if body:
            head += f"Content-Type: application/sdp\r\nContent-Length: {len(body)}\r\n"
        self.sock.sendall((head + headers + "\r\n").encode() + body)
        status = self.src.readline(4096)
        if status != b"RTSP/1.0 200 OK\r\n":
            raise ValueError(f"{method} failed: {status!r}")
        reply = {}
        for _ in range(32):
            line = self.src.readline(4096)
            if line == b"\r\n":
                break
            name, value = line.decode().split(":", 1)
            reply[name.lower()] = value.strip()
        else:
            raise ValueError("too many headers")
        if reply["cseq"] != str(self.cseq):
            raise ValueError("wrong CSeq")
        if method == "SETUP":
            self.session = reply["session"].split(";")[0]
            for param in reply["transport"].split(";"):
                if param.startswith("ssrc="):
                    self.ssrc = int(param[5:], 16).to_bytes(4, "big")
            print("SETUP", reply["transport"])
        if method == "PLAY":
            print("PLAY before RTP", reply.get("rtp-info"))
        length = int(reply.get("content-length", "0"))
        if not 0 <= length <= 8192:
            raise ValueError("unexpected SDP length")
        return self.src.read(length)

    def read_rtp(self, channel, frames):
        packets = []
        for _ in range(512):
            magic, ch, size = struct.unpack("!cBH", self.src.read(4))
            if magic != b"$" or ch not in (channel, channel + 1):
                raise ValueError("unexpected interleaving")
            packet = self.src.read(size)
            if len(packet) != size:
                raise EOFError("truncated packet")
            if ch == channel:
                if size < 13 or packet[0] != 0x80:
                    raise ValueError("expected fixed RTP header")
                if packet[8:12] != self.ssrc:
                    raise ValueError("SSRC differs from SETUP")
                packets.append(packet)
                if packet[1] & 0x80:
                    frames -= 1
                    if frames == 0:
                        return packets
        raise ValueError("missing frame boundaries")


def without_ssrc(packets):
    return [p[:8] + p[12:] for p in packets]


def compare(sdp, blocks):
    transport = "Transport: RTP/AVP/TCP;unicast;interleaved="
    source = [b[4:] for b in blocks if b[1] == 0]
    frames = sum(bool(p[1] & 0x80) for p in source)
    with ExitStack() as stack:
        publisher = Connection(stack)
        publisher.request("ANNOUNCE", body=sdp)
        publisher.request("SETUP", "/streamid=0", transport + "0-1;mode=record\r\n")
        publisher.request("RECORD")
        readers = []
        for channel in (0, 2):
            reader = Connection(stack)
            desc = reader.request("DESCRIBE", headers="Accept: application/sdp\r\n")
            if b"a=control:trackID=0" not in desc:
                raise ValueError(f"unexpected track: {desc!r}")
            reader.request("SETUP", "/trackID=0", transport + f"{channel}-{channel + 1}\r\n")
            reader.request("PLAY", "/")
            readers.append((reader, channel))
        publisher.sock.sendall(b"".join(blocks))
        a, b = [reader.read_rtp(channel, frames) for reader, channel in readers]

    if frames != 16 or len(source) != 20 or source[0][12] & 31 != 6:
        raise ValueError("expected the recorded 16-frame input with a leading SEI")
    if a != b:
        raise ValueError("RTP packets differed between viewers")
    largest = max(map(len, a))
    print("RTP in", len(source), "out per viewer", len(a), "max bytes", largest)
    nals = Counter(p[12] & 31 for p in a)
    print("NAL types out", dict(nals))
    print("SSRC changed", source[0][8:12] != a[0][8:12])
    if max(map(len, source)) <= 1452:
        if without_ssrc(source[1:]) != without_ssrc(a):
            raise ValueError("expected the input after SEI, allowing for SSRC rewrite")
    elif largest != 1452 or nals != {24: 2, 28: 5, 1: 14} or a[0][12] & 31 != 24:
        raise ValueError("expected remux with initial STAP-A")
    return desc, [struct.pack("!cBH", b"$", 0, len(p)) + p for p in a]

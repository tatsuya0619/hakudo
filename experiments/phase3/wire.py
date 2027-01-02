import re
import socket
import struct

SDP = (
    b"v=0\r\no=- 0 0 IN IP4 127.0.0.1\r\ns=No Name\r\nc=IN IP4 127.0.0.1\r\nt=0 0\r\n"
    b"m=video 0 RTP/AVP 96\r\na=rtpmap:96 H264/90000\r\n"
    b"a=fmtp:96 packetization-mode=1; sprop-parameter-sets=Z2QAH6y0AoAt2AiAAAADAIAAAB4HjBlQ,aO88sA==;"
    b" profile-level-id=64001F\r\na=control:streamid=0\r\n"
)
SSRC = 0x10203040
KEY = b"\x65\x80"
DELTA = b"\x41\x80"


def block(channel, data):
    return struct.pack("!BBH", 36, channel, len(data)) + data


def rtp(seq, payload=KEY, *, timestamp=None, marker=True, ssrc=SSRC, payload_type=96):
    stamp = seq * 3000 if timestamp is None else timestamp
    second = payload_type | (128 if marker else 0)
    return struct.pack("!BBHII", 128, second, seq & 65535, stamp & 0xFFFFFFFF, ssrc) + payload


def bye(ssrc=SSRC):
    return struct.pack("!BBHI", 129, 203, 1, ssrc)


class Client:
    def __init__(self, port, channel=0, *, rcvbuf=None, path="/live", tls=None):
        scheme = "rtsp" if tls is None else "rtsps"
        self.url = f"{scheme}://127.0.0.1:{port}{path}"
        self.socket = socket.socket()
        self.socket.settimeout(3)
        self.socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        if rcvbuf:
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, rcvbuf)
        self.socket.connect(("127.0.0.1", port))
        if tls is not None:
            self.socket = tls.wrap_socket(self.socket, server_hostname="127.0.0.1", suppress_ragged_eofs=False)
        self.file = self.socket.makefile("rb")
        self.port = self.socket.getsockname()[1]
        self.channel = channel
        self.session = ""
        self.ssrc = None
        self.cseq = 0

    def close(self):
        self.file.close()
        self.socket.close()

    def request(self, method, *, track="", fields="", body=b"", session=None):
        self.cseq += 1
        head = f"{method} {self.url}{track} RTSP/1.0\r\nCSeq: {self.cseq}\r\n"
        session = self.session if session is None else session
        if session:
            head += f"Session: {session}\r\n"
        if body:
            head += f"Content-Length: {len(body)}\r\nContent-Type: application/sdp\r\n"
        return (head + fields + "\r\n").encode() + body

    def reply(self, expected=200, *, seq=None):
        status = self.file.readline(1024)
        if not status.startswith(f"RTSP/1.0 {expected} ".encode()):
            raise ValueError(f"expected {expected}, received {status!r}")
        headers = {}
        for _ in range(20):
            line = self.file.readline(32768)
            if line == b"\r\n":
                break
            key, value = line.decode().strip().split(":", 1)
            if key.lower() in headers:
                raise ValueError(f"duplicate {key}")
            headers[key.lower()] = value.strip()
        else:
            raise ValueError("unterminated response")
        want_seq = str(seq if seq is not None else self.cseq)
        if headers.get("cseq") != want_seq:
            raise ValueError(f"expected CSeq {want_seq}, received {headers}")
        length = int(headers.get("content-length", 0))
        body = self.file.read(length)
        if len(body) != length:
            raise ValueError("truncated response")
        if self.session and expected == 200 and headers.get("session", "").split(";")[0] != self.session:
            raise ValueError("wrong session")
        return headers, body

    def call(self, method, expected=200, **args):
        self.socket.sendall(self.request(method, **args))
        return self.reply(expected)

    def setup(self, source, expected=200):
        track = "/streamid=0" if source else "/trackID=0"
        pair = f"interleaved={self.channel}-{self.channel + 1}"
        transport = f"Transport: RTP/AVP/TCP;unicast;{pair}"
        if source:
            transport += ';mode="RECORD"'
        headers, _ = self.call("SETUP", expected, track=track, fields=transport + "\r\n")
        if expected != 200:
            return
        self.session = headers["session"].split(";")[0]
        if not self.session or pair not in headers["transport"].split(";"):
            raise ValueError("wrong transport")
        if not source:
            value = re.search(r";ssrc=([0-9a-fA-F]{8})(?:;|$)", headers["transport"])
            if not value:
                raise ValueError("missing output SSRC")
            self.ssrc = int(value[1], 16)

    def publish(self, sdp=SDP):
        self.call("ANNOUNCE", body=sdp)
        self.setup(True)
        self.call("RECORD")
        return self

    def play(self):
        headers, self.sdp = self.call("DESCRIBE", fields="Accept: application/sdp\r\n")
        if headers["content-base"] != self.url + "/" or b"a=control:trackID=0\r\n" not in self.sdp:
            raise ValueError("unexpected control URL")
        self.setup(False)
        headers, _ = self.call("PLAY", track="/")
        if "rtp-info" in headers:
            raise ValueError("unexpected prediction of first packet")
        return self

    def send(self, *packets):
        self.socket.sendall(b"".join(block(self.channel, p) for p in packets))

    def read_block(self, *, report=False):
        head = self.file.read(4)
        if len(head) != 4 or head[:2] != bytes([36, self.channel + int(report)]):
            raise ValueError(f"unexpected interleaving {head!r}")
        n = int.from_bytes(head[2:], "big")
        data = self.file.read(n)
        if len(data) != n:
            raise ValueError("truncated TCP block")
        return data

    def expect(self, *packets):
        for packet in packets:
            data = self.read_block()
            if data != packet[:8] + self.ssrc.to_bytes(4, "big") + packet[12:]:
                raise ValueError(f"RTP mismatch at sequence {packet[2:4].hex()}, received {data[:12].hex()}")

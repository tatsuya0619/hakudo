"""Inspect the SDP and packet boundaries of synthetic FFmpeg publications on loopback."""

import sys
import tempfile
from pathlib import Path

from playback import EXPERIMENTS, client

sys.path.append(str(EXPERIMENTS / "phase2"))
from fixture import listener, probe


def capture(directory, command):
    """Return FFmpeg's offer and interleaved blocks without using Hakudo."""
    sdp, blocks = None, []
    with listener() as (sock, url), client(directory, [*command, url]) as proc:
        conn, _ = sock.accept()
        conn.settimeout(5)
        with conn, conn.makefile("rb") as src:
            while first := src.read(1):
                if first == b"$":
                    header = src.read(3)
                    size = int.from_bytes(header[1:], "big")
                    data = src.read(size)
                    if len(header) != 3 or len(data) != size or len(blocks) >= 4096:
                        raise ValueError("incomplete or oversized capture")
                    blocks.append(first + header + data)
                    continue
                method, headers, body = probe["read_request"](src, first, url)
                if method == "TEARDOWN":
                    break
                reply = f"RTSP/1.0 200 OK\r\nCSeq: {headers['cseq']}\r\n"
                if method == "ANNOUNCE":
                    sdp = body
                if method == "SETUP":
                    reply += f"Transport: {headers['transport']}\r\n"
                if method in ("SETUP", "RECORD"):
                    reply += "Session: 12345678\r\n"
                conn.sendall((reply + "\r\n").encode())
        if proc.wait(timeout=5) or not sdp:
            raise RuntimeError("failed to capture the publication, see ffmpeg.log")
    return sdp, blocks


def inspect(directory, codec, channels, *options):
    command = [
        "ffmpeg", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "testsrc2=size=192x108:rate=30",
        "-f", "lavfi", "-i", "sine=frequency=997:sample_rate=48000", "-t", "2",
        "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-threads:v", "1",
        "-preset", "ultrafast", "-g", "30", "-c:a", codec, "-ac", channels, "-b:a", "128k",
        "-f", "rtsp", "-rtsp_transport", "tcp", *options,
    ]
    sdp, blocks = capture(directory, command)
    print("m=audio" + sdp.decode().split("m=audio")[1].rstrip())
    audio = [p[4:] for p in blocks if p[1] == 2]
    ticks = [int.from_bytes(p[4:8], "big") for p in audio]
    print(len(audio), "packets, first timestamp steps", [(t - ticks[0]) % 2**32 for t in ticks[:5]])
    if codec == "aac":
        for p in audio[:2]:
            if p[0] != 0x80:
                raise ValueError("expected the 12-byte RTP header")
            end = 14 + int.from_bytes(p[12:14], "big") // 8
            sizes = [int.from_bytes(p[i:i + 2], "big") >> 3 for i in range(14, end, 2)]
            print("marker", p[1] >> 7, "declared AU sizes", sizes, "data bytes", len(p) - end)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        inspect(Path(tmp), "aac", "2")
        inspect(Path(tmp), "aac", "2", "-pkt_size", "300")
        inspect(Path(tmp), "aac", "1", "-af", "volume=0")
        inspect(Path(tmp), "libopus", "1")
        inspect(Path(tmp), "libopus", "2")

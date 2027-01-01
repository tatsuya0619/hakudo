"""Capture the FFmpeg stream once and reuse the same packets in every run."""

import hashlib
import runpy
import socket
import struct
from contextlib import contextmanager
from pathlib import Path

probe = runpy.run_path(str(Path(__file__).resolve().parents[1] / "phase1" / "rtsp-probe.py"))
FPS, FRAMES, GOP = 30, 720, 60
SIZE, LIMIT = "1280x720", 1200


@contextmanager
def listener():
    with socket.socket() as sock:
        sock.settimeout(5)
        sock.bind(("127.0.0.1", 0))
        sock.listen(1)
        yield sock, f"rtsp://127.0.0.1:{sock.getsockname()[1]}/live"


def generate(directory: Path) -> dict:
    command = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"testsrc2=size={SIZE}:rate={FPS}",
        "-frames:v",
        str(FRAMES),
        "-an",
        "-c:v",
        "libx264",
        "-threads",
        "1",
        "-preset",
        "veryfast",
        "-b:v",
        "2M",
        "-maxrate",
        "2M",
        "-bufsize",
        "2M",
        "-g",
        str(GOP),
        "-bf",
        "0",
        "-sc_threshold",
        "0",
        "-x264-params",
        "slices=1:open-gop=0",
        "-f",
        "rtsp",
        "-rtsp_transport",
        "tcp",
        "-pkt_size",
        str(LIMIT),
    ]
    blocks = []
    with listener() as (sock, url):
        sdp, _ = probe["exchange"](sock, url, command, blocks, max_blocks=16384, timeout=60)
    starts, largest = probe["inspect_packets"](blocks, LIMIT, False)
    rtp = [b for b in blocks if b[1] == 0]
    seq, stamp, ssrc = struct.unpack_from("!HII", rtp[0], 6)
    frame_bytes, frame_packets, idr_frames = [], [], []
    digest = hashlib.sha256()
    size = packets = 0
    for i, b in enumerate(blocks):
        if b[1]:
            continue
        expected = (seq & 0xFFFF, (stamp + len(frame_bytes) * 3000) & 0xFFFFFFFF, ssrc)
        if struct.unpack_from("!HII", b, 6) != expected:
            raise ValueError(f"unexpected RTP sequence, timestamp or SSRC at block {i}")
        seq += 1
        if i in starts:
            idr_frames.append(len(frame_bytes))
        # Hash lengths, boundaries, and payloads. Sequence numbers, timestamps, and SSRCs vary by
        # capture, so exclude them.
        digest.update(b[:6])
        digest.update(b[16:])
        size += len(b) - 4
        packets += 1
        if b[5] & 0x80:
            frame_bytes.append(size)
            frame_packets.append(packets)
            size = packets = 0
    if packets or len(frame_bytes) != FRAMES or idr_frames != list(range(0, FRAMES, GOP)):
        raise ValueError("unexpected marker count or IDR spacing")

    (directory / "input.sdp").write_bytes(sdp)
    (directory / "input.rtp").write_bytes(b"".join(rtp))
    return {
        "ffmpeg": command,
        "size": SIZE,
        "fps": FPS,
        "frames": FRAMES,
        "gop": GOP,
        "sdp_bytes": len(sdp),
        "rtp_packets": len(rtp),
        "rtp_bytes": sum(frame_bytes),
        "rtp_bps": sum(frame_bytes) * 8 * FPS / FRAMES,
        "max_rtp_bytes": largest,
        "max_rtcp_bytes": max(len(b) - 4 for b in blocks if b[1]),
        "max_frame_bytes": max(frame_bytes),
        "max_frame_packets": max(frame_packets),
        "max_idr_bytes": max(frame_bytes[i] for i in idr_frames),
        "max_idr_packets": max(frame_packets[i] for i in idr_frames),
        "normalized_sha256": digest.hexdigest(),
    }


def first_gop(path):
    blocks = []
    frames = 0
    with path.open("rb") as src:
        while frames < GOP:
            header = src.read(4)
            size = int.from_bytes(header[2:], "big")
            if len(header) != 4 or header[:2] != b"$\x00" or not 13 <= size <= LIMIT:
                raise ValueError(f"unexpected RTP block in {path}")
            packet = src.read(size)
            if len(packet) != size:
                raise ValueError(f"truncated RTP block in {path}")
            blocks.append(header + packet)
            if packet[1] & 0x80:
                frames += 1
    return blocks


def check(directory: Path) -> dict:
    decoded = []
    with listener() as (sock, url):
        for name in ("input", "output"):
            sdp = (directory / f"{name}.sdp").read_bytes()
            blocks = first_gop(directory / f"{name}.rtp")
            decoded.append(probe["decode"](sock, url, blocks, sdp, GOP))
    if decoded[0] != decoded[1]:
        raise ValueError("decoded frame checksums differ")
    return {"frames": GOP, "showinfo_sha256": hashlib.sha256(b"".join(decoded[0])).hexdigest()}

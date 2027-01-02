"""Capture libx265 RTP and compare every packet after relaying a complete stream."""

import argparse
import json
import sys
from contextlib import closing
from itertools import groupby
from pathlib import Path

EXPERIMENTS = Path(__file__).resolve().parents[1]
sys.path.extend([str(EXPERIMENTS), str(EXPERIMENTS / "phase3")])
from phase2.fixture import GOP, listener, probe
from host import BINARY, entries, relay
from wire import Client

PROFILES = {
    "open": {},
    "closed": {"params": "open-gop=0"},
    "repeat": {"params": "repeat-headers=1:open-gop=0", "packet_size": 500},
    "slices": {"params": "slices=2:wpp=1:open-gop=0", "pools": "1", "packet_size": 1200},
    "main10": {"count": 120, "depth": 10, "params": "open-gop=0:repeat-headers=1", "packet_size": 640},
    "temporal": {"count": 120, "params": "temporal-layers=1:repeat-headers=1", "packet_size": 1000},
    "aud": {"count": 120, "params": "aud=1:repeat-headers=1:open-gop=0"},
    "hdr": {
        "count": 120, "depth": 10,
        "params": "open-gop=0:repeat-headers=1:hdr10-opt=1:colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc",
    },
    "veryfast": {"count": 120, "preset": "veryfast"},
    "medium": {"count": 120, "preset": "medium"},
}


def capture(*, count=3 * GOP, preset="ultrafast", depth=8, params="", pools="none", packet_size=None):
    options = f"pools={pools}:frame-threads=1:scenecut=0:log-level=error"
    if params:
        options += ":" + params
    command = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30",
        "-frames:v", str(count), "-an", "-c:v", "libx265", "-preset", preset,
        "-pix_fmt", "yuv420p10le" if depth == 10 else "yuv420p", "-threads", "1", "-g", str(GOP),
        "-x265-params", options, "-rtsp_transport", "tcp", "-f", "rtsp",
    ]
    if packet_size:
        command.extend(["-pkt_size", str(packet_size)])
    blocks = []
    with listener() as (sock, url):
        sdp, _ = probe["exchange"](sock, url, command, blocks, max_blocks=8192, timeout=30)
    packets = (b for b in blocks if b[1] == 0)
    frames = [list(group) for _, group in groupby(packets, key=lambda b: b[8:12])]
    if len(frames) != count or not all(group[-1][5] & 128 for group in frames):
        raise ValueError(f"expected {count} complete pictures")
    return sdp, frames


def replay(binary, directory, options):
    sdp, frames = capture(**options)
    with relay(binary, directory) as (port, _), closing(Client(port)) as source, closing(Client(port)) as viewer:
        source.publish(sdp)
        viewer.play()
        for group in frames:
            source.socket.sendall(b"".join(group))
            viewer.expect(*(packet[4:] for packet in group))
        source.call("TEARDOWN")
        if viewer.file.read(1):
            raise RuntimeError(f"unexpected trailing data in {directory}")
    [row] = entries(directory, "source_end")
    if any(int(row[k]) for k in ("missing", "damaged", "incomplete", "late", "duplicate")):
        raise RuntimeError(f"damaged stream in {directory}")
    if int(row["frames"]) != len(frames) or int(row["rtp"]) != sum(map(len, frames)):
        raise RuntimeError(f"incomplete relay in {directory}")
    return {k: int(row[k]) for k in ("frames", "rtp", "idr", "cra", "peak_frame")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--binary", type=Path, default=BINARY)
    args = parser.parse_args()
    args.output.mkdir(parents=True)
    results = {}
    for name, options in PROFILES.items():
        results[name] = replay(args.binary, args.output / name, options)
        print(name, results[name])
    (args.output / "result.json").write_text(json.dumps(results, indent=2) + "\n")


if __name__ == "__main__":
    main()

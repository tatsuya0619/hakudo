"""Test FFplay joining a live FFmpeg stream partway through, separately from the main benchmark."""

import argparse
import csv
import hashlib
import os
import re
import subprocess
import tempfile
import time
from contextlib import contextmanager
from itertools import pairwise
from pathlib import Path

from fixture import FPS, listener, probe
from run import server, terminate


@contextmanager
def ffplay(url, output, extra_args=()):
    env = dict(os.environ, SDL_VIDEODRIVER="dummy", SDL_RENDER_DRIVER="software", SDL_AUDIODRIVER="dummy")
    cmd = [
        "ffplay",
        "-hide_banner",
        "-nostats",
        "-autoexit",
        "-an",
        "-noframedrop",
        "-vf",
        "showinfo",
        "-rtsp_transport",
        "tcp",
        *extra_args,
        url,
    ]
    player = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stderr=output, env=env)
    try:
        yield player
    finally:
        terminate(player)


def watch(url, directory, publisher, *, extra_args=()):
    start = time.monotonic_ns()
    log = directory / "ffplay.log"
    with log.open("wb") as output, ffplay(url, output, extra_args) as player:
        while player.poll() is None and time.monotonic_ns() - start < 10_000_000_000:
            if b"checksum:" in log.read_bytes():
                break
            time.sleep(0.005)
        first = time.monotonic_ns() - start
        if publisher.wait(timeout=14) != 0 or player.wait(timeout=6) != 0:
            raise RuntimeError(f"client failure in {directory}")
    hashes = probe["showinfo_checksums"](log.read_bytes())
    if not hashes or first >= 10_000_000_000:
        raise RuntimeError(f"missing initial decode in {log}")
    return first / 1e6, len(hashes), hashlib.sha256(b"".join(hashes)).hexdigest()


def command(limit, realtime, *, default_b_frames=False):
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostats"]
    if realtime:
        cmd.extend(["-stats_period", "0.05", "-progress", "pipe:1", "-re"])
    cmd.extend(
        [
            "-f",
            "lavfi",
            "-i",
            f"testsrc2=size=1280x720:rate={FPS}",
            "-frames:v",
            "240",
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
            "60",
            *(() if default_b_frames else ("-bf", "0")),
            "-sc_threshold",
            "0",
            "-x264-params",
            "slices=1:open-gop=0",
            "-f",
            "rtsp",
            "-rtsp_transport",
            "tcp",
        ]
    )
    if limit:
        cmd.extend(["-pkt_size", "1200"])
    return cmd


def playback_command(*, realtime, ffmpeg_defaults):
    return command(not ffmpeg_defaults, realtime, default_b_frames=ffmpeg_defaults)


def reference(*, frames=180, ffmpeg_defaults=False):
    """Decode directly from the selected IDR through the end of the stream."""
    if frames not in (60, 120, 180):
        raise ValueError("expected complete GOPs after the initial IDR")
    blocks = []
    cmd = playback_command(realtime=False, ffmpeg_defaults=ffmpeg_defaults)
    with listener() as (sock, url):
        sdp, _ = probe["exchange"](sock, url, cmd, blocks, max_blocks=8192, timeout=30)
    starts, _ = probe["inspect_packets"](blocks, 1472 if ffmpeg_defaults else 1200, False)
    if len(starts) != 4:
        raise ValueError("expected four IDRs")
    selected = blocks[starts[-(frames // 60)] :]
    if ffmpeg_defaults:
        # Check the packets viewers decode, excluding the four-byte interleaved header.
        rtp = [b[4:] for b in selected if b[1] == 0]
        largest = max(map(len, rtp))
        timestamps = [int.from_bytes(p[4:8], "big") for p in rtp if p[1] & 0x80]
        # Forward wrap of the RTP clock is not a backwards step.
        backwards = sum((b - a) % (1 << 32) > (1 << 31) for a, b in pairwise(timestamps))
        if largest <= 1452 or len(timestamps) != frames or not backwards:
            raise ValueError(
                f"unexpected FFmpeg defaults: max={largest}, markers={len(timestamps)}, backwards={backwards}"
            )
        print("RTP backwards timestamps", backwards)
    return decode_reference(selected, sdp, frames)


def decode_reference(blocks, sdp, frames):
    with listener() as (sock, url), tempfile.TemporaryFile() as output, ffplay(url, output) as player:
        conn, _ = sock.accept()
        with conn, conn.makefile("rb") as src:
            conn.settimeout(5)
            probe["serve"](conn, src, url, blocks, sdp, max_blocks=0, timeout=8)
        # The probe sends the whole clip at once. FFplay still plays it at the source rate.
        status = player.wait(timeout=frames / FPS + 8)
        output.seek(0)
        log = output.read()
    if status:
        raise RuntimeError(log.decode(errors="replace"))
    checksums = probe["showinfo_checksums"](log)
    if len(checksums) != frames:
        raise RuntimeError(f"direct reference decoded {len(checksums)} of {frames} frames")
    return hashlib.sha256(b"".join(checksums)).hexdigest()


def trial(mtx, directory, limit):
    directory.mkdir()
    with server(mtx, directory) as (addr, _):
        url = f"rtsp://{addr}/live"
        cmd = command(limit, True)
        progress = directory / "progress.log"
        with progress.open("wb") as output:
            publisher = subprocess.Popen(cmd + [url], stdin=subprocess.DEVNULL, stdout=output)
            try:
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline and publisher.poll() is None:
                    frames = re.findall(rb"(?m)^frame=(\d+)", progress.read_bytes())
                    if frames and int(frames[-1]) >= 20:
                        break
                    time.sleep(0.005)
                else:
                    raise RuntimeError("publisher did not reach frame 20")
                result = watch(url, directory, publisher)
            finally:
                terminate(publisher)
    log = (directory / "server.log").read_text()
    changed = "1472 > 1452" in log
    if changed == limit or log.count("is reading from path 'live'") != 1 or " ERR " in log:
        raise RuntimeError(f"unexpected stream in {directory}")
    return [int(frames[-1]), int(changed), *result]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mediamtx", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    args.out.mkdir()
    with (args.out / "phase-2-interop.csv").open("x", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(
            ["rep", "pkt_size", "start_frame", "repacketized", "first_ms", "frames", "showinfo_sha256"]
        )
        expected = reference()
        for rep in range(1, 6):
            for limit in (True, False) if rep % 2 else (False, True):
                label = "1200" if limit else "default"
                row = [
                    rep,
                    label,
                    *trial(args.mediamtx.resolve(), args.out.resolve() / f"{rep}-{label}", limit),
                ]
                if row[-2] != 180 or row[-1] != expected:
                    raise RuntimeError(f"unexpected decoded frames: {row}")
                writer.writerow(row)
                f.flush()
                print(*row, flush=True)


if __name__ == "__main__":
    main()

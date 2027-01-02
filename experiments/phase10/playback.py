"""Decode H.264 and AAC from a live RTSP pull through a second relay."""

import argparse
import hashlib
import json
import re
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

EXPERIMENTS = Path(__file__).resolve().parents[1]
sys.path.extend([str(EXPERIMENTS), str(EXPERIMENTS / "phase9")])
from phase9.playback import client, encoder, viewer_command
from credentials import fingerprint, flags, issue
from host import BINARY, ROOT, relay, wait_for
from sync_markers import FPS, JOIN, analyze

SAMPLE_SECONDS = 8
RATE = 48000


@contextmanager
def upstream(args):
    directory = args.output / "upstream"
    if args.mediamtx is None:
        with relay(args.binary, directory, "--rtcp-ms", 1000) as (port, _):
            yield f"rtsp://127.0.0.1:{port}/upstream"
        return

    if sys.platform != "darwin":
        raise ValueError("--mediamtx requires the Phase 2 macOS executable")
    baseline = json.loads((ROOT / "docs/benchmarks/phase-2.json").read_text())
    if hashlib.sha256(args.mediamtx.read_bytes()).hexdigest() != baseline["binary_sha256"]:
        raise ValueError("expected the Phase 2 MediaMTX binary")
    sys.path.append(str(EXPERIMENTS / "phase2"))
    from phase2.run import server

    directory.mkdir()
    with server(args.mediamtx.resolve(), directory) as (address, _):
        yield f"rtsp://{address}/live"


def wait_frames(source, progress, minimum):
    until = time.monotonic() + minimum / FPS + 5
    while source.poll() is None and time.monotonic() < until:
        frames = re.findall(rb"(?m)^frame=(\d+)$", progress.read_bytes())
        if frames and int(frames[-1]) >= minimum:
            return
        time.sleep(0.01)
    raise RuntimeError(f"publisher did not reach frame {minimum}, see publisher.log")


def trial(args, keys):
    directory = args.output
    options = ["--health-ms", 100, "--rtcp-ms", 1000]
    if keys:
        issue(keys)
        (keys / "grants.txt").write_text(f"1 /live view {fingerprint(keys, 'viewer')}\n")
        options.extend(flags(keys))

    # Let the pull start before the viewer. MediaMTX first sends paired clock
    # reports around second 10. Limit encoder delay and AAC batching on that path.
    warmup = 10 if args.mediamtx else JOIN
    duration = warmup + JOIN + SAMPLE_SECONDS
    progress = directory / "progress.log"
    with upstream(args) as url, progress.open("wb") as output:
        pulls = directory / "pulls.txt"
        pulls.write_text(f"/live {url}\n")
        publish = [
            *encoder(duration, RATE, realtime=True),
            *(["-tune", "zerolatency", "-muxdelay", "0"] if args.mediamtx else []),
            "-f", "rtsp", "-rtsp_transport", "tcp", url,
        ]
        with client(directory, publish, output, log_name="publisher.log") as source:
            wait_frames(source, progress, 1)
            with relay(args.binary, directory, "--pulls", pulls, *options) as (port, _):
                wait_for(directory, "audio_health")
                # Join mid-GOP and decode every frame from the next IDR through EOF.
                wait_frames(source, progress, (warmup + 1) * FPS)
                scheme = "rtsps" if keys else "rtsp"
                view = viewer_command(args, keys, f"{scheme}://127.0.0.1:{port}/live")
                with client(directory, view) as viewer:
                    if source.wait(timeout=SAMPLE_SECONDS + 10):
                        raise RuntimeError("publisher failed, see publisher.log")
                    if viewer.wait(timeout=10):
                        raise RuntimeError("viewer failed, see ffmpeg.log")

    return {
        "upstream": "mediamtx" if args.mediamtx else "hakudo",
        "tls": args.tls,
        "duration_s": duration,
        "expected_join_s": warmup + JOIN,
        **analyze(directory, duration - warmup, RATE, mono=False, viewer=args.viewer),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--binary", type=Path, default=BINARY)
    parser.add_argument("--tls", action="store_true", help="require mutual TLS on the downstream relay")
    parser.add_argument("--mediamtx", type=Path, help="use the Phase 2 macOS binary as the upstream relay")
    parser.set_defaults(viewer="ffmpeg")
    args = parser.parse_args()
    args.output = args.output.resolve()
    args.output.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        result = trial(args, Path(tmp).resolve() if args.tls else None)
    (args.output / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    print(result)


if __name__ == "__main__":
    main()

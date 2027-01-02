"""Decode H.264 and AAC from a live RTSP pull through a second relay."""

import argparse
import hashlib
import json
import re
import sys
import tempfile
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path

EXPERIMENTS = Path(__file__).resolve().parents[1]
sys.path.extend([str(EXPERIMENTS), str(EXPERIMENTS / "phase9")])
from phase9.playback import client, encoder, viewer_command
from credentials import fingerprint, flags, issue
from host import BINARY, ROOT, entries, relay, wait_for
from sync_markers import FPS, JOIN, analyze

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


def decoded(directory, seconds):
    try:
        return analyze(directory, seconds + JOIN, RATE, mono=False, viewer="ffmpeg")
    except ValueError as error:
        return {"error": str(error)}


def trial(args, keys):
    directory = args.output
    options = ["--health-ms", 1000, "--rtcp-ms", 1000]
    if keys:
        issue(keys)
        (keys / "grants.txt").write_text(f"1 /live view {fingerprint(keys, 'viewer')}\n")
        options.extend(flags(keys))

    warmup = 10 if args.mediamtx and not args.early_join else JOIN
    low_delay = args.mediamtx is not None and not args.publisher_defaults
    duration = warmup + JOIN + args.seconds
    progress = directory / "progress.log"
    with upstream(args) as url, progress.open("wb") as output:
        pulls = directory / "pulls.txt"
        pulls.write_text(f"/live {url}\n")
        publish = [
            *encoder(duration, RATE, realtime=True),
            *(["-tune", "zerolatency", "-muxdelay", "0"] if low_delay else []),
            "-f", "rtsp", "-rtsp_transport", "tcp", url,
        ]
        with client(directory, publish, output, log_name="publisher.log") as source:
            wait_frames(source, progress, 1)
            with relay(args.binary, directory, "--pulls", pulls, *options) as (port, _):
                wait_for(directory, "pull_live")
                mid_gop = (warmup + JOIN // 2) * FPS
                wait_frames(source, progress, mid_gop)
                scheme = "rtsps" if keys else "rtsp"
                view = viewer_command(args, keys, f"{scheme}://127.0.0.1:{port}/live")
                with ExitStack() as clients:
                    viewer = clients.enter_context(client(directory, view))
                    if args.mediamtx:
                        direct = directory / "direct"
                        direct.mkdir()
                        control = clients.enter_context(client(direct, viewer_command(args, None, url)))
                    if source.wait(timeout=args.seconds + 10):
                        raise RuntimeError("publisher failed, see publisher.log")
                    if viewer.wait(timeout=10):
                        raise RuntimeError("viewer failed, see ffmpeg.log")
                    if args.mediamtx and control.wait(timeout=10):
                        raise RuntimeError("direct viewer failed, see direct/ffmpeg.log")

    [live] = entries(directory, "pull_live")
    [source_end] = entries(directory, "source_end")
    errors = ("missing", "audio_missing", "damaged", "audio_damaged", "incomplete", "audio_incomplete")
    if live["token"] != source_end["gen"] or any(int(source_end[k]) for k in errors):
        raise RuntimeError(f"unexpected change or damage to the stream: {source_end}")
    [viewer] = [row for row in entries(directory, "closed") if row["state"] == "Stage.Playing"]
    if viewer["reason"] != "source_end" or int(viewer["skipped"]) or int(viewer["audio_skipped"]):
        raise RuntimeError(f"viewer left early or skipped media: {viewer}")
    result = {
        "upstream": "mediamtx" if args.mediamtx else "hakudo",
        "low_delay": low_delay,
        "tls": args.tls,
        "duration_s": duration,
        "expected_join_s": warmup + JOIN,
        **decoded(directory, args.seconds),
    }
    if args.mediamtx:
        result["direct"] = decoded(direct, args.seconds)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--binary", type=Path, default=BINARY)
    parser.add_argument("--seconds", type=int, default=8, help="expected playback after joining, at least 8 seconds")
    parser.add_argument("--tls", action="store_true", help="require mutual TLS on the downstream relay")
    parser.add_argument("--mediamtx", type=Path, help="also decode directly from the Phase 2 macOS source")
    parser.add_argument("--early-join", action="store_true", help="start both viewers at second 3 instead of 11")
    parser.add_argument("--publisher-defaults", action="store_true", help="omit -tune zerolatency and -muxdelay 0 for MediaMTX")
    parser.set_defaults(viewer="ffmpeg")
    args = parser.parse_args()
    if args.seconds < 8:
        parser.error("--seconds must be at least 8")
    if (args.early_join or args.publisher_defaults) and not args.mediamtx:
        parser.error("--early-join and --publisher-defaults require --mediamtx")
    args.output = args.output.resolve()
    args.output.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        result = trial(args, Path(tmp).resolve() if args.tls else None)
    (args.output / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    print(result)
    if "error" in result or "error" in result.get("direct", {}):
        raise RuntimeError("playback missed the sync criteria, see result.json")


if __name__ == "__main__":
    main()

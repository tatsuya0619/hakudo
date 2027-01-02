"""Decode H.264 or H.265 with AAC from a live RTSP pull through a second relay."""

import argparse
import hashlib
import json
import re
import sys
import tempfile
import time
from collections import Counter
from contextlib import ExitStack, contextmanager
from itertools import pairwise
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
    with server(args.mediamtx.resolve(), directory, use_absolute_timestamp=args.absolute_timestamps) as (address, _):
        yield f"rtsp://{address}/live"


def wait_frames(source, progress, minimum):
    until = time.monotonic() + minimum / FPS + 5
    while source.poll() is None and time.monotonic() < until:
        frames = re.findall(rb"(?m)^frame=(\d+)$", progress.read_bytes())
        if frames and int(frames[-1]) >= minimum:
            return
        time.sleep(0.01)
    raise RuntimeError(f"publisher did not reach frame {minimum}, see publisher.log")


def decoded(directory, seconds, viewer, codec="h264"):
    try:
        result = analyze(directory, seconds + JOIN, RATE, mono=False, viewer=viewer, codec=codec)
    except (OSError, ValueError) as error:
        result = {"error": str(error)}

    # A bad marker offset and a reversal during playback are different failures.
    try:
        audio = (directory / "audio.log").read_text()
        stamps = re.findall(r"^frame:.*pts_time:(\S+)", audio, re.M)
        times = (None if t == "NOPTS" else float(t) for t in stamps)
        steps = Counter(round((b - a) * 1_000_000) for a, b in pairwise(times) if a is not None and b is not None)
    except (OSError, ValueError, OverflowError):
        return result
    if steps:
        result["audio_interval_us"] = {
            "min": min(steps), "max": max(steps),
            "non_increasing": sum(n for t, n in steps.items() if t <= 0),
        }
        result["audio_step_counts_us"] = dict(sorted(steps.items()))
    if viewer == "ffmpeg":
        try:
            log = (directory / "ffmpeg.log").read_text(errors="replace")
        except OSError:
            return result
        result["dts_warnings"] = log.count("non monotonically increasing dts")
    return result


def check_relay(directory):
    [live] = entries(directory, "pull_live")
    [source_end] = entries(directory, "source_end")
    errors = ("missing", "audio_missing", "damaged", "audio_damaged", "incomplete", "audio_incomplete")
    if live["token"] != source_end["gen"] or any(int(source_end[k]) for k in errors):
        raise RuntimeError(f"unexpected change or damage to the stream: {source_end}")
    [viewer] = [row for row in entries(directory, "closed") if row["state"] == "Stage.Playing"]
    if viewer["reason"] != "source_end" or int(viewer["skipped"]) or int(viewer["audio_skipped"]):
        raise RuntimeError(f"viewer left early or skipped media: {viewer}")


def trial(args, scratch):
    directory = args.output
    keys = scratch if args.tls else None
    options = ["--health-ms", 1000, "--rtcp-ms", args.rtcp_ms]
    if keys:
        issue(keys)
        (keys / "grants.txt").write_text(f"1 /live view {fingerprint(keys, 'viewer')}\n")
        options.extend(flags(keys))

    # The empty name keeps the single-relay logs in the output directory.
    relays = {}
    if args.compare_with:
        relays["previous"] = (args.compare_with, False)
    if args.compare_with or args.compare_clocks:
        relays["sender"] = (args.binary, False)
        relays["arrival"] = (args.binary, True)
    else:
        relays[""] = (args.binary, args.arrival_clock)
    warmup = 10 if args.mediamtx and not args.early_join else JOIN
    low_delay = args.mediamtx is not None and not args.publisher_defaults
    duration = warmup + JOIN + args.seconds
    progress = directory / "progress.log"
    with upstream(args) as url, progress.open("wb") as output:
        publish = [
            *encoder(duration, RATE, realtime=True, codec=args.codec, low_delay=low_delay),
            *(["-muxdelay", "0"] if low_delay else []),
            "-f", "rtsp", "-rtsp_transport", "tcp", url,
        ]
        with client(directory, publish, output, log_name="publisher.log") as source, ExitStack() as stack:
            wait_frames(source, progress, 1)
            commands = {}
            for name, (binary, arrival) in relays.items():
                pulls = scratch / f"{name or 'pulls'}.txt"
                option = " clock=arrival" if arrival else ""
                pulls.write_text(f"/live {url}{option}\n")
                port, _ = stack.enter_context(relay(binary, directory / name, "--pulls", pulls, *options))
                scheme = "rtsps" if keys else "rtsp"
                commands[name] = viewer_command(args, keys, f"{scheme}://127.0.0.1:{port}/live")
            if args.mediamtx:
                (directory / "direct").mkdir()
                commands["direct"] = viewer_command(args, None, url)
            for name in relays:
                wait_for(directory / name, "pull_live")
            wait_frames(source, progress, (warmup + JOIN // 2) * FPS)
            viewers = {name: stack.enter_context(client(directory / name, cmd)) for name, cmd in commands.items()}
            if source.wait(timeout=args.seconds + 10):
                raise RuntimeError("publisher failed, see publisher.log")
            for name, viewer in viewers.items():
                if viewer.wait(timeout=max(10, args.seconds * 0.06)):
                    raise RuntimeError(f"viewer failed, see {directory / name / (args.viewer + '.log')}")

    for name in relays:
        check_relay(directory / name)
    result = {
        "upstream": "mediamtx" if args.mediamtx else "hakudo",
        "codec": args.codec,
        "low_delay": low_delay,
        "absolute_timestamps": args.absolute_timestamps,
        "rtcp_ms": args.rtcp_ms,
        "viewer": args.viewer,
        "tls": args.tls,
        "duration_s": duration,
        "expected_join_s": warmup + JOIN,
    }
    for name in commands:
        row = decoded(directory / name, args.seconds, args.viewer, args.codec)
        if name:
            result[name] = row
        else:
            result["clock"] = "arrival" if args.arrival_clock else "sender"
            result.update(row)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--binary", type=Path, default=BINARY)
    parser.add_argument("--codec", choices=("h264", "h265"), default="h264")
    parser.add_argument("--seconds", type=int, default=8, help="expected playback after joining, at least 8 seconds")
    parser.add_argument("--tls", action="store_true", help="require mutual TLS on the downstream relay")
    parser.add_argument("--mediamtx", type=Path, help="also decode directly from the Phase 2 macOS source")
    parser.add_argument("--early-join", action="store_true", help="start both viewers at second 3 instead of 11")
    parser.add_argument("--publisher-defaults", action="store_true", help="omit -tune zerolatency and -muxdelay 0 for MediaMTX")
    parser.add_argument("--absolute-timestamps", action="store_true", help="enable useAbsoluteTimestamp on MediaMTX")
    clocks = parser.add_mutually_exclusive_group()
    clocks.add_argument("--arrival-clock", action="store_true", help="estimate A/V timing on the pulled path")
    clocks.add_argument("--compare-clocks", action="store_true", help="compare sender and arrival on one live source")
    clocks.add_argument("--compare-with", type=Path, help="decode with a previous binary and both current clocks")
    parser.add_argument("--rtcp-ms", type=int, default=1000, help="downstream SR interval, 10000 for the server default")
    parser.add_argument("--viewer", choices=("ffmpeg", "ffplay"), default="ffmpeg")
    parser.set_defaults(sync="audio")
    args = parser.parse_args()
    if args.seconds < 8:
        parser.error("--seconds must be at least 8")
    if not 1 <= args.rtcp_ms <= 60000:
        parser.error("--rtcp-ms must be between 1 and 60000")
    if (args.early_join or args.publisher_defaults or args.absolute_timestamps) and not args.mediamtx:
        parser.error("--early-join, --publisher-defaults and --absolute-timestamps require --mediamtx")
    if args.compare_with and not args.mediamtx:
        parser.error("--compare-with requires --mediamtx")
    args.output = args.output.resolve()
    args.output.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        result = trial(args, Path(tmp).resolve())
    (args.output / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    print(result)
    viewers = ("previous", "sender", "arrival", "direct")
    if "error" in result or any("error" in result.get(name, {}) for name in viewers):
        raise RuntimeError("playback missed the sync criteria, see result.json")


if __name__ == "__main__":
    main()

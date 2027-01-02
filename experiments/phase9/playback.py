"""Join a live H.264 + AAC publication and measure decoded A/V sync."""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from sync_markers import AUDIO, FPS, JOIN, VIDEO, analyze

EXPERIMENTS = Path(__file__).resolve().parents[1]
sys.path.extend([str(EXPERIMENTS / "phase3"), str(EXPERIMENTS / "phase8")])
from credentials import flags, issue
from host import BINARY, entries, relay, wait_for


def client_args(keys, role):
    if keys is None:
        return []
    return [
        "-tls_verify", "1", "-ca_file", keys / "ca.crt",
        "-cert_file", keys / f"{role}.crt", "-key_file", keys / f"{role}.key",
    ]


def encoder(duration, rate, *, mono=False, reverse=False, realtime=False, codec="h264", low_delay=False):
    # avsynctest has an audio pad followed by a video pad. Map them explicitly.
    source = f"avsynctest=s=640x360:fr={FPS}:sr={rate}:p=1:d={duration}[out1][out0]"
    first, second = ("0:a", "0:v") if reverse else ("0:v", "0:a")
    if codec == "h265":
        video_encoder = "libx265"
        bframes = 0 if low_delay else 3
        options = ["-x265-params", f"open-gop=1:scenecut=0:bframes={bframes}:b-adapt=0:pools=none:frame-threads=1"]
    else:
        video_encoder = "libx264"
        options = ["-sc_threshold", "0"]
    if low_delay:
        options.extend(["-tune", "zerolatency"])
    return [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostats",
        *(["-stats_period", "0.25", "-progress", "pipe:1", "-re"] if realtime else []),
        "-f", "lavfi", "-i", source,
        "-map", first, "-map", second, "-pix_fmt", "yuv420p", "-c:v", video_encoder,
        "-threads:v", "1", "-preset", "veryfast", "-g", str(FPS * JOIN), *options,
        "-c:a", "aac", "-ac", "1" if mono else "2", "-ar", str(rate),
    ]


def player(sync):
    return [
        "ffplay", "-hide_banner", "-stats", "-autoexit", "-noframedrop", "-sync", sync,
        "-vf", VIDEO, "-af", AUDIO,
    ]


def viewer_command(args, keys, url):
    transport = ["-rtsp_transport", "tcp", *client_args(keys, "viewer")]
    if args.viewer == "ffplay":
        return [*player(args.sync), *transport, url]
    return [
        "ffmpeg", "-hide_banner", "-nostats", "-copyts", "-threads", "1", *transport,
        "-i", url, "-map", "0:v", "-map", "0:a", "-vf", VIDEO, "-af", AUDIO,
        "-fps_mode", "passthrough", "-f", "null", "-",
    ]


@contextmanager
def client(directory, command, stdout=subprocess.DEVNULL, *, log_name=None):
    env = dict(os.environ, SDL_VIDEODRIVER="dummy", SDL_RENDER_DRIVER="software", SDL_AUDIODRIVER="dummy")
    with (directory / (log_name or f"{command[0]}.log")).open("wb") as log:
        proc = subprocess.Popen(
            command, cwd=directory, env=env, stdin=subprocess.DEVNULL, stdout=stdout, stderr=log,
        )
        try:
            yield proc
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()


def playback_progress(directory, viewer="ffplay"):
    log = (directory / f"{viewer}.log").read_text(errors="replace")
    clocks = re.findall(
        r"[-+]?\d+\.\d+ A-V:\s*[-+]?\d+\.\d+ fd=\s*\d+ aq=\s*\d+KB vq=\s*\d+KB", log
    )
    ended = entries(directory, "source_end")
    source = "no source_end"
    if ended:
        source = f"{ended[-1]['frames']} pictures, {ended[-1].get('audio_aus', 'unknown')} AAC units"
    return f"published={source}, last player clock={clocks[-1] if clocks else 'unavailable'}"


def play(args, keys, url):
    directory = args.output
    progress = directory / "progress.log"
    publish = [
        *encoder(args.duration, args.rate, mono=args.mono, reverse=args.reverse, realtime=True),
        *(["-muxdelay", "0"] if args.no_mux_delay else []),
        "-f", "rtsp", "-rtsp_transport", "tcp",
        *(["-pkt_size", str(args.packet_size)] if args.packet_size else []),
        *client_args(keys, "publisher"), url,
    ]
    view = viewer_command(args, keys, url)
    started = time.monotonic()
    with progress.open("wb") as output, client(directory, publish, output, log_name="publisher.log") as source:
        until = time.monotonic() + 10
        while source.poll() is None and time.monotonic() < until:
            if re.search(rb"(?m)^frame=[1-9]\d+", progress.read_bytes()):
                break
            time.sleep(0.01)
        else:
            raise RuntimeError("FFmpeg did not start the first GOP, see publisher.log")
        joined = time.monotonic()
        with client(directory, view) as viewer:
            until = time.monotonic() + args.duration + 15
            while source.poll() is None and viewer.poll() is None and time.monotonic() < until:
                time.sleep(0.05)
            try:
                if source.wait(timeout=2):
                    raise RuntimeError("publisher failed, see publisher.log")
            except subprocess.TimeoutExpired:
                raise RuntimeError("publisher timed out, see progress.log and publisher.log") from None
            finished = time.monotonic()
            try:
                if viewer.wait(timeout=max(10, args.duration * 0.06)):
                    raise RuntimeError(f"viewer failed, see {args.viewer}.log")
            except subprocess.TimeoutExpired as exc:
                raise RuntimeError(
                    f"{args.viewer} did not finish within {exc.timeout:g} s of publisher exit, "
                    f"{playback_progress(directory, args.viewer)}"
                ) from None
            drained = time.monotonic()
    return {
        "viewer": args.viewer,
        "master_clock": args.sync,
        "publisher_runtime_s": round(finished - started, 3),
        "player_start_s": round(joined - started, 3),
        "player_drain_s": round(drained - finished, 3),
    }


def check_session(directory, duration, rtcp_ms):
    [source] = entries(directory, "source_end")
    [viewer] = [row for row in entries(directory, "closed") if row["state"] == "Stage.Playing"]
    errors = ("missing", "duplicate", "late", "damaged", "incomplete",
              "audio_missing", "audio_damaged", "audio_incomplete")
    if int(source["frames"]) != duration * FPS or int(source["idr"]) != (duration + JOIN - 1) // JOIN:
        raise ValueError("incomplete video publication")
    if any(int(source[k]) for k in errors) or not int(source["audio_aus"]):
        raise ValueError("incomplete media, see source_end in server.log")
    if viewer["reason"] != "source_end" or any(int(viewer[k]) for k in ("pending", "skipped", "audio_skipped")):
        raise ValueError("incomplete viewer session")
    minimum_reports = 2 * ((duration - JOIN) * 1000 // rtcp_ms)
    if not int(viewer["rtp"]) or not int(viewer["audio_rtp"]) or int(viewer["rtcp_out"]) < minimum_reports:
        raise ValueError("expected both media tracks and repeated RTCP reports")
    return {
        "published_audio_aus": int(source["audio_aus"]),
        "viewer_video_rtp": int(viewer["rtp"]),
        "viewer_audio_rtp": int(viewer["audio_rtp"]),
        "viewer_rtcp": int(viewer["rtcp_out"]),
        "viewer_peak_queue_packets": int(viewer["peak_n"]),
        "viewer_peak_queue_ns": int(viewer["peak_ns"]),
    }


def trial(args, keys):
    options = []
    scheme = "rtsp"
    if keys is not None:
        issue(keys)
        options.extend(flags(keys))
        scheme = "rtsps"
    rtcp_ms = 1000 if args.duration < 60 else 10000
    if args.duration < 60:
        options.extend(["--rtcp-ms", str(rtcp_ms)])
    with relay(args.binary, args.output, *options) as (port, _):
        timing = play(args, keys, f"{scheme}://127.0.0.1:{port}/live")
        wait_for(args.output, "idle")
    return {
        "duration_s": args.duration,
        "tls": args.tls,
        "audio_first": args.reverse,
        "rate_hz": args.rate,
        "channels": 1 if args.mono else 2,
        "packet_size": args.packet_size,
        "no_mux_delay": args.no_mux_delay,
        "rtcp_ms": rtcp_ms,
        **timing,
        **check_session(args.output, args.duration, rtcp_ms),
        **analyze(args.output, args.duration, args.rate, args.mono, viewer=args.viewer),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--binary", type=Path, default=BINARY)
    parser.add_argument("--duration", type=int, default=16, help="publication length in seconds (at least 8)")
    parser.add_argument("--tls", action="store_true", help="use mutual TLS and temporary credentials")
    parser.add_argument("--reverse", action="store_true", help="publish the audio track first")
    parser.add_argument("--rate", type=int, default=48000, choices=(44100, 48000))
    parser.add_argument("--mono", action="store_true")
    parser.add_argument("--viewer", choices=("ffplay", "ffmpeg"), default="ffplay",
                        help="play with dummy devices or decode to a null sink with FFmpeg")
    parser.add_argument("--sync", choices=("audio", "video"), help="FFplay master clock (default audio)")
    parser.add_argument("--packet-size", type=int, help="override FFmpeg's default RTP packet size")
    parser.add_argument("--no-mux-delay", action="store_true", help="publish with FFmpeg -muxdelay 0")
    args = parser.parse_args()
    if args.viewer == "ffplay":
        args.sync = args.sync or "audio"
    elif args.sync:
        parser.error("--sync applies only to the FFplay viewer")
    if args.duration < 8:
        parser.error("use at least 8 seconds for five complete interior events")
    if args.packet_size is not None and not 1 <= args.packet_size <= 1472:
        parser.error("packet size must be between 1 and 1472 bytes")
    args.output.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        result = trial(args, Path(tmp).resolve() if args.tls else None)
    (args.output / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    print(result)


if __name__ == "__main__":
    main()

"""Compare direct decoding with two FFplay viewers that join the same GOP of an FFmpeg stream."""

import argparse
import json
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

from host import BINARY, ROOT, entries, relay, wait_for

sys.path.insert(0, str(ROOT / "experiments" / "phase2"))
import interop


def last_frame(directory):
    frames = re.findall(rb"(?m)^frame=(\d+)", (directory / "progress.log").read_bytes())
    return int(frames[-1]) if frames else 0


@contextmanager
def publish(url, directory, *, ffmpeg_defaults, extra_args=()):
    progress = directory / "progress.log"
    cmd = interop.playback_command(realtime=True, ffmpeg_defaults=ffmpeg_defaults)
    with progress.open("wb") as output, (directory / "ffmpeg.log").open("wb") as err:
        publisher = subprocess.Popen([*cmd, *extra_args, url], stdin=subprocess.DEVNULL, stdout=output, stderr=err)
        try:
            until = time.monotonic() + 10
            while time.monotonic() < until and publisher.poll() is None:
                if last_frame(directory) >= 20:
                    break
                time.sleep(0.005)
            else:
                raise RuntimeError(f"publisher did not reach frame 20 in {directory}")
            yield publisher
        finally:
            interop.terminate(publisher)


def completed_sources(directory, count):
    sources = entries(directory, "source_end")
    if len(sources) != count:
        raise RuntimeError(f"expected {count} source(s), see {directory}")
    for source in sources:
        if source["frames"] != "240" or source["idr"] != "4":
            raise RuntimeError(f"incomplete source, see {directory}")
        if any(int(source[k]) for k in ("missing", "duplicate", "late", "damaged", "incomplete")):
            raise RuntimeError(f"invalid source, see {directory}")
    return sources


@contextmanager
def stream(binary, directory, *, ffmpeg_defaults=False):
    with relay(binary, directory) as (port, _):
        url = f"rtsp://127.0.0.1:{port}/live"
        with publish(url, directory, ffmpeg_defaults=ffmpeg_defaults) as publisher:
            yield port, url, publisher
        wait_for(directory, "idle")
    completed_sources(directory, 1)


def trial(binary, directory, expected, *, ffmpeg_defaults=False):
    with stream(binary, directory, ffmpeg_defaults=ffmpeg_defaults) as (_, url, publisher):
        with ThreadPoolExecutor(max_workers=2) as pool:
            players = []
            for name in ("first", "second"):
                path = directory / name
                path.mkdir()
                players.append(pool.submit(interop.watch, url, path, publisher))
            results = [player.result() for player in players]
    readers = [line for line in entries(directory, "closed") if line["state"] == "Stage.Playing"]
    if len(readers) != 2 or any(r["reason"] != "source_end" or int(r["pending"]) for r in readers):
        raise RuntimeError(f"expected one source and two players, see {directory}")
    for _, frames, digest in results:
        if frames != 180 or digest != expected:
            raise RuntimeError(f"decode mismatch in {directory}: {results}")
    return {"showinfo_sha256": expected, "frames_each": 180, "first_decode_ms": [r[0] for r in results]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--binary", type=Path, default=BINARY)
    parser.add_argument(
        "--ffmpeg-defaults", action="store_true", help="use FFmpeg's default packet size and B-frame settings"
    )
    args = parser.parse_args()
    args.output.mkdir(parents=True)
    expected = interop.reference(ffmpeg_defaults=args.ffmpeg_defaults)
    result = trial(args.binary, args.output, expected, ffmpeg_defaults=args.ffmpeg_defaults)
    (args.output / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    print(result)


if __name__ == "__main__":
    main()

"""Check that two simultaneous FFplay viewers each decode only their own RTSP path."""

import argparse
import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from host import BINARY, entries, relay, wait_for
from playback import completed_sources, interop, publish

FFMPEG_DEFAULTS = {"/live": False, "/floor/camera-2": True}


def references(files):
    if files is None:
        return {
            path: interop.reference(ffmpeg_defaults=defaults)
            for path, defaults in FFMPEG_DEFAULTS.items()
        }
    expected = {}
    for path, file in zip(FFMPEG_DEFAULTS, files, strict=True):
        result = json.loads(file.read_text())
        digest = result.get("showinfo_sha256")
        valid = isinstance(digest, str) and re.fullmatch("[a-f0-9]{64}", digest)
        if result.get("frames_each") != 180 or not valid:
            raise ValueError(f"expected a SHA-256 digest for 180 reference frames in {file}")
        expected[path] = digest
    return expected


def watch_path(port, directory, path, expected):
    url = f"rtsp://127.0.0.1:{port}{path}"
    output = directory / path.lstrip("/")
    output.mkdir(parents=True)
    with publish(url, output, ffmpeg_defaults=FFMPEG_DEFAULTS[path]) as publisher:
        _, frames, digest = interop.watch(url, output, publisher)
    if frames != 180 or digest != expected:
        raise RuntimeError(f"decode mismatch on {path}: received {frames} frames with digest {digest}")
    return {"frames": frames, "showinfo_sha256": digest}


def check_sessions(directory):
    events = [r["event"] for r in entries(directory) if r["event"] in ("accepted", "closed", "refused")]
    if events != ["accepted"] * 4 + ["closed"] * 4:
        raise RuntimeError(f"expected four simultaneous connections, see {directory}")
    generations = {int(r["gen"]) for r in completed_sources(directory, 2)}
    closed = entries(directory, "closed")
    publishers = {
        int(r["token"]) for r in closed
        if r["state"] == "Stage.Recording" and r["token"] == r["gen"]
    }
    readers = [r for r in closed if r["state"] == "Stage.Playing"]
    if len(generations) != 2 or min(generations) < 1:
        raise RuntimeError(f"expected two distinct publication IDs, see {directory}")
    if publishers != generations or {int(r["gen"]) for r in readers} != generations:
        raise RuntimeError(f"expected one viewer per publication, see {directory}")
    if any(r["reason"] != "source_end" or int(r["pending"]) or int(r["skipped"]) for r in readers):
        raise RuntimeError(f"expected both viewers to finish without drops or pending data, see {directory}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--binary", type=Path, default=BINARY)
    parser.add_argument(
        "--references",
        type=Path,
        nargs=2,
        metavar=("ORIGINAL", "DEFAULTS"),
        help="reuse result.json from playback.py then playback.py --ffmpeg-defaults for this build",
    )
    args = parser.parse_args()
    args.output.mkdir(parents=True)
    expected = references(args.references)
    if len(set(expected.values())) != 2:
        raise RuntimeError("the two direct decodes must differ to detect crossed streams")
    with relay(args.binary, args.output) as (port, _):
        with ThreadPoolExecutor(max_workers=2) as pool:
            viewers = {
                path: pool.submit(watch_path, port, args.output, path, digest)
                for path, digest in expected.items()
            }
            results = {path: task.result() for path, task in viewers.items()}
        wait_for(args.output, "idle")
    check_sessions(args.output)
    (args.output / "result.json").write_text(json.dumps(results, indent=2) + "\n")
    print(results)


if __name__ == "__main__":
    main()

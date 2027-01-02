"""Compare mutually authenticated RTSPS playback with a direct FFplay decode."""

import argparse
import json
import sys
import tempfile
from pathlib import Path

from credentials import flags, issue

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "phase3"))
from host import BINARY, entries, relay, wait_for
from playback import completed_sources, interop, publish


def client_args(keys, name):
    return [
        "-tls_verify", "1",
        "-ca_file", keys / "ca.crt",
        "-cert_file", keys / f"{name}.crt",
        "-key_file", keys / f"{name}.key",
    ]


def trial(binary, directory, keys, expected):
    with relay(binary, directory, *flags(keys)) as (port, _):
        url = f"rtsps://127.0.0.1:{port}/live"
        with publish(url, directory, ffmpeg_defaults=True, extra_args=client_args(keys, "publisher")) as publisher:
            _, frames, digest = interop.watch(url, directory, publisher, extra_args=client_args(keys, "viewer"))
        wait_for(directory, "idle")
    completed_sources(directory, 1)
    readers = [r for r in entries(directory, "closed") if r["state"] == "Stage.Playing"]
    if len(readers) != 1 or readers[0]["reason"] != "source_end" or int(readers[0]["pending"]):
        raise RuntimeError(f"expected one complete viewing session, see {directory}")
    if frames != 180 or digest != expected:
        raise RuntimeError(f"RTSPS decode mismatch in {directory}: {frames} frames with digest {digest}")
    return {"frames": frames, "showinfo_sha256": digest}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--binary", type=Path, default=BINARY)
    parser.add_argument("--reference", type=Path, help="reuse result.json from phase3/playback.py --ffmpeg-defaults")
    args = parser.parse_args()
    args.output.mkdir(parents=True)
    if args.reference:
        reference = json.loads(args.reference.read_text())
        if reference["frames_each"] != 180:
            raise ValueError("expected a 180-frame reference")
        expected = reference["showinfo_sha256"]
    else:
        expected = interop.reference(ffmpeg_defaults=True)
    with tempfile.TemporaryDirectory() as tmp:
        keys = Path(tmp)
        issue(keys)
        result = trial(args.binary, args.output, keys, expected)
    (args.output / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    print(result)


if __name__ == "__main__":
    main()

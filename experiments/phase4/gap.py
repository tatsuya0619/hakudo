"""Isolate the effect of RTP sequence gaps on FFmpeg decoding with the same captured packets."""

import argparse
import json
import struct
from pathlib import Path

from recovery import (
    FIRST_SEQ,
    FRAMES,
    decoder,
    reference,
    report,
    run,
    save,
    sha,
    stream,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prepared", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    work, out = args.prepared, args.out
    out.mkdir()
    manifest = json.loads((work / "metadata.json").read_text())
    report.peak_window(work / "input.rtp", manifest["input"])
    if sha(work / "input.sdp") != manifest["sdp_sha256"]:
        raise ValueError("different SDP")
    frames, packets = stream(work / "input.rtp")
    sdp = (work / "input.sdp").read_bytes()
    index = reference(frames, sdp, out / "reference.log")
    trials = []
    for start in (600, 660):
        kept = [i for i, (frame, _) in enumerate(packets) if frame < 212 or frame >= start]
        missing = len(packets) - len(kept)
        for rewrite in (False, True):
            log = out / f"{start}-{rewrite}.log"
            decoded, errors = [], []
            with decoder(sdp, log, decoded, errors) as dest:
                for pos, seq in enumerate(kept):
                    data = bytearray(packets[seq][1])
                    if rewrite:
                        struct.pack_into("!H", data, 2, (FIRST_SEQ + pos) & 65535)
                    dest.sendall(struct.pack("!BBH", 36, 0, len(data)) + data)
            pictures = [index.get(digest) for _, digest in decoded]
            if errors or pictures[:212] != list(range(212)):
                raise ValueError("initial decoding failed")
            fresh = [n for n in pictures if n is not None and n >= start]
            trials.append(
                {
                    "restart_at": start,
                    "omitted_packets": missing,
                    "consecutive_seq": rewrite,
                    "expected": FRAMES - start,
                    "matched": len(fresh),
                    "continuous": fresh == list(range(start, FRAMES)),
                    "unmatched": pictures.count(None),
                    "bad_cseq": log.read_text().count("bad cseq"),
                }
            )
    save(
        out / "gap.json",
        {
            "ffmpeg": run.version("ffmpeg", "-version"),
            "input_sha256": manifest["input"]["normalized_sha256"],
            "first_omitted": 212,
            "trials": trials,
        },
    )


if __name__ == "__main__":
    main()

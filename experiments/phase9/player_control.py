"""Compare FFplay master clocks on one local MP4 with the same dummy output devices."""

import argparse
import json
import subprocess
import time
from pathlib import Path

from playback import client, encoder, player
from sync_markers import FPS, frames

SECONDS = 32
RATE = 48000


def measure(directory, movie, clock):
    directory.mkdir()
    started = time.monotonic()
    with client(directory, [*player(clock), movie]) as viewer:
        if viewer.wait(timeout=SECONDS + 15):
            raise RuntimeError(f"failed playback in {directory}")
        elapsed = time.monotonic() - started

    video = list(frames(directory / "video.log", 1 / FPS))
    audio = list(frames(directory / "audio.log", 1024 / RATE))
    if len(video) != SECONDS * FPS or len(audio) * 1024 != SECONDS * RATE:
        raise ValueError(f"unexpected frame counts in {directory}: {len(video)} video, {len(audio)} audio")
    return {
        "master_clock": clock,
        "elapsed_s": round(elapsed, 3),
        "video_frames": len(video),
        "audio_frames": len(audio),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--rounds", type=int, default=5)
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("use at least one pair of playbacks")
    args.output.mkdir(parents=True)
    movie = args.output.resolve() / "control.mp4"
    subprocess.run([*encoder(SECONDS, RATE), movie], check=True, timeout=20)
    result = {"duration_s": SECONDS, "trials": []}
    for index in range(args.rounds):
        for clock in (("audio", "video") if index % 2 == 0 else ("video", "audio")):
            directory = args.output / f"{index + 1}-{clock}"
            trial = measure(directory, movie, clock)
            print(trial, flush=True)
            result["trials"].append(trial)
    (args.output / "result.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()

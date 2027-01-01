"""Retry once with FFplay 100 ms after a planned disconnect or one caused by slow or stopped reads."""

import argparse
import json
import select
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from host import BINARY, entries
from playback import interop, last_frame, stream
from wire import Client

MODES = ("planned", "slow", "stop")


def interrupt(mode, port, directory):
    with closing(Client(port, rcvbuf=4096)) as peer:
        peer.play()
        while not (peer.read_block()[1] & 0x80):
            pass
        if mode == "planned":
            peer.close()
        deadline = time.monotonic() + 3.7
        next_read = time.monotonic()
        while time.monotonic() < deadline:
            for event in entries(directory, "closed"):
                if int(event["port"]) != peer.port:
                    continue
                reason = event["reason"]
                if mode == "planned":
                    if reason != "eof":
                        raise ValueError(f"unexpected planned disconnect: {event}")
                elif reason not in ("queue_timeout", "queue_bytes", "queue_packets") or not int(
                    event["pending"]
                ):
                    raise ValueError(f"expected queue limit: {event}")
                return reason, time.monotonic_ns()
            if (
                mode == "slow"
                and next_read <= time.monotonic()
                and select.select([peer.socket], [], [], 0)[0]
            ):
                data = peer.socket.recv(1024)
                next_read = time.monotonic() + len(data) / 32768
            time.sleep(0.005)
    raise TimeoutError(f"did not observe {mode} in time to reconnect in {directory}")


def reconnect(mode, port, directory, url, publisher, expected):
    path = directory / mode
    path.mkdir()
    reason, observed = interrupt(mode, port, directory)
    time.sleep(0.1)
    position = last_frame(directory)
    start = time.monotonic_ns()
    first_ms, frames, digest = interop.watch(url, path, publisher)
    remaining = 120 if position < 120 else 60
    if position >= 180 or frames != remaining or digest != expected[remaining]:
        raise RuntimeError(f"{mode} at frame {position}: expected the final {remaining} frames, see {path}")
    return {
        "reason": reason,
        "attempts": 1,
        "start_frame": position,
        "observed_to_decode_ms": round((start - observed) / 1e6 + first_ms, 3),
        "launch_to_decode_ms": round(first_ms, 3),
        "frames": frames,
    }


def trial(binary, directory, expected):
    with stream(binary, directory) as (port, url, publisher):
        with ThreadPoolExecutor(max_workers=len(MODES)) as pool:
            tasks = {
                mode: pool.submit(reconnect, mode, port, directory, url, publisher, expected)
                for mode in MODES
            }
            results = {mode: task.result() for mode, task in tasks.items()}
    players = [e for e in entries(directory, "closed") if e["state"] == "Stage.Playing"]
    resumed = [e for e in players if e["reason"] == "source_end" and not int(e["pending"])]
    if len(players) != 2 * len(MODES) or len(resumed) != len(MODES):
        raise RuntimeError(f"incomplete recovery, see {directory}")
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--binary", type=Path, default=BINARY)
    parser.add_argument("--rounds", type=int, default=3)
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("expected positive rounds")
    args.output.mkdir(parents=True)
    expected = {n: interop.reference(frames=n) for n in (60, 120)}
    results = []
    for i in range(args.rounds):
        results.append(trial(args.binary, args.output / str(i + 1), expected))
        print(results[-1], flush=True)
    report = {"showinfo_sha256": expected, "retry_ms": 100, "rounds": results}
    (args.output / "result.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()

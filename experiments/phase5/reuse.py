"""Record RSS after 1,000 viewers connect and leave. Repeat 10 times on the same Hakudo process."""

import argparse
import os
import subprocess
import time
from pathlib import Path

from evidence import checked_input, entries, first, read, require
from stability import BINARY, macos, prepare, relay, save, sha, verify_sources, wait_for


def repeat(out, port, pid, number, initial_fds, packets):
    with (out / f"loader-{number}.log").open("wb") as log:
        subprocess.run(
            [out / "watch", "-addr", f"127.0.0.1:{port}", "-mode", "steady", "-n", "1000", "-short"],
            cwd=out,
            env={"GOMAXPROCS": "14", "PATH": os.environ["PATH"]},
            stdout=log,
            stderr=log,
            timeout=90,
            check=True,
        )
    idle = wait_for(out, "idle", number)
    _, rss, fds = macos.process(pid)
    time.sleep(5)
    _, later, later_fds = macos.process(pid)
    require(initial_fds == fds == later_fds, "descriptor count did not recover")
    require(int(idle["accepted"]) == int(idle["closed"]) == number * 1001 and idle["refused"] == "0", "count")
    source = entries(out, "source_end")[-1]
    require(int(source["frames"]) == 68 * 30 and int(source["rtp"]) == packets, "source duration")
    peers = [r for r in entries(out, "closed") if r["gen"] == source["gen"] and r["state"] == "Stage.Playing"]
    require(len(peers) == 1000, "viewer count")
    for row in peers:
        require(
            int(row["rtp"]) == packets and not int(row["pending"]) and row["reason"] in ("eof", "source_end"),
            "send",
        )
    traffic = (out / "traffic.json").rename(out / f"traffic-{number}.json")
    data = read(traffic)
    require(len(data["Connections"]) == 1000, "client count")
    for c in data["Connections"]:
        require(
            c["Received"] == packets and not (c["Duplicate"] or c["Reordered"] or c["Cut"] or c["Timeout"]),
            "receive",
        )
    return {
        "cycle": number,
        "idle_rss": rss,
        "rss_after_5s": later,
        "fds": fds,
        "packets_each": packets,
        "max_lag_ns": max(w["MaxLagNS"] for w in data["Windows"]),
        "bytes": int(idle["bytes"]),
        "stream": int(idle["stream"]),
        "traffic_sha256": sha(traffic),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--binary", type=Path, default=BINARY)
    args = parser.parse_args()
    out, binary = args.out.resolve(), args.binary.resolve()
    meta = prepare(out, binary, 1000, ["steady"], short=True)
    verify_sources(out, binary, meta)
    packets = first(checked_input(out, meta), 68 * 30)
    started = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    cycles = []
    with relay(binary, out) as (port, process):
        _, rss, fds = macos.process(process.pid)
        for number in range(1, 11):
            data = repeat(out, port, process.pid, number, fds, packets)
            print(f"{number} RSS {data['idle_rss']} B, after 5s {data['rss_after_5s']} B", flush=True)
            cycles.append(data)
    verify_sources(out, binary, meta)
    save(
        out / "reuse.json",
        {
            "started": started,
            "host": meta["host"],
            "binary_sha256": meta["binary_sha256"],
            "loader_sha256": meta["loader_sha256"],
            "input_sha256": meta["input"]["normalized_sha256"],
            "source_sha256": sha(Path(__file__)),
            "server_log_sha256": sha(out / "server.log"),
            "initial_rss": rss,
            "initial_fds": fds,
            "cycles": cycles,
        },
    )


if __name__ == "__main__":
    main()

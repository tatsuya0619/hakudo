"""Compare 1 × 1,000 and 100 × 10 over loopback on a Mac, one trial at a time."""

import argparse
import os
import platform
import resource
import shutil
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

from results import LIMITS, ROOT, VIEWERS, check_input, order, report, summarize, verdict

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "phase3"))
from host import BINARY, entries, relay, wait_for
from load import fixture, macos, run, save, sha

SHARED = ("go.mod", "rtsp.go", "stream.go")


def sources(extra=()):
    files = [
        *extra,
        HERE.parent / "phase1/rtsp-probe.py",
        *(run.HERE / name for name in (*SHARED, "run.py", "fixture.py", "macos.py", "report.py")),
        *(HERE.parent / "phase3" / name for name in ("load.py", "host.py")),
        *(HERE / name for name in ("main.go", "measure.py", "results.py")),
    ]
    return {str(p.relative_to(ROOT)): sha(p) for p in files}


def prepare(out, binary, rounds, *, limits=LIMITS, extra=()):
    soft = resource.getrlimit(resource.RLIMIT_NOFILE)[0]
    if soft != resource.RLIM_INFINITY and soft < limits["max"] + 64:
        raise ValueError("too few file descriptors, try ulimit -Sn 2048")
    out.mkdir(parents=True)
    hashes = sources(extra)
    info = fixture.generate(out)
    check_input(info)
    report.peak_window(out / "input.rtp", info)
    stage = out / "loader"
    stage.mkdir()
    for name in SHARED:
        shutil.copyfile(run.HERE / name, stage / name)
    shutil.copyfile(HERE / "main.go", stage / "main.go")
    run.build_go(stage, out / "load")
    meta = {
        "rounds": rounds,
        "viewers": VIEWERS,
        "limits": limits,
        "host": platform.platform(),
        "cores": os.cpu_count(),
        "fd_limit": soft,
        "python": platform.python_version(),
        "blood": run.version("blood", "--version"),
        "ffmpeg": run.version("ffmpeg", "-version"),
        "go": run.version("go", "version"),
        "clock": macos.calibrate(),
        "load_average": os.getloadavg(),
        "load_procs": 14,
        "input": info,
        "sdp_sha256": sha(out / "input.sdp"),
        "source_sha256": hashes,
        "binary_sha256": sha(binary),
        "loader_sha256": sha(out / "load"),
    }
    save(out / "metadata.json", meta)
    return meta


def check_log(rows, paths, info):
    ends = [r for r in rows if r["event"] == "source_end"]
    closed = [r for r in rows if r["event"] == "closed"]
    publishers = [r for r in closed if r["state"] == "Stage.Recording"]
    viewers = [r for r in closed if r["state"] == "Stage.Playing"]
    generations = {r["gen"] for r in ends}
    if (
        len(ends) != paths or len(generations) != paths or len(publishers) != paths
        or {r["token"] for r in publishers} != generations
        or any(r["reason"] != "eof" or r["gen"] != r["token"] for r in publishers)
        or Counter(r["gen"] for r in viewers) != {g: VIEWERS // paths for g in generations}
        or len(closed) != paths + VIEWERS or int(rows[-1]["refused"])
        or any(r["status"] != "200" or int(r["pending"]) for r in closed)
    ):
        raise ValueError("unexpected connection history")
    for r in ends:
        if (
            int(r["rtp"]) != info["rtp_packets"] or int(r["frames"]) != info["frames"]
            or int(r["idr"]) != info["frames"] // info["gop"]
            or any(int(r[k]) for k in ("missing", "duplicate", "late", "damaged", "incomplete"))
        ):
            raise ValueError("incomplete publication")
    if any(r["reason"] not in ("eof", "source_end") or int(r["rtp"]) != info["rtp_packets"] for r in viewers):
        raise ValueError("incomplete viewer")
    return {
        "sources": len(ends), "viewers": len(viewers),
        "peak_reserved": int(rows[-1]["peak"]), "peak_stream": int(rows[-1]["peak_stream"]),
    }


def trial(binary, out, meta, rep, paths, *, transport=None, server_args=(), loader_args=()):
    limits = meta["limits"]
    flags = (
        "--max-connections", limits["max"],
        "--process-bytes", limits["process_limit"],
        "--stream-bytes", limits["stream_limit"],
    )
    directory = out / f"{rep:02}-{transport or paths}"
    row = dict(rep=rep, paths=paths, started=time.strftime("%Y-%m-%dT%H:%M:%S%z"), mode="setup")
    if transport:
        row["case"] = transport
    try:
        with relay(binary, directory, *flags, *server_args) as (port, proc):
            ready = wait_for(directory, "ready")
            if ready.get("transport", "rtsp") != (transport or "rtsp"):
                raise ValueError("unexpected listener transport")
            if any(int(ready[k]) != v for k, v in limits.items()):
                raise ValueError("unexpected effective limits")
            row["fd_before"] = macos.process(proc.pid)[2]
            cmd = [out / "load", "-port", str(port), "-paths", str(paths), *loader_args]
            row["mode"] = "load"
            with (directory / "load.log").open("wb") as err:
                child = subprocess.Popen(
                    cmd, cwd=out, stdout=subprocess.PIPE, stderr=err,
                    env={"GOMAXPROCS": str(meta["load_procs"])},
                )
                try:
                    row.update(run.watch(child, proc.pid, directory))
                finally:
                    run.terminate(child)
            row["mode"] = "shutdown"
            wait_for(directory, "idle")
            row["fd_after"] = macos.process(proc.pid)[2]
        row.update(check_log(entries(directory), paths, meta["input"]))
        row["mode"] = "complete"
    except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as error:
        row["mode"] += f" failed ({type(error).__name__})"
        (directory / "error.log").write_text(f"{error}\n")
    save(directory / "result.json", row)
    print(directory.name, verdict(row, limits), flush=True)
    return row


def finish(out, binary, meta, rows, *, extra=()):
    if (
        sources(extra) != meta["source_sha256"]
        or sha(binary) != meta["binary_sha256"]
        or sha(out / "load") != meta["loader_sha256"]
    ):
        raise ValueError("source or executable changed")
    report.peak_window(out / "input.rtp", meta["input"])
    if sha(out / "input.sdp") != meta["sdp_sha256"]:
        raise ValueError("SDP changed")
    fields = dict.fromkeys((k for row in rows for k in row), 0)
    report.save_csv(out / "runs.csv", [fields | row for row in rows])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--binary", type=Path, default=BINARY)
    parser.add_argument("--rounds", type=int, choices=(1, 5), default=5)
    args = parser.parse_args()
    out, binary = args.out.resolve(), args.binary.resolve()
    meta = prepare(out, binary, args.rounds)
    rows = [trial(binary, out, meta, rep, paths) for rep, paths in order(args.rounds)]
    finish(out, binary, meta, rows)
    summarize(out)


if __name__ == "__main__":
    main()

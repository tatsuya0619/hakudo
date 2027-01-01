"""Run one server at a time on a Mac and compare results over the Phase 2 measurement window."""

import argparse
import json
import os
import platform
import resource
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import sessions
from cases import HERE, ROOT, ROUNDS, cases, order, report

sys.path.insert(0, str(HERE.parent / "phase3"))
from host import BINARY, entries, relay, wait_for
from load import fixture, macos, run, save, sha


@contextmanager
def server(case, path, binaries):
    path.mkdir()
    if case.parallelism:
        with run.server(binaries["mediamtx"], path, case.queue, 10, case.parallelism) as endpoint:
            yield endpoint
    else:
        binary = binaries["original" if case.server == "original" else "hakudo"]
        with relay(binary, path, *case.flags) as (port, proc):
            yield f"127.0.0.1:{port}", proc.pid


def sources():
    files = [
        run.CONFIG,
        HERE.parent / "phase1/rtsp-probe.py",
        run.HERE / "go.mod",
        *[f for f in run.HERE.glob("*.go") if not f.name.endswith("_test.go")],
        *[run.HERE / f for f in ("fixture.py", "macos.py", "run.py", "report.py")],
        *[HERE.parent / "phase3" / f for f in ("host.py", "load.py")],
        *[HERE / f for f in ("cases.py", "sessions.py", "measure.py")],
    ]
    return {str(f.relative_to(ROOT)): sha(f) for f in sorted(files)}


def prepare(out, binaries, suite, rounds):
    need = max(case.n for _, case in order(suite, rounds)) + 64
    fd_limit = resource.getrlimit(resource.RLIMIT_NOFILE)[0]
    if fd_limit != resource.RLIM_INFINITY and fd_limit < need:
        raise ValueError("too few file descriptors")
    ref = json.loads((ROOT / "docs/benchmarks/phase-2.json").read_text())
    if "mediamtx" in binaries and sha(binaries["mediamtx"]) != ref["binary_sha256"]:
        raise ValueError("expected official MediaMTX v1.23.0 darwin_arm64")
    out.mkdir(parents=True)
    info = fixture.generate(out)
    if info["normalized_sha256"] != ref["input"]["normalized_sha256"]:
        raise ValueError("different RTP fixture")
    run.build_go(run.HERE, out / "load")
    manifest = {
        "suite": suite,
        "rounds": rounds,
        "flags": {case.key: case.flags for case in cases(suite)},
        "start": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "host": platform.platform(),
        "cores": os.cpu_count(),
        "fd_limit": fd_limit,
        "load_average": os.getloadavg(),
        "python": platform.python_version(),
        "go": run.version("go", "version"),
        "ffmpeg": run.version("ffmpeg", "-version"),
        "blood": run.version("blood", "--version"),
        "clock": macos.calibrate(),
        "binary_sha256": {k: sha(p) for k, p in binaries.items()},
        "loader_sha256": sha(out / "load"),
        "source_sha256": sources(),
        "input": info,
        "sdp_sha256": sha(out / "input.sdp"),
    }
    save(out / "metadata.json", manifest)
    return manifest


def trial(out, binaries, case, rep, info):
    path = out / f"{rep:02}-{case.key}"
    started = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    with server(case, path, binaries) as (addr, pid):
        _, idle, fds = macos.process(pid)
        cmd = [
            out / "load",
            "-addr",
            addr,
            "-mode",
            case.mode,
            "-n",
            str(case.n),
            "-sessions",
            path / "sessions.json",
        ]
        child = subprocess.Popen(cmd, cwd=out, stdout=subprocess.PIPE, env={"GOMAXPROCS": "14"})
        try:
            data = run.watch(child, pid, path)
        finally:
            run.terminate(child)
        if not case.parallelism:
            wait_for(path, "idle")
            if macos.process(pid)[2] != fds:
                raise ValueError(f"unreleased descriptors: {path}")
    rows = [] if case.parallelism else entries(path)
    save(path / "received.json", data)
    counts = sessions.summarize(case, path, rows, info["rtp_packets"], info["frames"])
    for name, group in counts.items():
        data[name].update(group)
    data.update(case=case.key, rep=rep, started=started, idle=idle)
    save(path / "result.json", data)
    g, a = data["Regular"], data["Affected"]
    print(
        f"{path.name} cpu {data['cpu']:.2f}%, peak {data['peak'] / 2**20:.2f} MiB, "
        f"p99 {g['Delay']['P99us'] / 1000:.3f} ms, regular {g['Received']}/{g['Expected']}, "
        f"affected {a['Received']}/{a['Expected']}, cuts {g['Cuts']}+{a['Cuts']}, "
        f"host {data['host_pct']:.1f}%, lag {data['SendLag']['MaxUs'] / 1000:.2f} ms",
        flush=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--suite", choices=["smoke", "tuning", "main", "buffer"], default="main")
    parser.add_argument("--hakudo", type=Path, default=BINARY)
    parser.add_argument("--original", type=Path, help="original Hakudo binary for the tuning suite")
    parser.add_argument("--mediamtx", type=Path)
    args = parser.parse_args()
    suite, out = args.suite, args.out.resolve()
    other = "original" if suite == "tuning" else "mediamtx"
    if not getattr(args, other):
        parser.error(f"--{other} is required for {suite}")
    binaries = {"hakudo": args.hakudo.resolve(), other: getattr(args, other).resolve()}
    rounds = 1 if suite == "smoke" else ROUNDS
    meta = prepare(out, binaries, suite, rounds)
    report.peak_window(out / "input.rtp", meta["input"])
    for rep, case in order(suite, rounds):
        trial(out, binaries, case, rep, meta["input"])
    if sources() != meta["source_sha256"] or any(
        sha(p) != meta["binary_sha256"][k] for k, p in binaries.items()
    ):
        raise ValueError("source or binary changed during measurement")


if __name__ == "__main__":
    main()

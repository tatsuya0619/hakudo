"""Compare normal delivery of the same RTP packets at different send spans within a frame."""

import argparse
import json
import os
import platform
import resource
import shutil
import subprocess
import time
from contextlib import nullcontext
from pathlib import Path

from cases import HERE, ROOT, ROUNDS, Case, report
from results import validate_meta

PATTERNS = {
    "frame": ("frame", 0),
    "split": ("even", 0),
    **{f"even{ms}": ("even", ms) for ms in (5, 10, 15, 20, 25, 30)},
    "tail20": ("tail", 20),
}
SERVERS = ("mtx1", "cut", "mtx2")
DIRECT = Case("direct", 1)
SIZES = {"main": (1, 1000), "500": (500,)}
GO_FILES = [
    HERE / "pacing.go",
    *(HERE.parent / "phase2" / f"{k}.go" for k in ("stream", "rtsp", "reader", "direct")),
]


def order(pilot=False, suite="main"):
    cases = [DIRECT, *(Case(s, n) for n in SIZES[suite] for s in SERVERS)]
    keys = {f"{name}-{c.key}": (name, c) for name in PATTERNS for c in cases}
    for key, rep in report.sequence({"cases": list(keys), "rounds": 1 if pilot else ROUNDS}):
        name, case = keys[key]
        extreme = name in {"even5", "even30"} and (case == DIRECT or case.n == 1000)
        if not pilot or name == "even25" or extreme:
            yield rep, name, case


def build(out):
    from measure import run

    for source in GO_FILES:
        shutil.copy(source, out)
    names = [p.name for p in GO_FILES]
    subprocess.run(["go", "vet", *names], cwd=out, check=True)
    run.build_go(out, "load", *names)


def sources():
    from measure import sha
    from measure import sources as original

    return original() | {
        str(p.relative_to(ROOT)): sha(p) for p in (Path(__file__).resolve(), HERE / "pacing.go")
    }


def main_reference(directory):
    path = directory.parent / "main/metadata.json"
    if not path.is_file():
        raise ValueError(f"missing Phase 4 main measurement: {path}")
    ref = json.loads(path.read_text())
    if ref["suite"] != "main":
        raise ValueError("expected a Phase 4 main measurement")
    if set(ref["binary_sha256"]) not in ({"hakudo", "mediamtx"}, {"myaku", "mediamtx"}):
        raise ValueError("unexpected Phase 4 servers")
    validate_meta(ref)
    return ref


def check_reference(meta, ref):
    if any(
        meta[k] != ref[k] for k in ("binary_sha256", "sdp_sha256", "host", "cores", "go", "ffmpeg", "blood")
    ):
        raise ValueError("different server or environment from Phase 4")
    if any(
        meta["input"][k] != ref["input"][k]
        for k in ("normalized_sha256", "frames", "fps", "rtp_packets", "gop")
    ):
        raise ValueError("different input")
    shared = ref["source_sha256"]
    additions = {"experiments/phase4/pacing.go", "experiments/phase4/pacing.py"}
    if (
        meta["source_sha256"].keys() - shared.keys() != additions
        or not shared.items() <= meta["source_sha256"].items()
    ):
        raise ValueError("different shared measurement sources")


def prepare(out, binaries, pilot, suite):
    from measure import fixture, macos, run, save, sha

    reference = main_reference(out)
    limit = resource.getrlimit(resource.RLIMIT_NOFILE)[0]
    if limit != resource.RLIM_INFINITY and limit < 1064:
        raise ValueError("need at least 1064 file descriptors")
    if reference["binary_sha256"] != {k: sha(p) for k, p in binaries.items()}:
        raise ValueError("different server binary from Phase 4")
    out.mkdir(parents=True)
    info = fixture.generate(out)
    if (
        info["normalized_sha256"] != reference["input"]["normalized_sha256"]
        or sha(out / "input.sdp") != reference["sdp_sha256"]
    ):
        raise ValueError("different input from Phase 4")
    build(out)
    meta = {
        "pilot": pilot,
        "suite": suite,
        "rounds": 1 if pilot else ROUNDS,
        "patterns": PATTERNS,
        "start": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "host": platform.platform(),
        "cores": os.cpu_count(),
        "fd_limit": limit,
        "load_average": os.getloadavg(),
        "go": run.version("go", "version"),
        "python": platform.python_version(),
        "ffmpeg": run.version("ffmpeg", "-version"),
        "blood": run.version("blood", "--version"),
        "clock": macos.calibrate(),
        "input": info,
        "sdp_sha256": sha(out / "input.sdp"),
        "source_sha256": sources(),
        "loader_sha256": sha(out / "load"),
        "binary_sha256": reference["binary_sha256"],
    }
    check_reference(meta, reference)
    save(out / "metadata.json", meta)
    return meta


def trial(out, binaries, label, case, rep, info):
    from measure import entries, macos, run, save, server, sessions, wait_for

    path = out / f"{rep:02}-{label}-{case.key}"
    started = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    if case == DIRECT:
        path.mkdir()
        endpoint = nullcontext(("direct", 0))
    else:
        endpoint = server(case, path, binaries)
    with endpoint as (addr, pid):
        fds = macos.process(pid)[2] if pid else 0
        for name in ("input.rtp", "input.sdp"):
            (path / name).symlink_to(Path("..") / name)
        pattern, span = PATTERNS[label]
        cmd = [out / "load", "-addr", addr, "-n", str(case.n), "-pattern", pattern, "-span", f"{span}ms"]
        child = subprocess.Popen(cmd, cwd=path, env={"GOMAXPROCS": "14"}, stdout=subprocess.PIPE)
        try:
            data = run.watch(child, pid, path)
        finally:
            run.terminate(child)
        if case.server == "cut":
            wait_for(path, "idle")
            if macos.process(pid)[2] != fds:
                raise ValueError(f"unreleased descriptors: {path}")
    data.update(rep=rep, case=case.key, mode=label, started=started)
    save(path / "received.json", data)
    g = data["Regular"]
    if case != DIRECT:
        rows = entries(path) if case.server == "cut" else []
        counts = sessions.summarize(case, path, rows, info["rtp_packets"], info["frames"])
        g.update(counts["Regular"])
    save(path / "result.json", data)
    print(
        f"{path.name} cpu {data['cpu']:.2f}%, rss {data['peak'] / 2**20:.2f} MiB, "
        f"p99 {g['Delay']['P99us'] / 1000:.3f} ms, complete {data['Complete']['P99us'] / 1000:.3f} ms, "
        f"received {g['Received']}/{g['Expected']}, after {g['AfterEnd']}, "
        f"span {data['Span']['P50us'] / 1000:.3f} ms, p99 errors (µs) "
        f"span {data['SpanError']['P99us']:.1f} gap {data['GapError']['P99us']:.1f}, "
        f"max lag {data['SendLag']['MaxUs'] / 1000:.3f} ms",
        flush=True,
    )


def main():
    from measure import BINARY, sha

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="new output directory next to the 'main' directory")
    parser.add_argument("--hakudo", type=Path, default=BINARY)
    parser.add_argument("--mediamtx", type=Path, required=True)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--pilot", action="store_true", help="run a pilot to check send timing")
    modes.add_argument(
        "--suite", default="main", choices=SIZES, help="test 1 and 1,000 viewers or 500 viewers separately"
    )
    args = parser.parse_args()
    out = args.out.resolve()
    binaries = {"hakudo": args.hakudo.resolve(), "mediamtx": args.mediamtx.resolve()}
    meta = prepare(out, binaries, args.pilot, args.suite)
    for rep, label, case in order(args.pilot, args.suite):
        trial(out, binaries, label, case, rep, meta["input"])
    if meta["source_sha256"] != sources() or meta["loader_sha256"] != sha(out / "load"):
        raise ValueError("measurement sources or loader changed")
    if meta["binary_sha256"] != {k: sha(p) for k, p in binaries.items()}:
        raise ValueError("server binary changed")
    report.peak_window(out / "input.rtp", meta["input"])


if __name__ == "__main__":
    main()

"""Run steady, churn, slow, and stop tests in sequence on the same Mac and save the raw results."""

import argparse
import csv
import json
import os
import platform
import resource
import select
import shutil
import subprocess
import sys
import time
from collections import Counter
from contextlib import closing
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "phase4"))
import recovery
from measure import BINARY, ROOT, fixture, macos, relay, run, save, sha, wait_for
from wire import Client, rtp

MODES = ("steady", "churn", "slow", "stop")
SECOND = 1_000_000_000
STEP = SECOND // 10
SHARED = ("go.mod", "rtsp.go", "stream.go")


def sources():
    files = [
        *[p for p in HERE.glob("*.go") if not p.name.endswith("_test.go")],
        Path(__file__).resolve(),
        HERE.parent / "phase1/rtsp-probe.py",
        *[run.HERE / name for name in (*SHARED, "fixture.py", "macos.py", "run.py", "report.py")],
        *[HERE.parent / "phase3" / name for name in ("host.py", "load.py", "wire.py")],
        *[HERE.parent / "phase4" / name for name in ("measure.py", "sessions.py", "cases.py", "recovery.py")],
        *sorted((ROOT / "server").glob("*.blood")),
        ROOT / "server/package.lock",
    ]
    return {str(p.relative_to(ROOT)): sha(p) for p in sorted(files)}


def prepare(out, binary, viewers, modes, short):
    fd_limit = resource.getrlimit(resource.RLIMIT_NOFILE)[0]
    if fd_limit != resource.RLIM_INFINITY and fd_limit < viewers + 64:
        raise ValueError("too few file descriptors")
    out.mkdir(parents=True)
    source_hashes = sources()
    info = fixture.generate(out)
    ref = json.loads((ROOT / "docs/benchmarks/phase-2.json").read_text())
    if info["normalized_sha256"] != ref["input"]["normalized_sha256"]:
        raise ValueError("different RTP fixture")
    frames, packets = recovery.stream(out / "input.rtp")
    positions = recovery.reference(frames, (out / "input.sdp").read_bytes(), out / "reference.log")
    counts = Counter(n for n, _ in packets)
    save(out / "packets.json", [counts[n] for n in range(len(frames))])
    build = out / "loader"
    build.mkdir()
    for name in SHARED:
        shutil.copyfile(run.HERE / name, build / name)
    for src in HERE.glob("*.go"):
        if not src.name.endswith("_test.go"):
            shutil.copyfile(src, build / src.name)
    run.build_go(build, out / "watch")
    manifest = {
        "short": short,
        "viewers": viewers,
        "modes": modes,
        "host": platform.platform(),
        "processor": run.version("sysctl", "-n", "machdep.cpu.brand_string"),
        "cores": os.cpu_count(),
        "gomaxprocs": 14,
        "fd_limit": fd_limit,
        "python": platform.python_version(),
        "go": run.version("go", "version"),
        "ffmpeg": run.version("ffmpeg", "-version"),
        "blood": run.version("blood", "--version"),
        "clock": macos.calibrate(),
        "binary_sha256": sha(binary),
        "loader_sha256": sha(out / "watch"),
        "source_sha256": source_hashes,
        "input": info,
        "sdp_sha256": sha(out / "input.sdp"),
        "rtp_sha256": sha(out / "input.rtp"),
        "packets_sha256": sha(out / "packets.json"),
        "idr": {str(n): digest.hex() for digest, n in positions.items() if n % fixture.GOP == 0},
    }
    save(out / "metadata.json", manifest)
    return manifest


def verify_sources(out, binary, manifest):
    if sha(binary) != manifest["binary_sha256"] or sources() != manifest["source_sha256"]:
        raise ValueError("source or binary changed")
    for key, name in (
        ("loader", "watch"),
        ("sdp", "input.sdp"),
        ("rtp", "input.rtp"),
        ("packets", "packets.json"),
    ):
        if sha(out / name) != manifest[key + "_sha256"]:
            raise ValueError(f"{name} changed")


def start(child, port):
    if not select.select([child.stdout], [], [], 30)[0]:
        raise TimeoutError("waiting for all viewers")
    fields = child.stdout.readline().split()
    if len(fields) != 3 or fields[0] != b"BEGIN":
        raise RuntimeError("loader failed before playback")
    origin = time.monotonic_ns() + int(fields[1]) - time.time_ns()
    # Open one extra connection before streaming to retain a Session ID from this generation.
    with closing(Client(port)) as probe:
        probe.play()
        probe.call("TEARDOWN")
    if time.monotonic_ns() >= origin:
        raise TimeoutError("preflight crossed the start of the trial")
    return origin, int(fields[2]), probe


def republish(path, port, old):
    _, packets = recovery.stream(path / "input.rtp")
    fresh = [p for n, p in packets if n == fixture.GOP]
    batch = [rtp(700 + i, p[12:], timestamp=9000, marker=bool(p[1] & 128)) for i, p in enumerate(fresh)]
    with closing(Client(port)) as publisher, closing(Client(port)) as viewer:
        publisher.publish((path / "input.sdp").read_bytes())
        viewer.play()
        if viewer.session == old.session:
            raise ValueError("reused old session")
        publisher.send(*batch)
        viewer.expect(*batch)
        viewer.call("GET_PARAMETER", 454, session=old.session)
    wait_for(path, "idle", 2)
    return {"fresh_rtp": len(batch), "old_session_status": 454}


def samples(path, child, pid, origin, duration, idle_seconds):
    columns = (
        "ns",
        "cpu",
        "rss",
        "fds",
        "load_cpu",
        "load_rss",
        "load_fds",
        "user",
        "system",
        "idle",
        "nice",
        "active",
        "released",
    )
    active = 0
    released = False
    tail = b""
    end = duration * SECOND
    idle_start = None
    with (path / "samples.csv").open("w", newline="") as file, (path / "server.log").open("rb") as log:
        writer = csv.writer(file)
        writer.writerow(columns)
        target = 0
        while True:
            # Take the final CPU sample before the load generator exits.
            deadline = origin + target - (20_000_000 if target == end else 0)
            time.sleep(max(0, (deadline - time.monotonic_ns()) / SECOND))
            at = time.monotonic_ns() - origin
            server = macos.process(pid)
            times = macos.host()
            load = (-1, -1, -1)
            if target <= end and child.poll() is None:
                try:
                    load = macos.process(child.pid)
                except OSError:
                    if at < end or child.poll() is None:
                        raise
            lines = (tail + log.read()).split(b"\n")
            tail = lines.pop()
            for line in lines:
                if line.startswith(b"event=accepted "):
                    active += 1
                elif line.startswith(b"event=closed "):
                    active -= 1
                elif line.startswith(b"event=idle "):
                    released = True
            writer.writerow((at, *server, *load, *times, active, int(released)))
            if target % (300 * SECOND) == 0:
                print(
                    f"{path.name} {target // SECOND}/{duration}s, RSS {server[1]} B, FD {server[2]}, active {active}",
                    flush=True,
                )
                file.flush()
            if child.poll() is not None and (child.returncode or at < end):
                raise RuntimeError(f"load ended early or failed, see {path / 'loader.log'}")
            if at >= end:
                if idle_start is None and released and child.poll() is not None:
                    idle_start = at
                if idle_start is not None and at - idle_start >= idle_seconds * SECOND:
                    return idle_start
                if idle_start is None and at > end + 10 * SECOND:
                    raise TimeoutError("server or load did not finish")
            target += STEP


def trial(out, binary, mode, meta):
    path = out / mode
    path.mkdir()
    for name in ("input.rtp", "input.sdp"):
        shutil.copyfile(out / name, path / name)
    idle = 2 if meta["short"] else 60
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    print(stamp, mode, flush=True)
    with relay(binary, path) as (port, proc), (path / "loader.log").open("wb") as log:
        _, rss, fds = macos.process(proc.pid)
        cmd = [out / "watch", "-addr", f"127.0.0.1:{port}", "-mode", mode, "-n", str(meta["viewers"])]
        if meta["short"]:
            cmd.append("-short")
        env = {"GOMAXPROCS": str(meta["gomaxprocs"]), "PATH": os.environ["PATH"]}
        child = subprocess.Popen(cmd, env=env, cwd=path, stdout=subprocess.PIPE, stderr=log)
        try:
            origin, duration, old = start(child, port)
            idle_start = samples(path, child, proc.pid, origin, duration, idle)
        finally:
            run.terminate(child)
            child.stdout.close()
        check = republish(path, port, old)
        _, final_rss, final_fds = macos.process(proc.pid)
    if old.session.encode() in (path / "server.log").read_bytes():
        raise ValueError("session in server output")
    info = {
        "started": stamp,
        "seconds": duration,
        "idle_seconds": idle,
        "idle_start_ns": idle_start,
        "preflight_port": old.port,
        "initial_rss": rss,
        "initial_fds": fds,
        "final_rss": final_rss,
        "final_fds": final_fds,
        "republish": check,
        "sha256": {
            name: sha(path / name) for name in ("samples.csv", "server.log", "traffic.json", "loader.log")
        },
    }
    save(path / "trial.json", info)
    print(f"{mode} recorded, {idle}s idle and republish complete", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="new directory for raw results")
    parser.add_argument("--binary", type=Path, default=BINARY)
    parser.add_argument("--modes", choices=MODES, nargs="+", default=MODES)
    parser.add_argument("--short", action="store_true", help="check operation without a full verdict")
    parser.add_argument("--viewers", type=int, default=1000)
    args = parser.parse_args()
    if not 20 <= args.viewers <= 1000 or (not args.short and args.viewers != 1000):
        parser.error("use 1,000 viewers for a full run or 20 to 1,000 with --short")
    if len(set(args.modes)) != len(args.modes):
        parser.error("specify each mode only once")
    out, binary = args.out.resolve(), args.binary.resolve()
    meta = prepare(out, binary, args.viewers, args.modes, args.short)
    for mode in args.modes:
        verify_sources(out, binary, meta)
        trial(out, binary, mode, meta)
    verify_sources(out, binary, meta)


if __name__ == "__main__":
    main()

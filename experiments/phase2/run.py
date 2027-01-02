"""Run MediaMTX tests one at a time over loopback on the Mac mini."""

import argparse
import hashlib
import itertools
import json
import os
import platform
import re
import resource
import select
import signal
import socket
import statistics
import subprocess
import time
from contextlib import contextmanager, nullcontext
from pathlib import Path

import fixture
import macos

HERE = Path(__file__).resolve().parent
CONFIG = HERE.parent / "phase1" / "rtsp-only.yml"
MODES = ("normal", "slow", "stop")
# (viewers, mode, queue size, write timeout in seconds, server GOMAXPROCS, client GOMAXPROCS)
CASES = {str(n): (n, "normal", 512, 10, 14, 14) for n in (1, 10, 100, 250, 500, 1000)}
for action in ("slow", "stop", "late", "reconnect"):
    CASES[f"100-{action}"] = (100, action, 512, 10, 14, 14)
for action in MODES:
    CASES[f"q64-{action}"] = (100, action, 64, 10, 14, 14)
    CASES[f"t2-{action}"] = (100, action, 512, 2, 14, 14)
CASES["direct"] = (1000, "direct", 0, 0, 0, 14)
CASES["load4"] = (1000, "normal", 512, 10, 14, 4)
CASES["mtx4"] = (1000, "normal", 512, 10, 4, 14)
CASES["mtx1"] = (1000, "normal", 512, 10, 1, 14)
CASES["mtx2"] = (1000, "normal", 512, 10, 2, 14)
CASES["mtx2-load4"] = (1000, "normal", 512, 10, 2, 4)
for action in ("slow", "stop"):
    CASES[f"mtx2-{action}"] = (1000, action, 512, 10, 2, 14)
for action in MODES:
    CASES[f"mtx2-q64-{action}"] = (1000, action, 64, 10, 2, 14)


def terminate(child):
    if child.poll() is None:
        child.send_signal(signal.SIGINT)
        try:
            child.wait(5)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()


@contextmanager
def server(binary, path, queue=512, timeout=10, procs=14, *, use_absolute_timestamp=False):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        addr = f"127.0.0.1:{sock.getsockname()[1]}"
    config = path / "server.yml"
    template = CONFIG.read_text().replace("127.0.0.1:18554", addr)
    if use_absolute_timestamp:
        live = "  live:\n    source: publisher\n"
        if template.count(live) != 1:
            raise ValueError("expected a single live publisher in the MediaMTX test configuration")
        template = template.replace(live, live + "    useAbsoluteTimestamp: true\n")
    config.write_text(f"writeQueueSize: {queue}\nwriteTimeout: {timeout}s\n" + template)
    log = path / "server.log"
    with log.open("wb") as out:
        p = subprocess.Popen(
            [binary, config],
            env={"PATH": "/usr/bin:/bin", "GOMAXPROCS": str(procs)},
            cwd=path,
            stdout=out,
            stderr=subprocess.STDOUT,
        )
        try:
            for _ in range(200):
                time.sleep(0.02)
                if p.poll() is not None:
                    raise RuntimeError(log.read_text())
                if f"started with listeners on {addr} (TCP/RTSP)" in log.read_text():
                    time.sleep(0.2)
                    yield addr, p.pid
                    return
            raise TimeoutError(f"startup, check {log}")
        finally:
            terminate(p)


def watch(child, pid, path):
    pipe = child.stdout
    if not select.select([pipe], [], [], 15)[0] or pipe.readline() != b"BEGIN\n":
        raise RuntimeError("load process failed during setup or warmup")

    def snapshot():
        srv = macos.process(pid) if pid else (0, 0, 0)
        return (time.monotonic_ns(), *srv, *macos.process(child.pid))

    samples = []
    host_start = macos.host()
    start = time.monotonic_ns()
    while True:
        now = time.monotonic_ns()
        samples.append(snapshot())
        if now - start > 25e9:
            raise TimeoutError("measurement")
        if select.select([pipe], [], [], 0.1)[0]:
            if pipe.readline() != b"END\n":
                raise RuntimeError("missing END marker")
            break
    samples.append(snapshot())
    host_end = macos.host()
    result, _ = child.communicate(timeout=10)
    if child.returncode:
        raise RuntimeError("load process failed")
    data = json.loads(result)
    (path / "samples.json").write_text(json.dumps(samples))
    t, cpu, rss, fds, load_cpu, load_rss, load_fds = zip(*samples)
    dt = t[-1] - t[0]
    if abs(dt / 1e6 - data["ElapsedMs"]) > 50 or len(t) < 150 or abs(dt - 20e9) > 100e6:
        raise RuntimeError("sample window mismatch")
    data.update(
        {
            "sample_ms": dt / 1e6,
            "counts": len(t),
            "max_gap_ms": max(b - a for a, b in itertools.pairwise(t)) / 1e6,
            "cpu": (cpu[-1] - cpu[0]) * 100 / dt,
            "rss": statistics.median(rss),
            "peak": max(rss),
            "fds": max(fds),
            "load_cpu": (load_cpu[-1] - load_cpu[0]) * 100 / dt,
            "load_peak": max(load_rss),
            "load_fds": max(load_fds),
            "host_pct": macos.busy(host_start, host_end),
        }
    )
    return data


def reported_drops(log):
    counts = re.findall(r"reader is too slow, discarding (\d+) frames?\b", log)
    if len(counts) != log.count("reader is too slow"):
        raise ValueError("unrecognized slow reader log")
    return sum(map(int, counts))


def trial(binary, out, name, rep):
    n, mode, queue, timeout, procs, workers = CASES[name]
    path = out / f"{rep:02}-{name}"
    path.mkdir()
    srv = server(binary, path, queue, timeout, procs) if procs else nullcontext(("", None))
    started = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    with srv as (addr, pid):
        idle = macos.process(pid)[1] if pid else 0
        cmd = [out / "load", "-addr", addr, "-n", str(n), "-mode", mode]
        child = subprocess.Popen(cmd, cwd=out, stdout=subprocess.PIPE, env={"GOMAXPROCS": str(workers)})
        try:
            data = watch(child, pid, path)
        finally:
            terminate(child)
    log = (path / "server.log").read_text() if pid else ""
    if "remuxing them into smaller ones" in log or " ERR " in log:
        raise RuntimeError(f"unexpected MediaMTX event in {path}")
    if pid and log.count("is reading from path 'live'") != n + (mode == "reconnect"):
        raise RuntimeError(f"session count mismatch in {path}")
    data.update(
        {
            "case": name,
            "rep": rep,
            "started": started,
            "idle": idle,
            "settings": CASES[name],
            "slow_warnings": log.count("reader is too slow"),
            "reported_drops": reported_drops(log),
            "timeouts": log.count("i/o timeout"),
        }
    )
    (path / "result.json").write_text(json.dumps(data, indent=2) + "\n")
    g = data["Regular"]
    print(
        f"{path.name} p99 {g['Delay']['P99us'] / 1000:.2f} ms, missing {g['Missing']}, "
        f"server {data['cpu']:.1f}% {data['peak'] / 2**20:.1f} MiB, "
        f"load {data['load_cpu']:.1f}%, host {data['host_pct']:.1f}%",
        flush=True,
    )


def version(*args):
    return subprocess.check_output(args, text=True).splitlines()[0]


def build_go(cwd, output, *sources):
    sources = sources or (".",)
    subprocess.run(["go", "build", "-trimpath", "-buildvcs=false", "-o", output, *sources], cwd=cwd, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mediamtx", type=Path)
    parser.add_argument("out", type=Path, help="new directory for test results")
    parser.add_argument("--cases", choices=list(CASES), nargs="+", default=list(CASES))
    parser.add_argument("--rounds", type=int, default=5)
    args = parser.parse_args()
    if args.rounds < 1 or len(args.cases) != len(set(args.cases)):
        parser.error("expected positive rounds and unique cases")
    binary, out = args.mediamtx.resolve(), args.out.resolve()
    soft = resource.getrlimit(resource.RLIMIT_NOFILE)[0]
    need = max(CASES[k][0] * (2 if k == "direct" else 1) for k in args.cases) + 64
    if soft != resource.RLIM_INFINITY and soft < need:
        parser.error("too few file descriptors")
    if version(binary, "--version") != "v1.23.0":
        parser.error("expected MediaMTX v1.23.0")
    out.mkdir()
    meta = {
        "start": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "host": platform.platform(),
        "cores": os.cpu_count(),
        "fd_limit": soft,
        "python": platform.python_version(),
        "go": version("go", "version"),
        "ffmpeg": version("ffmpeg", "-version"),
        "ffplay": version("ffplay", "-version"),
        "mediamtx": version(binary, "--version"),
        "binary_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
        "clock": macos.calibrate(),
        "input": fixture.generate(out),
        "go_clock": "time.Since(epoch)",
        "python_resolution_ns": round(time.get_clock_info("monotonic").resolution * 1e9),
        "source_sha256": {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(
                [
                    CONFIG,
                    HERE.parent / "phase1" / "rtsp-probe.py",
                    HERE / "go.mod",
                    *HERE.glob("*.go"),
                    *[HERE / n for n in ["fixture.py", "macos.py", "run.py"]],
                ]
            )
            if not p.name.endswith("_test.go")
        },
        "rounds": args.rounds,
        "cases": args.cases,
    }
    build_go(HERE, out / "load")
    with server(binary, out) as (addr, _):
        subprocess.run([out / "load", "-addr", addr, "-mode", "capture"], cwd=out, timeout=12, check=True)
    meta["decode"] = fixture.check(out)
    meta["load_average"] = os.getloadavg()
    (out / "metadata.json").write_text(json.dumps(meta, indent=2) + "\n")
    for rep in range(1, args.rounds + 1):
        for name in args.cases if rep % 2 else reversed(args.cases):
            trial(binary, out, name, rep)


if __name__ == "__main__":
    main()

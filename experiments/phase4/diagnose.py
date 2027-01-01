"""Profile CPU, memory, and system calls on macOS in runs separate from the comparison."""

import argparse
import ctypes
import json
import re
import select
import subprocess
import time
from pathlib import Path

from cases import SERVERS, Case, report
from measure import macos, run, save, server, sha
from pacing import PATTERNS


def counters(pid):
    buf = ctypes.create_string_buffer(macos._TASK.size)
    if macos._read(pid, macos._PROC_PIDTASKINFO, buf) != len(buf):
        raise RuntimeError("incomplete proc_taskinfo")
    task = macos._TASK.unpack(buf)
    return time.monotonic_ns(), task[2], task[3], task[13], task[14]


def marker(pipe, expected):
    if not select.select([pipe], [], [], 25)[0] or pipe.readline().strip() != expected:
        raise ValueError(f"missing {expected!r}")


def pacing_args(work, binary, case, label):
    meta = json.loads((work / "metadata.json").read_text())
    if ("patterns" in meta) != (label is not None):
        raise ValueError(
            "use --pacing only with an input directory from pacing.py and always specify its mode"
        )
    if label is None:
        return []
    engine = "mediamtx" if case.parallelism else "hakudo"
    pattern, ms = PATTERNS[label]
    if (
        case.resync
        or meta["pilot"]
        or meta.get("suite", "main") != "main"
        or meta["patterns"][label] != [pattern, ms]
        or sha(work / "load") != meta["loader_sha256"]
        or sha(binary) != meta["binary_sha256"][engine]
        or sha(work / "input.sdp") != meta["sdp_sha256"]
    ):
        raise ValueError("expected the same programs, input and options as the pacing comparison")
    report.peak_window(work / "input.rtp", meta["input"])
    return ["-pattern", pattern, "-span", f"{ms}ms"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "prepared", type=Path, help="directory with input and the load binary from measure.py or pacing.py"
    )
    parser.add_argument("--pacing", choices=PATTERNS, help="use the same pacing pattern as pacing.py")
    parser.add_argument("binary", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--server", choices=SERVERS, default="cut")
    args = parser.parse_args()
    case, work, out = Case(args.server, 1000), args.prepared.resolve(), args.out.resolve()
    binary = args.binary.resolve()
    flags = pacing_args(work, binary, case, args.pacing)
    clock = macos.calibrate()
    with server(case, out, {"mediamtx": binary, "hakudo": binary}) as (addr, pid):
        if args.pacing:
            for name in ("input.rtp", "input.sdp"):
                (out / name).symlink_to(work / name)
        cmd = [work / "load", "-addr", addr, "-n", "1000", *flags]
        child = subprocess.Popen(
            cmd, cwd=out if args.pacing else work, env={"GOMAXPROCS": "14"}, stdout=subprocess.PIPE
        )
        try:
            marker(child.stdout, b"BEGIN")
            start = counters(pid)
            subprocess.run(
                ["sample", str(pid), "6", "1", "-file", out / "stacks.txt"], check=True, timeout=16
            )
            marker(child.stdout, b"END")
            end = counters(pid)
            with (out / "memory.txt").open("w") as f:
                subprocess.run(["vmmap", "-summary", str(pid)], stdout=f, check=True, timeout=8)
            data = json.loads(child.communicate(timeout=8)[0])
            if child.returncode or data["Regular"]["Received"] != 4528000 or data["Regular"]["Cuts"]:
                raise RuntimeError("profile affected delivery")
        finally:
            run.terminate(child)

    elapsed, user, system, unix, csw = (b - a for a, b in zip(start, end, strict=True))
    scale = clock["ns_numer"] / clock["ns_denom"] / 1e6
    text = (out / "stacks.txt").read_text()
    tops = text.split("Sort by top of stack, same collapsed", 1)[1].split("Binary Images:", 1)[0]
    calls = re.findall(r"^\s+(\S+) +\(in libsystem_kernel\.dylib\) +(\d+)\s*$", tops, re.MULTILINE)
    memory = (out / "memory.txt").read_text()
    zone = next(line.split() for line in memory.splitlines() if "DefaultMallocZone_" in line)
    summary = {
        "binary_sha256": sha(binary),
        "server": case.server,
        "elapsed_ms": elapsed / 1e6,
        "received": data["Regular"]["Received"],
        "user_ms": user * scale,
        "system_ms": system * scale,
        "unix_syscalls": unix,
        "context_switches": csw,
        "kernel_leaf_samples": {k: int(n) for k, n in calls},
        "writable_resident": re.search(r"Writable regions: .*?resident=([0-9.KMG]+)", memory)[1],
        "malloc_resident": zone[2],
        "malloc_allocated": zone[6],
    }
    if args.pacing:
        summary.update(
            mode=args.pacing,
            loader_sha256=sha(work / "load"),
            writes=data["Writes"],
            completed=data["CompleteFrames"],
            after_end=data["Regular"]["AfterEnd"],
            span_us=data["Span"]["P50us"],
            max_lag_us=data["SendLag"]["MaxUs"],
        )
    save(out / "profile.json", summary)
    print(summary)


if __name__ == "__main__":
    main()

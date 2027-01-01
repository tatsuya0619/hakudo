"""Check the relay and measurement procedure with the Phase 2 video, load generator, and receivers."""

import argparse
import hashlib
import json
import os
import platform
import resource
import shutil
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

from host import BINARY, ROOT, entries, relay, wait_for

sys.path.insert(0, str(ROOT / "experiments" / "phase2"))
import fixture
import macos
import report
import run

CASES = ("1", "10", "100", "100-late", "100-reconnect", "100-slow", "100-stop")
FIELDS = (
    "Readers Expected Received Missing Excluded WarmMissing Duplicate Reordered Cuts MaxMissing MinOnTime "
    "RTCP FirstUs IDRUs WaitExpected WaitMissing IDRExpected IDRReceived IDRMissing "
    "OverFrame Bytes AfterEnd"
).split()


def save(path, data):
    path.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_delivery(result, n, mode, *, hakudo=True):
    affected = n // 20 if mode in ("slow", "stop") else int(mode in ("late", "reconnect"))
    groups = {}
    for name, readers in (("Regular", n - affected), ("Affected", affected)):
        group = result[name]
        if group["Readers"] != readers:
            raise ValueError(f"{mode}: wrong number of {name} viewers")
        if readers == 0:
            continue
        report.validate(result | {"mode": mode}, group | group["Delay"] | {"group": name})
        groups[name] = {k: group[k] for k in FIELDS}
        if hakudo and group["WarmMissing"]:
            raise ValueError(f"missing warmup packets in {name}")
        if name == "Regular":
            if group["Missing"] or group["Cuts"]:
                raise ValueError(f"{mode}: loss or disconnect in the regular group")
        elif mode in ("late", "reconnect"):
            if group["Missing"] != group["WaitMissing"] or group["IDRMissing"] or group["Cuts"]:
                raise ValueError(f"{mode}: lost packets outside the IDR wait")
            if not 0 < group["FirstUs"] <= group["IDRUs"] or group["WaitExpected"] == 0:
                raise ValueError(f"{mode}: failed to observe the first RTP and complete IDR")
            if hakudo and group["WaitExpected"] != group["WaitMissing"]:
                raise ValueError(f"{mode}: sent an incomplete GOP")
    return groups


def viewer_reasons(path, n, mode, packets, groups):
    roles = json.loads((path / "sessions.json").read_text())
    expected = Counter(range(n))
    if mode == "reconnect":
        expected[0] += 1
    if Counter(s["Reader"] for s in roles) != expected:
        raise ValueError("unexpected viewer connection history")
    closed = entries(path, "closed")
    ends = {int(item["port"]): item for item in closed if item["state"] == "Stage.Playing"}
    if len(ends) != len(roles) or len(closed) != len(roles) + 1:
        raise ValueError("ambiguous mapping from TCP port to viewer")
    if set(ends) != {s["LocalPort"] for s in roles}:
        raise ValueError("viewer ports differ from the connection log")
    publishers = [row for row in closed if row["state"] == "Stage.Recording"]
    if len(publishers) != 1 or publishers[0]["reason"] != "eof" or publishers[0]["status"] != "200":
        raise ValueError("unexpected publisher disconnect")
    source = entries(path, "source_end")
    if len(source) != 1 or int(source[0]["rtp"]) != packets or int(source[0]["frames"]) != fixture.FRAMES:
        raise ValueError("wrong publication length")
    if source[0]["gen"] != publishers[0]["token"] or int(source[0]["idr"]) != fixture.FRAMES // fixture.GOP:
        raise ValueError("wrong publication generation or number of IDRs")
    if any(int(source[0][name]) for name in ("missing", "duplicate", "late", "damaged", "incomplete")):
        raise ValueError("source integrity failure")
    affected = groups.get("Affected", {}).get("Readers", 0)
    reasons = {name: Counter() for name in groups}
    reports = Counter()
    for conn in roles:
        special = conn["Reader"] < affected
        name = "Affected" if special else "Regular"
        if conn["Group"] != name or conn["Role"] != (mode if special else "normal"):
            raise ValueError(f"wrong viewer group: {conn}")
        row = ends.pop(conn["LocalPort"])
        if row["gen"] != source[0]["gen"] or row["status"] != "200":
            raise ValueError(f"session mismatch: {row}")
        reason = row["reason"]
        reasons[name][reason] += 1
        reports[name] += int(row["rtcp_out"])
        if special and mode in ("slow", "stop"):
            if reason not in ("queue_timeout", "queue_bytes", "queue_packets"):
                raise ValueError(f"{mode} did not reach a queue limit: {row}")
        elif (
            reason not in ("eof", "source_end")
            or int(row["pending"])
            or (not special and int(row["rtp"]) != packets)
        ):
            raise ValueError(f"unexpected disconnect: {row}")
    if any(reports[name] != group["RTCP"] for name, group in groups.items()):
        raise ValueError("RTCP counts differ between relay and receiver")
    return reasons


def capture(out, binary, mtx=None):
    path = out / ("mediamtx-capture" if mtx else "hakudo-capture")
    path.mkdir()
    for name in ("input.rtp", "input.sdp"):
        shutil.copyfile(out / name, path / name)
    server = run.server(mtx, path, 64, 10, 2) if mtx else relay(binary, path)
    with server as (endpoint, _):
        address = endpoint if mtx else f"127.0.0.1:{endpoint}"
        subprocess.run(
            [out / "load", "-addr", address, "-mode", "paced-capture"],
            cwd=path,
            check=True,
            timeout=12,
            env={"GOMAXPROCS": "14"},
        )
        if not mtx:
            wait_for(path, "idle")
    src = fixture.first_gop(path / "input.rtp")
    dst = fixture.first_gop(path / "output.rtp")
    if not mtx and len(src) != len(dst):
        raise ValueError("missing startup packet")
    return fixture.check(path) | {"input_packets": len(src), "output_packets": len(dst)}


def trial(out, case, binary, packets, mtx=None):
    n, mode = run.CASES[case][:2]
    path = out / (("mediamtx-" if mtx else "hakudo-") + case)
    path.mkdir()
    server = run.server(mtx, path, 64, 10, 2) if mtx else relay(binary, path)
    with server as (endpoint, proc):
        address, pid = (endpoint, proc) if mtx else (f"127.0.0.1:{endpoint}", proc.pid)
        before = macos.process(pid)[2]
        cmd = [
            out / "load",
            "-addr",
            address,
            "-mode",
            mode,
            "-n",
            str(n),
            "-sessions",
            path / "sessions.json",
        ]
        child = subprocess.Popen(cmd, cwd=out, stdout=subprocess.PIPE, env={"GOMAXPROCS": "14"})
        try:
            data = run.watch(child, pid, path)
        finally:
            run.terminate(child)
        save(path / "result.json", data)
        if not mtx:
            wait_for(path, "idle")
            after = macos.process(pid)[2]
            if after != before:
                raise ValueError(f"FD count failed to recover in {path}")
    groups = check_delivery(data, n, mode, hakudo=not mtx)
    if mtx:
        log = (path / "server.log").read_text()
        if "remuxing them into smaller ones" in log or " ERR " in log:
            raise ValueError(f"unexpected MediaMTX error in {path}")
    else:
        reasons = viewer_reasons(path, n, mode, packets, groups)
        for name, counts in reasons.items():
            groups[name]["ServerClose"] = counts
        final = entries(path, "stopped")[0]
        if int(final["refused"]) or int(final["peak"]) > 64 << 20 or int(final["peak_stream"]) > 32 << 20:
            raise ValueError(f"unexpected limits: {final}")
        groups["Server"] = {
            "fd_before": before,
            "fd_peak_sampled": data["fds"],
            "fd_after": after,
            "peak_budget_bytes": int(final["peak"]),
            "peak_stream_bytes": int(final["peak_stream"]),
            "active_after": int(final["active"]),
            "refs_after": int(final["refs"]),
            "queued_after": int(final["queued"]),
            "log_drops": int(final["log_drops"]),
        }
    print(f"{path.name} OK", flush=True)
    return groups


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--binary", type=Path, default=BINARY)
    parser.add_argument(
        "--mediamtx", type=Path, help="also test paced decoding, late joins, and reconnects with MediaMTX"
    )
    parser.add_argument("--cases", choices=CASES, nargs="+", default=CASES)
    args = parser.parse_args()
    if len(args.cases) != len(set(args.cases)):
        parser.error("duplicate case name")
    limit = resource.getrlimit(resource.RLIMIT_NOFILE)[0]
    if limit != resource.RLIM_INFINITY and limit < max(run.CASES[key][0] for key in args.cases) + 64:
        parser.error("too few file descriptors")
    out = args.output.resolve()
    out.mkdir(parents=True)
    baseline = json.loads((ROOT / "docs/benchmarks/phase-2.json").read_text())
    info = fixture.generate(out)
    if info["normalized_sha256"] != baseline["input"]["normalized_sha256"]:
        raise ValueError("input differs from Phase 2")
    run.build_go(run.HERE, out / "load")
    result = {
        "start": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "fd_limit": limit,
        "host": platform.platform(),
        "cores": os.cpu_count(),
        "go": run.version("go", "version"),
        "ffmpeg": run.version("ffmpeg", "-version"),
        "ffplay": run.version("ffplay", "-version"),
        "blood": run.version("blood", "--version"),
        "python": platform.python_version(),
        "binary_sha256": sha(args.binary),
        "loader_sha256": sha(out / "load"),
        "input_sha256": info["normalized_sha256"],
        "capture": capture(out, args.binary),
        "cases": {},
    }
    if args.mediamtx:
        mtx = args.mediamtx.resolve()
        if sha(mtx) != baseline["binary_sha256"]:
            raise ValueError("expected the Phase 2 MediaMTX binary")
        result["mediamtx"] = run.version(mtx, "--version")
        result["mediamtx_sha256"] = sha(mtx)
        result["mediamtx_capture"] = capture(out, args.binary, mtx)
        if result["mediamtx_capture"]["showinfo_sha256"] != result["capture"]["showinfo_sha256"]:
            raise ValueError("decoder reference mismatch")
    for case in args.cases:
        result["cases"][case] = trial(out, case, args.binary, info["rtp_packets"])
        if args.mediamtx and case in ("100-late", "100-reconnect"):
            result["cases"]["mediamtx-" + case] = trial(out, case, args.binary, info["rtp_packets"], mtx)
        save(out / "summary.json", result)


if __name__ == "__main__":
    main()

"""Check Phase 7 delivery and recompute statistics from metadata.json and runs.csv."""

import argparse
import json
import sys
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "experiments/phase2"))
import report

LIMITS = {"max": 1100, "stream_limit": 32 << 20, "process_limit": 128 << 20}
VIEWERS = 1000


def order(rounds, cases=(1, 100)):
    if rounds not in (1, 5):
        raise ValueError("expected one rehearsal or five paired rounds")
    for rep in range(1, rounds + 1):
        for case in (cases if rep % 2 else reversed(cases)):
            yield rep, case


def check_input(info):
    ref = json.loads((ROOT / "docs/benchmarks/phase-2.json").read_text())["input"]
    keys = ("normalized_sha256", "frames", "fps", "gop", "rtp_packets", "rtp_bytes")
    if any(info[k] != ref[k] for k in keys):
        raise ValueError("different Phase 2 input")


def verdict(row, limits=LIMITS):
    if row["mode"] != "complete":
        return f"recorded failure ({row['mode']})"
    paths = row["paths"]
    if (
        (row["InputPackets"], row["InputBytes"]) != (4528, 5091333)
        or row["Received"] != VIEWERS * row["InputPackets"]
        or row["Bytes"] != VIEWERS * row["InputBytes"]
        or not 999 * row["Bytes"] <= row["BeforeDrainBytes"] * 1000 <= 1000 * row["Bytes"]
        or not 13 * row["AfterEnd"] <= row["Bytes"] - row["BeforeDrainBytes"] <= 1200 * row["AfterEnd"]
        or row["OverFrame"] > row["Received"]
        or row["sources"] != paths
        or row["viewers"] != VIEWERS
        or row["fd_after"] != row["fd_before"]
        or row["fds"] != row["fd_before"] + paths + VIEWERS
        or not 0 < row["peak_stream"] <= limits["stream_limit"]
        or not row["peak_stream"] <= row["peak_reserved"] <= limits["process_limit"]
    ):
        return "delivery or accounting"
    if (
        abs(row["sample_ms"] - 20000) > 100
        or abs(row["sample_ms"] - row["ElapsedMs"]) > 50
        or row["counts"] < 150
        or not 0 < row["rss"] <= row["peak"]
        or not 0 < row["P99us"] <= row["WorstPathP99us"] <= row["MaxUs"]
        or (paths == 1 and row["P99us"] != row["WorstPathP99us"])
        or row["cpu"] <= 0
        or row["SendLagMaxUs"] >= 1e6 / 30
        or row["host_pct"] >= 80
        or not 0 < row["max_gap_ms"] <= 250
        or not 0 < row["load_cpu"] < 1400
    ):
        return "invalid measurement"
    return "ok"


def summarize(directory, *, transports=(), limits=LIMITS):
    meta = json.loads((directory / "metadata.json").read_text())
    check_input(meta["input"])
    if meta["limits"] != limits or meta["viewers"] != VIEWERS:
        raise ValueError("different workload")
    groups = {case: [] for case in transports or (1, 100)}
    rows = report.read_rows(directory / "runs.csv")
    for pair, row in zip(order(meta["rounds"], groups), rows, strict=True):
        case = row.get("case") if transports else row["paths"]
        if pair != (row["rep"], case) or (transports and row["paths"] != 1):
            raise ValueError("out-of-order trial")
        status = verdict(row, limits)
        if status == "ok":
            groups[case].append(row)
        else:
            print(f"round {pair[0]}, {case}: {status}")
    for case, group in groups.items():
        label = case if transports else f"{case} x {VIEWERS // case}"
        print(f"{label}: {len(group)}/{meta['rounds']} valid")
        if len(group) != meta["rounds"]:
            continue
        for key, unit, scale in (
            ("cpu", "%", 1),
            ("peak", "MiB", 2**20),
            ("P99us", "ms", 1000),
            ("WorstPathP99us", "ms", 1000),
        ):
            values = [row[key] / scale for row in group]
            print(f"  {key} {median(values):.3f} [{min(values):.3f}, {max(values):.3f}] {unit}")
    if any(len(group) != meta["rounds"] for group in groups.values()):
        raise ValueError("incomplete comparison")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    summarize(parser.parse_args().directory)

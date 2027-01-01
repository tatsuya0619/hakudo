"""Recompute delivery checks, arrival times, and resource use for each pacing pattern."""

import argparse
import json
from collections import defaultdict
from pathlib import Path
from statistics import median_low

from cases import ROUNDS, Case, report
from pacing import DIRECT, PATTERNS, SIZES, check_reference, main_reference, order
from results import assess, delivered, describe, per_viewer, quality, validate, values

QUANTITIES = (
    "SendLag",
    "Write",
    "Span",
    "SpanError",
    "Gap",
    "GapError",
    "Packet",
    "First",
    "Complete",
    "FromLast",
    "ArrivalSpan",
)


def check_meta(meta, ref):
    if (
        meta["pilot"]
        or meta.get("suite", "main") not in SIZES
        or meta["rounds"] != ROUNDS
        or meta["patterns"] != {k: list(v) for k, v in PATTERNS.items()}
    ):
        raise ValueError("incomplete or different schedule")
    check_reference(meta, ref)
    return meta.get("suite", "main")


def adjacent_packets(path):
    """Yield RTP indices in validated input, skipping warm-up and the first packet of each frame."""
    frame = index = 0
    first = True
    with path.open("rb") as stream:
        while header := stream.read(4):
            packet = stream.read(int.from_bytes(header[2:], "big"))
            if frame >= 120 and not first:
                yield index
            first = bool(packet[1] & 128)
            frame += first
            index += 1


def direct_gaps(trace, adjacent):
    """Measure gaps between adjacent RTP reads within each frame for the single direct viewer."""
    arrived = trace["first"]
    if arrived != trace["last"]:
        raise ValueError("expected one direct receiver")
    gaps = sorted(arrived[i] - arrived[i - 1] for i in adjacent if arrived[i] and arrived[i - 1])
    if not gaps or gaps[0] < 0:
        raise ValueError("invalid direct arrivals")
    return {"Gaps": len(gaps)} | {
        "ReceivedGap" + key: gaps[(len(gaps) * p - 1) // 100] / 1000
        for key, p in zip(report.QUANTILES, (50, 95, 99, 100), strict=True)
    }


def write_lags(trace, label):
    writes = trace["writes"]
    span = PATTERNS[label][1] * 1_000_000
    start = trace["deadline"] - 24_000_000_000
    heads, tails = [], []
    pos = 0
    for i in range(720):
        target = start + i * 1_000_000_000 // 30
        if pos == len(writes):
            raise ValueError("missing writes")
        first = writes[pos]
        while pos < len(writes) and writes[pos]["Target"] <= target + span:
            pos += 1
        last = writes[pos - 1]
        if first["Target"] != target or last["Target"] != target + span:
            raise ValueError("wrong write schedule")
        if i >= 120:
            heads.append(first["Start"] - first["Target"])
            tails.append(last["Start"] - last["Target"])
    if pos != len(writes):
        raise ValueError("extra writes")
    return {
        "HeadLagP50us": median_low(heads) / 1000,
        "TailLagP50us": median_low(tails) / 1000,
        "LastLagUs": tails[-1] / 1000,
    }


def export(source, dest):
    from measure import sha
    from pacing import sources

    meta = json.loads((source / "metadata.json").read_text())
    ref = main_reference(source)
    suite = check_meta(meta, ref)
    if ref != main_reference(dest):
        raise ValueError("different main measurement in export directory")
    if meta["source_sha256"] != sources() or meta["loader_sha256"] != sha(source / "load"):
        raise ValueError("measurement source or loader changed")
    report.peak_window(source / "input.rtp", meta["input"])
    if meta["sdp_sha256"] != sha(source / "input.sdp"):
        raise ValueError("SDP changed")
    adjacent = list(adjacent_packets(source / "input.rtp"))
    runs, viewers, direct = [], [], []
    for rep, label, case in order(suite=suite):
        path = source / f"{rep:02}-{label}-{case.key}"
        row = json.loads((path / "result.json").read_text())
        ident = {"rep": rep, "mode": label, "case": case.key}
        if any(row.pop(k) != v for k, v in ident.items()):
            raise ValueError(f"unexpected trial in {path}")
        group = row.pop("Regular")
        delay = group.pop("Delay")
        trace = json.loads((path / "trace.json").read_bytes())
        row.update(write_lags(trace, label))
        if case == DIRECT:
            group.update(direct_gaps(trace, adjacent))
        side = direct if case == DIRECT else viewers
        side.append(ident | {"group": "Regular"} | group | delay)
        for name in QUANTITIES:
            row.update({name + q: v for q, v in row.pop(name).items()})
        runs.append(
            ident | {"queue": 0 if case == DIRECT else case.queue, "server_procs": case.parallelism} | row
        )
    dest.mkdir(parents=True)
    (dest / "metadata.json").write_bytes((source / "metadata.json").read_bytes())
    for name, rows in (("runs", runs), ("viewers", viewers), ("direct", direct)):
        report.save_csv(dest / (name + ".csv"), rows)


def check_trial(label, case, row, group):
    pattern, span_ms = PATTERNS[label]
    if row["Writes"] != {"frame": 600, "even": 4528, "tail": 1200}[pattern]:
        raise ValueError("wrong number of writes")
    if case != DIRECT:
        validate(case, row, {"Regular": group})
    else:
        if (row["InputPackets"], row["InputBytes"], group["Readers"]) != (4528, 5091333, 1):
            raise ValueError("wrong direct input")
        if (
            abs(row["sample_ms"] - 20000) > 100
            or abs(row["sample_ms"] - row["ElapsedMs"]) > 50
            or row["counts"] < 150
        ):
            raise ValueError("invalid direct sampling")
        if any(row[k] for k in ("peak", "rss", "cpu", "queue", "server_procs")):
            raise ValueError("unexpected direct server")
        report.validate(row, group)
        gaps = [group["ReceivedGap" + q] for q in report.QUANTILES]
        if gaps != sorted(gaps) or not 3928 - 2 * group["Missing"] <= group["Gaps"] <= 3928:
            raise ValueError("invalid direct inter-packet gaps")
    if max(row[k] for k in ("HeadLagP50us", "TailLagP50us", "LastLagUs")) > row["SendLagMaxUs"]:
        raise ValueError("invalid write lag")
    for name in QUANTITIES:
        values = [row[name + q] for q in report.QUANTILES]
        if values != sorted(values):
            raise ValueError(f"invalid distribution: {name}")
    if row["SpanErrorMaxUs"] < abs(row["SpanMaxUs"] - span_ms * 1000) - 1e-6:
        raise ValueError("inconsistent span")
    if pattern == "frame" and (row["SpanMaxUs"] or row["Early"]):
        raise ValueError("RTP split across writes")
    late = group["Bytes"] - group["BeforeResumeBytes"] - group["LastFourBytes"]
    if not late <= row["AfterDeadlineBytes"] <= group["Bytes"]:
        raise ValueError("wrong fixed deadline bytes")
    count = row["CompleteFrames"]
    incomplete = 600 * case.n - count
    if not 0 <= incomplete <= group["Missing"] <= 19 * incomplete:
        raise ValueError("wrong incomplete frame count")
    if max(row["OverPeriod"], row["Early"]) > count or (case.server == "cut" and row["Early"]):
        raise ValueError("impossible frame counts")
    if not incomplete and not row["OverPeriod"] <= group["OverFrame"] <= 19 * row["OverPeriod"]:
        raise ValueError("inconsistent delayed packets and frames")
    if (row["OverPeriod"] * 100 > count) != (row["CompleteP99us"] * 30 > 1e6):
        raise ValueError("inconsistent completion p99")
    for q in report.QUANTILES:
        if (
            row["Packet" + q] > group[q]
            or max(row[name + q] for name in ("First", "FromLast", "ArrivalSpan")) > row["Complete" + q]
        ):
            raise ValueError("inconsistent delay origins")
        if pattern == "frame" and (
            row["Packet" + q] != group[q] or row["Complete" + q] != row["FromLast" + q]
        ):
            raise ValueError("different latencies for a single write")


def read(dest):
    meta = json.loads((dest / "metadata.json").read_text())
    suite = check_meta(meta, main_reference(dest))
    groups = {}
    for file in ("viewers.csv", "direct.csv"):
        for g in report.read_rows(dest / file):
            key = g["rep"], g["mode"], g["case"]
            if (
                key in groups
                or (file == "direct.csv") != (g["case"] == DIRECT.key)
                or g["group"] != "Regular"
            ):
                raise ValueError("duplicate or misplaced receiver group")
            groups[key] = g
    runs = {label: defaultdict(list) for label in PATTERNS}
    for (rep, label, case), row in zip(order(suite=suite), report.read_rows(dest / "runs.csv"), strict=True):
        key = rep, label, case.key
        if key != (row["rep"], row["mode"], row["case"]) or key not in groups:
            raise ValueError("trial missing or out of order")
        group = groups.pop(key)
        check_trial(label, case, row, group)
        runs[label][case].append(row | {"Regular": group})
    if groups:
        raise ValueError("extra viewer groups")
    return ("Hakudo" if "hakudo" in meta["binary_sha256"] else "myaku"), runs


def timed(row):
    # split writes packets back to back. The recorded gaps reflect the time spent writing.
    if not quality(row):
        return False
    if row["mode"] == "split":
        return True
    return (
        row["SpanErrorP50us"] <= 250
        and row["SpanErrorP95us"] <= 500
        and row["GapErrorP95us"] <= 250
        and row["SpanErrorP99us"] <= 2000
        and row["GapErrorP99us"] <= 1000
    )


def within_window(row):
    group = row["Regular"]
    return (group["Bytes"] - row["AfterDeadlineBytes"]) * 1000 >= row["InputBytes"] * group["Readers"] * 999


def check_reason(row, case):
    if not timed(row):
        return "timing"
    g = row["Regular"]
    if g["WarmMissing"] != (case.n if case.parallelism else 0):
        return "warm-up"
    if case == DIRECT:
        if any(g[k] for k in ("Missing", "Cuts", "Duplicate", "Reordered")):
            return "packet delivery on the direct connection"
    elif not delivered(row):
        return "delivery"
    if not within_window(row):
        return "bytes received by the scheduled end"
    return None


def verdict(runs, ref):
    """Apply the existing targets only to the 1-viewer and 1,000-viewer runs with matching pacing."""
    comparison = {k: runs[k] for k in (Case(s, n) for s in ("cut", ref) for n in (1, 1000))}
    issues = {check_reason(row, case) for case, rows in comparison.items() for row in rows}
    if any(not r["Regular"]["P99us"] for rows in comparison.values() for r in rows):
        return "Delivery criteria unmet", None
    if per_viewer(comparison, ref) <= 0:
        return "Inconclusive due to nonpositive reference RSS growth", None
    result = assess(comparison, "cut", ref)
    if issues & {"timing", "warm-up"}:
        return "Inconclusive due to timing or warm-up", result
    if issues - {None}:
        return "Delivery criteria unmet", result
    if result["target"] and result["all_four"]:
        return "Both goals met", result
    if max(result["ratios"].values()) < 1 and not result["all_four"]:
        goal = "Numerical target met" if result["target"] else "Numerical target missed"
        return f"{goal}. The stretch goal is inconclusive because the ranges overlap.", result
    if result["target"]:
        return "Numerical target only", result
    if result["all_four"]:
        return "Stretch goal only", result
    return "Neither goal met", result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--export", type=Path)
    args = parser.parse_args()
    if args.export:
        export(args.export, args.directory)
    _, data = read(args.directory)
    for label, runs in data.items():
        for case, rows in runs.items():
            for row in rows:
                reason = check_reason(row, case)
                if reason:
                    print("check", label, case.key, row["rep"], reason)
        if Case("cut", 500) in runs:
            print(label, "supplementary 500-viewer test")
            for case, rows in runs.items():
                if case == DIRECT:
                    continue
                ok = sum(check_reason(row, case) is None for row in rows)
                print(
                    case.key,
                    f"timing, warm-up, and delivery checks passed in {ok}/{len(rows)} runs",
                    "CPU (%)",
                    describe(values(rows, "cpu")),
                    "Peak RSS (MiB)",
                    describe(values(rows, "peak"), 2**20),
                    "RTP p99 (ms)",
                    describe(values(rows, "P99us"), 1000),
                )
            continue
        for ref in ("mtx1", "mtx2"):
            status, result = verdict(runs, ref)
            if result:
                print(label, ref, status, result["ratios"], "paired", result["paired"])
            else:
                print(label, ref, status)


if __name__ == "__main__":
    main()

"""Check delivery and repeat the ADR 0007 comparison using the CSV records for each run."""

import argparse
import json
from collections import defaultdict
from pathlib import Path
from statistics import median

from cases import MODES, ROOT, ROUNDS, SEND_BUFFERS, Case, cases, order, report

META, RUNS, VIEWERS = "metadata.json", "runs.csv", "viewers.csv"


def export(source, dest):
    from measure import sha, sources

    meta = json.loads((source / META).read_text())
    if sources() != meta["source_sha256"] or sha(source / "load") != meta["loader_sha256"]:
        raise ValueError("measurement source or loader changed")
    report.peak_window(source / "input.rtp", meta["input"])
    if sha(source / "input.sdp") != meta["sdp_sha256"]:
        raise ValueError("SDP changed")
    runs, viewers = [], []
    for rep, case in order(meta["suite"], meta["rounds"]):
        path = source / f"{rep:02}-{case.key}"
        row = json.loads((path / "result.json").read_text())
        ident = {"case": case.key, "rep": rep}
        if any(row[k] != v for k, v in ident.items()):
            raise ValueError(f"wrong trial in {path}")
        for name in report.KINDS:
            g = row.pop(name)
            if g["Readers"]:
                delay = g.pop("Delay")
                viewers.append({**ident, "group": name, **g, **delay})
        for k in ("SendLag", "Write"):
            row.update({k + q: value for q, value in row.pop(k).items()})
        runs.append({**ident, "queue": case.queue, "server_procs": case.parallelism, **row})
    dest.mkdir(parents=True)
    (dest / META).write_bytes((source / META).read_bytes())
    report.save_csv(dest / RUNS, runs)
    report.save_csv(dest / VIEWERS, viewers)


def validate(case, row, groups):
    if (row["queue"], row["server_procs"]) != (case.queue, case.parallelism):
        raise ValueError("unexpected server settings")
    if (row["InputPackets"], row["InputBytes"]) != (4528, 5091333):
        raise ValueError("unexpected input")
    if (
        abs(row["sample_ms"] - 20000) > 100
        or abs(row["sample_ms"] - row["ElapsedMs"]) > 50
        or row["counts"] < 150
        or not 0 < row["rss"] <= row["peak"]
        or not row["cpu"]
    ):
        raise ValueError("invalid sampling window or counters")
    sizes = {"Regular": case.n - case.affected}
    if case.affected:
        sizes["Affected"] = case.affected
    if {k: g["Readers"] for k, g in groups.items()} != sizes:
        raise ValueError("unexpected viewer group")
    for name, g in groups.items():
        report.validate(row | {"mode": case.mode}, g)
        if not 0 < g["RcvbufMin"] <= g["RcvbufMax"]:
            raise ValueError("missing receive buffer")
        impaired = name == "Affected" and case.mode in MODES
        if impaired != (0 < g["PauseMin"] <= g["PauseMax"]):
            raise ValueError("wrong impairment group")
        if g["Cuts"] > sizes[name] or g["Timeouts"] + g["OtherFailures"] > sizes[name]:
            raise ValueError("too many failures")
        if not case.resync and (g["SkippedFrames"] or g["Resumes"]):
            raise ValueError("unexpected resync")
        if g["Resumes"] > g["SkippedFrames"] or (not case.parallelism and g["ReportedDrops"]):
            raise ValueError("inconsistent drops")


def validate_meta(meta):
    suite = meta["suite"]
    ref = json.loads((ROOT / "docs/benchmarks/phase-2.json").read_text())
    if meta["input"]["normalized_sha256"] != ref["input"]["normalized_sha256"]:
        raise ValueError("wrong reference stream")
    if suite != "tuning" and meta["binary_sha256"]["mediamtx"] != ref["binary_sha256"]:
        raise ValueError("wrong reference server")
    if meta["rounds"] != (1 if suite == "smoke" else ROUNDS):
        raise ValueError("unexpected repetitions")
    if suite != "tuning" and meta["flags"] != {case.key: case.flags for case in cases(suite)}:
        raise ValueError("unexpected flags")
    return suite


def read(dest):
    meta = json.loads((dest / META).read_text())
    suite = validate_meta(meta)
    groups = defaultdict(dict)
    for g in report.read_rows(dest / VIEWERS):
        key = g["rep"], g["case"]
        if g["group"] in groups[key]:
            raise ValueError("duplicate group")
        groups[key][g["group"]] = g
    runs = defaultdict(list)
    for (rep, case), row in zip(order(suite, meta["rounds"]), report.read_rows(dest / RUNS), strict=True):
        if (row["case"], row["rep"]) != (case.key, rep):
            raise ValueError("incomplete or out-of-order trials")
        trial = groups.pop((rep, case.key), {})
        validate(case, row, trial)
        runs[case].append(row | trial)
    if groups:
        raise ValueError("unexpected viewer rows")
    return runs


def delivered(r):
    g = r["Regular"]
    return (
        not any(
            g[k]
            for k in (
                "Missing",
                "Cuts",
                "Duplicate",
                "Reordered",
                "Timeouts",
                "OtherFailures",
                "ShortSends",
                "ReportedDrops",
                "SkippedFrames",
            )
        )
        and 1000 * (g["BeforeResumeBytes"] + g["LastFourBytes"]) >= 999 * r["InputBytes"] * g["Readers"]
    )


def rejoined(r, *, wait_for_idr):
    g = r["Affected"]
    return (
        delivered(r)
        and quality(r)
        and g["Excluded"] > 0
        and g["IDRExpected"] > 0
        and g["WaitExpected"] > 0
        and 0 < g["FirstUs"] <= g["IDRUs"]
        and g["Missing"] == g["WaitMissing"]
        and (not wait_for_idr or g["WaitMissing"] == g["WaitExpected"])
        and not any(
            g[key]
            for key in ("IDRMissing", "Cuts", "Timeouts", "OtherFailures", "ReportedDrops", "SkippedFrames")
        )
    )


def quality(r):
    return (
        r["SendLagMaxUs"] < 1e6 / 30
        and r["host_pct"] < 80
        and r["max_gap_ms"] <= 250
        and r["load_cpu"] < 1400
    )


def received(rows):
    return sum(r["Affected"]["Received"] for r in rows) / sum(r["Affected"]["Expected"] for r in rows)


def cuts(rows):
    return sum(r["Affected"]["Cuts"] for r in rows)


def values(rows, key):
    return [r["Regular"][key] if key in r["Regular"] else r[key] for r in rows]


def describe(xs, divisor=1):
    return f"{median(xs) / divisor:.3f} [{min(xs) / divisor:.3f}, {max(xs) / divisor:.3f}]"


def summarize(runs):
    for case, rows in runs.items():
        ok = sum(delivered(r) and quality(r) for r in rows)
        parts = [case.key, f"regular {ok}/{len(rows)}"]
        for key, divisor in (("cpu", 1), ("peak", 2**20), ("rss", 2**20), ("P99us", 1)):
            parts.append(f"{key} {describe(values(rows, key), divisor)}")
        if case.affected:
            parts += [f"received {received(rows):.3%}", f"cuts {cuts(rows)}"]
        print("  ".join(parts))


def differences(runs, engine):
    high = values(runs[Case(engine, 1000)], "rss")
    low = values(runs[Case(engine, 1)], "rss")
    return [a - b for a, b in zip(high, low, strict=True)]


def per_viewer(runs, engine):
    large = median(values(runs[Case(engine, 1000)], "rss"))
    small = median(values(runs[Case(engine, 1)], "rss"))
    return (large - small) / 999


def assess(runs, engine, reference):
    ours, theirs = runs[Case(engine, 1000)], runs[Case(reference, 1000)]
    delta = per_viewer(runs, reference)
    if delta <= 0:
        raise ValueError("cannot evaluate non-positive reference RSS growth")
    metrics = ("peak", "cpu", "P99us")
    ratios = {k: median(values(ours, k)) / median(values(theirs, k)) for k in metrics}
    ratios["increment"] = per_viewer(runs, engine) / delta
    deltas = differences(runs, engine), differences(runs, reference)
    wins = sum(a["peak"] < b["peak"] and da < db for a, b, da, db in zip(ours, theirs, *deltas, strict=True))
    delivery = all(
        delivered(r) and quality(r)
        for c, rows in runs.items()
        if c.mode == "normal" and c.server in (engine, reference)
        for r in rows
    )
    target = (
        delivery
        and ratios["peak"] <= 0.8
        and ratios["increment"] <= 0.8
        and wins * 5 >= 4 * len(ours)
        and ratios["cpu"] <= 1.1
        and ratios["P99us"] <= 1.1
    )
    clear = all(max(values(ours, k)) < min(values(theirs, k)) for k in metrics) and max(deltas[0]) < min(
        deltas[1]
    )
    return {
        "delivery": delivery,
        "ratios": ratios,
        "paired": wins,
        "target": target,
        "all_four": delivery and clear and max(ratios.values()) < 1,
    }


def mixed(ours, theirs):
    expected = sum(r["Affected"]["Expected"] for r in ours)
    if not expected or len(ours) != len(theirs) or expected != sum(r["Affected"]["Expected"] for r in theirs):
        raise ValueError("unequal mixed trials")
    ratios = {k: median(values(ours, k)) / median(values(theirs, k)) for k in ("peak", "cpu", "P99us")}
    delivery = all(delivered(r) and quality(r) for r in ours + theirs)
    extra = sum(
        a["Affected"]["Received"] - b["Affected"]["Received"] for a, b in zip(ours, theirs, strict=True)
    )
    cut_delta = cuts(ours) - cuts(theirs)
    passed = delivery and max(ratios.values()) <= 1.1 and 100 * extra >= -expected and cut_delta <= 0
    return {
        "delivery": delivery,
        "ratios": ratios,
        "points": 100 * extra / expected,
        "extra_cuts": cut_delta,
        "passed": passed,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--export", type=Path, help="create CSV files from the raw run directories")
    args = parser.parse_args()
    if args.export:
        export(args.export, args.directory)
    runs = read(args.directory)
    summarize(runs)
    for case, rows in runs.items():
        if case.mode == "reconnect":
            ok = sum(rejoined(r, wait_for_idr=not case.parallelism) for r in rows)
            print(case.key, f"rejoined {ok}/{len(rows)}")
    for engine in ("cut", "resume", *SEND_BUFFERS):
        if Case(engine, 1000, "slow") not in runs:
            continue
        for reference in ("mtx1", "mtx2"):
            if Case(engine, 1000) in runs:
                print(engine, reference, "normal", assess(runs, engine, reference))
            for mode in MODES:
                ours = runs[Case(engine, 1000, mode)]
                theirs = runs[Case(reference, 1000, mode)]
                print(engine, reference, mode, mixed(ours, theirs))


if __name__ == "__main__":
    main()

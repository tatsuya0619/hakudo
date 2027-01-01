"""Recheck the ADR 0008 criteria using saved summaries alone."""

import argparse
import csv
import hashlib
import json
from collections import defaultdict
from pathlib import Path

SECOND = 1_000_000_000
PERIOD = SECOND // 30
MODES = ("steady", "churn", "slow", "stop")
HERE = Path(__file__).resolve().parents[2] / "docs/benchmarks"


def read(directory):
    result = json.loads((directory / "results.json").read_text())
    tables = {}
    for name in ("windows", "rejoins", "pictures"):
        path = directory / f"{name}.csv"
        if hashlib.sha256(path.read_bytes()).hexdigest() != result["csv_sha256"][name]:
            raise ValueError(f"changed CSV: {name}")
        tables[name] = defaultdict(list)
        with path.open(newline="") as f:
            for row in csv.DictReader(f):
                mode = row.pop("mode")
                if mode not in result["trials"]:
                    raise ValueError(f"unexpected scenario: {mode}")
                tables[name][mode].append({k: v if k == "sha256" else json.loads(v) for k, v in row.items()})
    return result, tables


def packets(counts, seconds):
    loops, tail = divmod(seconds, 24)
    return sum(counts) * loops + sum(counts[:tail])


def within_frame(received, late):
    return received > 0 and 0 <= late * 100 <= received


class Verdict:
    def __init__(self):
        self.failed = []
        self.held = []

    def goal(self, ok, message):
        if not ok:
            self.failed.append(message)

    def quality(self, ok, message):
        if not ok:
            self.held.append(message)

    def state(self):
        if self.held:
            return "inconclusive"
        if self.failed:
            return "fail"
        return "pass"


def check_windows(v, rows, trial, expected, counts, regular):
    intervals = [(r["start_s"], r["end_s"]) for r in rows]
    v.quality(intervals == expected, "unexpected measurement windows")
    timing = trial["sampling_ns"]
    v.quality(abs(timing - trial["seconds"] * SECOND) <= 100_000_000, "duration differs from plan")
    v.quality(abs(timing - trial["send_ns"]) <= 50_000_000, "send and measurement durations differ")
    v.quality(
        0 <= trial["start_sample_ns"] <= 50_000_000 and trial["missing_load_samples"] == 0,
        "missing or late samples",
    )
    for w in rows:
        start, end = w["start_s"], w["end_s"]
        label = f"{start}–{end} s"
        sent = packets(counts, end) - packets(counts, start)
        v.quality(w["input"] == sent, f"{label} input packet count")
        v.goal(
            w["received"] == sent * regular and not (w["duplicate"] or w["reordered"]),
            f"{label} delivery to normal viewers",
        )
        if start < trial["warmup"]:
            continue
        v.quality(w["late_frames"] == 0 and 0 <= w["max_lag_ns"] < PERIOD, f"{label} send lag")
        v.quality(0 <= w["host_pct"] < 80 and 0 <= w["load_pct"] < 1400, f"{label} CPU")
        v.quality(
            w["max_poll_ns"] <= 250_000_000
            and w["samples"] * 4 >= (end - start) * 30
            and abs(w["span_ns"] - (end - start) * SECOND) <= 100_000_000,
            f"{label} sampling interval",
        )
        ok = within_frame(w["received"], w["over_frame"])
        v.quality(
            (ok and 0 <= w["p99_us"] <= 33334) or (not ok and w["p99_us"] >= 33334),
            f"{label} p99 disagrees with the number of packets over the frame deadline",
        )
        v.goal(ok, f"{label} p99 for normal viewers")


def check_group(v, group, n, cuts, label):
    v.goal(group["sessions"] == n, f"{label} connection count")
    v.goal(group["cuts"] == cuts and group["timeouts"] == 0, f"{label} disconnects")
    reasons = group["reasons"]
    v.goal(
        reasons.get("eof", 0) + reasons.get("source_end", 0) == n - cuts
        and sum(reasons.get(k, 0) for k in ("queue_timeout", "queue_packets", "queue_bytes")) == cuts
        and sum(reasons.values()) == n,
        f"{label} disconnect reasons",
    )
    for key in (
        "duplicate",
        "reordered",
        "incomplete",
        "send_mismatch",
        "skipped",
        "pending",
        "rtcp_mismatch",
    ):
        v.goal(group[key] == 0, f"{label} {key}")


def check_joins(v, mode, rows, pictures, meta, rounds, affected):
    churn = mode == "churn"
    expected = list(range(1, rounds + 1))
    v.quality([r["round"] for r in rows] == expected, "reconnect records")
    v.goal(all(p["round"] in expected for p in pictures), "unexpected decoding round")
    for row in rows:
        r = row["round"]
        v.goal(
            row["viewers"] == affected and row["missing"] == 0 and row["required"] > 0,
            f"round {r} delivery after reconnect",
        )
        v.quality(
            row["empty_ticks"] == 0
            and 0 <= row["host_peak_pct"] < 80
            and row["cpu_from_ns"] <= row["first_start_ns"] < row["last_result_ns"] <= row["cpu_until_ns"],
            f"round {r} CPU usage during recovery",
        )
        v.quality(row["delay_min_ns"] >= (0 if churn else 100_000_000), f"round {r} reconnect timing")
        if not churn:
            v.quality(
                row["pause_min_ns"] >= 16 * SECOND
                and 0 <= row["pause_received"] <= row["pause_input"]
                and row["pause_input"] > 0
                and (row["read_bytes"] == 0) == (mode == "stop"),
                f"round {r} read limits",
            )
            v.goal(row["cuts"] == affected, f"round {r} disconnects")
        selected = [p for p in pictures if p["round"] == r]
        ids = (
            [(r - 1) % affected]
            if churn
            else [i for i in range(affected) if (i + 5 * (r - 1)) % affected < 5]
        )
        v.goal(sorted(p["reader"] for p in selected) == ids, f"round {r} viewers selected for decoding")
        for p in selected:
            n = p["decoded_idr"]
            v.goal(
                row["first_idr_min"] <= n <= row["first_idr_max"]
                and n == p["required_idr"]
                and p["sha256"] == meta["idr"].get(str(n % 720))
                and 0 < p["elapsed_ns"] <= 3 * SECOND,
                f"round {r} decoding for viewer {p['reader']}",
            )


def check_release(v, trial, sessions, short):
    ready, idle, stopped = trial["ready"], trial["idle"], trial["stopped"]
    v.quality(
        (ready["max"], ready["stream_limit"], ready["process_limit"]) == (1024, 32 << 20, 64 << 20),
        "default settings",
    )
    for row, count in ((idle, sessions + 2), (stopped, sessions + 4)):
        v.quality(row["log_drops"] == 0, "dropped log entries")
        v.goal(
            row["accepted"] == row["closed"] == count and row["refused"] == 0,
            "connections accepted and closed",
        )
        v.goal(all(row[k] == 0 for k in ("active", "refs", "bodies", "queued")), "unreleased resources")
    v.goal(
        all(ready[k] == idle[k] and stopped[k] == 0 for k in ("bytes", "stream")),
        "release of reserved memory",
    )
    v.goal(
        idle["peak"] <= ready["process_limit"] and idle["peak_stream"] <= ready["stream_limit"],
        "memory budgets",
    )
    rec = trial["recovery"]
    v.quality(
        rec["observed_ns"] >= (2 if short else 60) * SECOND and rec["max_poll_ns"] <= 250_000_000,
        "idle observation window",
    )
    v.goal(
        0 <= rec["restored_ns"] <= 5 * SECOND and not rec["drift"] and rec["initial_fds"] == rec["final_fds"],
        "return to idle",
    )
    fresh = trial["fresh"]
    v.goal(
        rec["old_session_status"] == 454
        and fresh["frames"] == fresh["idr"] == 1
        and fresh["rtp"] == rec["fresh_rtp"] > 0,
        "republishing",
    )


def check_trial(mode, trial, meta, counts, tables):
    v = Verdict()
    short = meta["short"]
    duration = dict(zip(MODES, (68, 20, 30, 30) if short else (7500, 1800, 300, 300), strict=True))[mode]
    warmup = (4 if short else 300) if mode == "steady" else 0
    step = 32 if warmup == 4 else 300
    planned = [(0, warmup)] if warmup else []
    planned.extend((t, min(t + step, duration)) for t in range(warmup, duration, step))
    v.quality(trial["seconds"] == duration and trial["warmup"] == warmup, "run duration")
    for row in (trial["source"], trial["fresh"]):
        v.goal(
            all(row[k] == 0 for k in ("missing", "duplicate", "late", "damaged", "incomplete")),
            "publisher stream integrity",
        )
    source = trial["source"]
    total = packets(counts, duration)
    v.goal(
        source["rtp"] == total and source["frames"] == duration * 30 and source["idr"] == duration // 2,
        "relayed input counts",
    )
    affected = 0 if mode == "steady" else meta["viewers"] // 20
    rounds = duration // (10 if mode == "churn" else 30) if affected else 0
    n = meta["viewers"] - affected
    regular = trial["regular"]
    check_group(v, regular, n, 0, "normal viewer")
    v.goal(
        regular["received"] == total * n and regular["min_reports"] >= duration // 20,
        "RTP and receiver reports for normal viewers",
    )
    check_windows(v, tables["windows"][mode], trial, planned, counts, n)
    if affected:
        cuts = affected * rounds if mode != "churn" else 0
        check_group(v, trial["affected"], affected * (rounds + 1), cuts, "affected viewer")
    else:
        first, last = trial["rss_first"], trial["rss_last"]
        v.quality(
            all(
                r["seconds"] == (32 if short else 900) and r["samples"] * 4 >= 30 * r["seconds"]
                for r in (first, last)
            ),
            "RSS sampling",
        )
        v.goal(last["median"] - first["median"] <= 2 << 20, "RSS growth")
    check_joins(v, mode, tables["rejoins"][mode], tables["pictures"][mode], meta, rounds, affected)
    check_release(v, trial, meta["viewers"] + affected * rounds, short)
    if short:
        v.quality(False, "short run")
    return v


def assess(result, tables):
    meta, trials, counts = result["metadata"], result["trials"], result["rtp_by_second"]
    ref = json.loads((HERE / "phase-2.json").read_text())["input"]
    if (
        meta["input"]["normalized_sha256"] != ref["normalized_sha256"]
        or len(counts) != 24
        or sum(counts) != ref["rtp_packets"]
    ):
        raise ValueError("different Phase 2 fixture")
    if not set(trials) <= set(MODES) or set(meta["modes"]) != set(trials):
        raise ValueError("unexpected trial set")
    if not meta["short"] and meta["viewers"] != 1000:
        raise ValueError("expected 1,000 viewers")
    return {mode: check_trial(mode, trial, meta, counts, tables) for mode, trial in trials.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", nargs="?", type=Path, default=HERE / "phase-5")
    args = parser.parse_args()
    results = assess(*read(args.directory))
    for mode, verdict in results.items():
        print(mode, verdict.state(), *verdict.failed, *verdict.held)
    missing = set(MODES) - results.keys()
    if missing:
        print("not run", *sorted(missing))
    if any(r.failed and not r.held for r in results.values()):
        return 1
    return 2 if missing or any(r.held for r in results.values()) else 0


if __name__ == "__main__":
    raise SystemExit(main())

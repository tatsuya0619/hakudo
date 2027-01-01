"""Cross-check load generator records, server logs, and macOS samples to produce a shareable summary."""

import argparse
import csv
import json
import sys
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict, deque
from itertools import accumulate, pairwise
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "phase3"))
from host import entries, released
from stability import SECOND, STEP, macos, recovery, save, sha

FPS = 30
GOP = 60
HZ = SECOND // STEP


def read(path):
    return json.loads(path.read_text())


def require(ok, what):
    if not ok:
        raise ValueError(what)


def write(path, rows):
    with path.open("w", newline="") as f:
        if rows:
            table = csv.DictWriter(f, fieldnames=rows[0], lineterminator="\n")
            table.writeheader()
            table.writerows(rows)


def ints(row, *omit):
    return {k: int(v) for k, v in row.items() if k != "event" and k not in omit}


def first(prefix, n):
    loops, offset = divmod(n, len(prefix) - 1)
    return loops * prefix[-1] + prefix[offset]


def checked_input(root, meta):
    for name, key in (("input.sdp", "sdp"), ("input.rtp", "rtp"), ("packets.json", "packets")):
        require(sha(root / name) == meta[key + "_sha256"], name)
    _, packets = recovery.stream(root / "input.rtp")
    counts = Counter(n for n, _ in packets)
    sizes = read(root / "packets.json")
    require(sizes == [counts[i] for i in range(720)], "frame sizes")
    return list(accumulate(sizes, initial=0))


def host(a, b):
    def ticks(sample):
        return [sample[key] for key in ("user", "system", "idle", "nice")]

    try:
        return round(macos.busy(ticks(a), ticks(b)), 6)
    except ValueError:
        return -1


def max_gap(samples):
    return max(b["ns"] - a["ns"] for a, b in pairwise(samples))


def resources(samples, start, end):
    rows = samples[start * HZ : end * HZ + 1]
    a, b = rows[0], rows[-1]
    span = b["ns"] - a["ns"]
    require(span > 0, "sample interval")
    rss = [s["rss"] for s in rows[:-1]]
    fds = [s["fds"] for s in rows[:-1]]
    active = [s["active"] for s in rows[:-1]]
    return {
        "samples": len(rss),
        "span_ns": span,
        "max_poll_ns": max_gap(rows),
        "cpu_pct": round(100 * (b["cpu"] - a["cpu"]) / span, 6),
        "load_pct": round(100 * (b["load_cpu"] - a["load_cpu"]) / span, 6),
        "host_pct": host(a, b),
        "rss": int(median(rss)),
        "rss_peak": max(rss),
        "load_peak": max(s["load_rss"] for s in rows),
        "fd_min": min(fds),
        "fd_max": max(fds),
        "active_min": min(active),
        "active_max": max(active),
    }


def windows(data, prefix, samples):
    sent = data["SentNS"]
    begin = data["BeginNS"]
    for w in data["Windows"]:
        i, j = w["From"], w["To"]
        start, end = i // FPS, j // FPS
        require(i == start * FPS and j == end * FPS and i < j, "window boundaries")
        require(w["Packets"] == first(prefix, j) - first(prefix, i), "input packet count")
        lags = [sent[n] - begin - n * SECOND // FPS for n in range(i, j)]
        gaps = [sent[n] - sent[n - 1] for n in range(max(i, 1), j)]
        require(min(gaps) > 0 and w["MaxGapNS"] == max(gaps), "send times")
        require(w["MaxLagNS"] == max(lags), "sender lag")
        require(w["LateWrites"] == sum(n >= SECOND // FPS for n in lags), "late frames")
        yield {
            "mode": data["Mode"],
            "start_s": start,
            "end_s": end,
            "input": w["Packets"],
            "received": w["Received"],
            "duplicate": w["Duplicate"],
            "reordered": w["Reordered"],
            "over_frame": w["OverFrame"],
            "p99_us": w["P99us"],
            "max_delay_ns": w["MaxDelayNS"],
            "max_lag_ns": w["MaxLagNS"],
            "late_frames": w["LateWrites"],
            "max_write_ns": w["MaxWriteNS"],
            "max_gap_ns": w["MaxGapNS"],
            **resources(samples, start, end),
        }


def after_load(samples, data, trial):
    end = data["EndNS"] - data["BeginNS"]
    recovery_samples = samples[trial["seconds"] * HZ :]
    idle = [s for s in recovery_samples if s["ns"] >= trial["idle_start_ns"]]
    fds = trial["initial_fds"]
    require(idle and idle[0]["ns"] == trial["idle_start_ns"], "idle start")

    def ready(s):
        return s["released"] and not s["active"] and s["fds"] == fds

    # FD and log reads are separate. Check stability once both return to baseline.
    restored = next((s["ns"] for s in recovery_samples if s["ns"] >= end and ready(s)), None)
    return {
        "initial_fds": fds,
        "final_fds": trial["final_fds"],
        "restored_ns": restored - end if restored is not None else -1,
        "observed_ns": idle[-1]["ns"] - idle[0]["ns"],
        "max_poll_ns": max_gap(recovery_samples),
        "drift": sum(not ready(s) for s in recovery_samples if restored is not None and s["ns"] > restored),
        "initial_rss": trial["initial_rss"],
        "idle_rss": {
            str(t): next(s["rss"] for s in idle if s["ns"] >= idle[0]["ns"] + t * SECOND)
            for t in (0, 1, 2, 5, 15, 30, 60)
            if t <= trial["idle_seconds"]
        },
        "final_rss": trial["final_rss"],
        **trial["republish"],
    }


def connection_log(path, data, trial):
    released(path)
    rows = entries(path)
    first_idle, last_idle = [i for i, row in enumerate(rows) if row["event"] == "idle"]
    pre = rows[:first_idle]
    post = rows[first_idle + 1 : last_idle]
    source, fresh = [r for r in rows if r["event"] == "source_end"]
    (probe,) = [r for r in pre if r.get("reason") == "teardown"]
    require(int(probe["port"]) == trial["preflight_port"] and probe["rtp"] == "0", "probe")
    (pub,) = [r for r in pre if r.get("state") == "Stage.Recording"]
    require(int(pub["port"]) == data["Publisher"] and pub["reason"] == "eof", "publisher")
    require(source["gen"] == pub["token"] and source["gen"] != fresh["gen"], "source generation")
    (republished,) = [r for r in post if r.get("state") == "Stage.Playing"]
    require(republished["status"] == "454" and republished["rtp"] == fresh["rtp"], "republish")

    # Ports can be reused. Match connections in accept order and look up close events by token.
    by_port = defaultdict(deque)
    closed = {r["token"]: r for r in pre if r["event"] == "closed"}
    for r in pre:
        if r["event"] == "accepted" and r["token"] not in (pub["token"], probe["token"]):
            by_port[int(r["port"])].append(closed[r["token"]])
    for c in sorted(data["Connections"], key=lambda row: row["StartNS"]):
        queue = by_port[c["Port"]]
        require(queue, "unknown viewer port")
        log = queue.popleft()
        require(log["gen"] == pub["token"] and log["state"] == "Stage.Playing", "viewer generation")
        c["log"] = log
    require(not any(by_port.values()), "unmapped connection")
    return {
        "ready": ints(rows[0], "port"),
        "source": ints(source, "gen"),
        "idle": ints(rows[first_idle]),
        "fresh": ints(fresh, "gen"),
        "stopped": ints(rows[-1]),
    }


def group_counts(group):
    unread = [(int(c["log"]["rtp"]) - c["Received"], c["PauseNS"] > 0) for c in group]
    return {
        "sessions": len(group),
        "received": sum(c["Received"] for c in group),
        "duplicate": sum(c["Duplicate"] for c in group),
        "reordered": sum(c["Reordered"] for c in group),
        "cuts": sum(c["Cut"] for c in group),
        "timeouts": sum(c["Timeout"] for c in group),
        "reasons": dict(sorted(Counter(c["log"]["reason"] for c in group).items())),
        "reports": sum(c["Reports"] for c in group),
        "min_reports": min(c["Reports"] for c in group),
        "rtcp_mismatch": sum(int(c["log"]["rtcp_in"]) != c["Reports"] for c in group),
        "send_mismatch": sum(n < 0 or (n > 0 and not paused) for n, paused in unread),
        "unread_on_pause": sum(n for n, paused in unread if paused and n > 0),
        "pending": sum(int(c["log"]["pending"]) for c in group if not c["Cut"]),
        "skipped": sum(int(c["log"]["skipped"]) + int(c["log"]["resumes"]) for c in group),
    }


def cohorts(data, prefix):
    affected, count = data["Affected"], data["Count"]
    mode, sent = data["Mode"], data["SentNS"]
    span = 10 if mode == "churn" else 30
    rounds = data["Seconds"] // span if affected else 0
    groups = [[] for _ in range(rounds + 1)]
    regular = []
    for c in data["Connections"]:
        require(c["StartNS"] <= c["PlayNS"] < c["ClosedNS"], "connection clock")
        require(c["Round"] > 0 or c["PlayNS"] < data["BeginNS"], "late initial viewer")
        if c["Reader"] >= affected:
            require(c["Round"] == 0 and c["EndFrame"] == len(sent), "regular viewer")
            regular.append(c)
            continue
        r = c["Round"]
        start = (bisect_left(sent, c["PlayNS"]) + GOP - 1) // GOP * GOP
        end = len(sent) if r == rounds else (5 + span * r) * FPS
        require(start < end and c["EndFrame"] == end and c["RequiredIDR"] == start, "expected IDR")
        require(c["Expected"] == first(prefix, end) - first(prefix, start), "post-PLAY denominator")
        if c["PauseNS"]:
            paused = first(prefix, bisect_left(sent, c["ResumeNS"])) - first(prefix, end)
            require(paused > 0 and c["PausedExpected"] == paused, "pause denominator")
        groups[r].append(c)
    require(sorted(c["Reader"] for c in regular) == list(range(affected, count)), "regular cohort")
    for group in groups:
        group.sort(key=lambda row: row["Reader"])
        require([c["Reader"] for c in group] == list(range(affected)), "affected cohort")
    return regular, groups


def rejoin(mode, r, previous, current, samples, begin):
    churn = mode == "churn"
    when = (5 + 10 * (r - 1)) if churn else (21 + 30 * (r - 1))
    delays = [
        c["StartNS"] - (begin + when * SECOND if churn else max(p["ResumeNS"], p["ClosedNS"]))
        for p, c in zip(previous, current, strict=True)
    ]
    pauses = [c["ResumeNS"] - c["PauseNS"] for c in previous]
    buffers = [c["ReceiveBuffer"] for c in previous]
    first_start = min(c["StartNS"] for c in current) - begin
    last_result = max(max(c["PlayNS"], c["DecodeNS"]) for c in current) - begin
    idx = bisect_right(samples, first_start, key=lambda s: s["ns"]) - 1
    require(0 <= idx and idx + 4 * HZ < len(samples), "missing host samples around rejoin")
    rates = [host(samples[i], samples[i + HZ]) for i in range(idx, idx + 4 * HZ, HZ)]
    return {
        "mode": mode,
        "round": r,
        "viewers": len(current),
        "cuts": sum(c["Cut"] for c in previous),
        "queue_timeout": sum(c["log"]["reason"] == "queue_timeout" for c in previous),
        "pause_min_ns": min(pauses),
        "pause_max_ns": max(pauses),
        "buffer_min": min(buffers),
        "buffer_max": max(buffers),
        "read_bytes": sum(c["PausedReadBytes"] for c in previous),
        "pause_input": sum(c["PausedExpected"] for c in previous),
        "pause_received": sum(c["PausedPackets"] for c in previous),
        "delay_min_ns": min(delays),
        "delay_max_ns": max(delays),
        "max_play_ns": max(c["PlayNS"] - c["StartNS"] for c in current),
        "first_idr_min": min(c["RequiredIDR"] for c in current),
        "first_idr_max": max(c["RequiredIDR"] for c in current),
        "required": sum(c["Expected"] for c in current),
        "missing": sum(c["Missing"] for c in current),
        "host_peak_pct": max(rates),
        "cpu_from_ns": samples[idx]["ns"],
        "cpu_until_ns": samples[idx + 4 * HZ]["ns"],
        "first_start_ns": first_start,
        "last_result_ns": last_result,
        "empty_ticks": rates.count(-1),
    }


def pictures(mode, previous, group, sent):
    for old, c in zip(previous, group, strict=True):
        if c["Picture"]:
            frame = c["FirstIDR"]
            interrupted = old["ClosedNS"] if mode == "churn" else old["PauseNS"]
            require(
                old["Reader"] == c["Reader"]
                and 0 < interrupted <= c["StartNS"]
                and 0 <= frame < len(sent)
                and c["PlayNS"] <= sent[frame] <= c["DecodeNS"] <= c["ClosedNS"],
                "decode",
            )
            yield {
                "mode": mode,
                "round": c["Round"],
                "reader": c["Reader"],
                "required_idr": c["RequiredIDR"],
                "decoded_idr": frame,
                "elapsed_ns": c["DecodeNS"] - c["StartNS"],
                "interruption_ns": c["DecodeNS"] - interrupted,
                "idr_wait_ns": sent[frame] - c["StartNS"],
                "sha256": c["Picture"],
            }


def summarize(root, meta, prefix, mode, tables):
    path = root / mode
    trial = read(path / "trial.json")
    files = ("samples.csv", "server.log", "traffic.json", "loader.log")
    require({k: sha(path / k) for k in files} == trial["sha256"], f"changed raw data: {mode}")
    for name in ("input.sdp", "input.rtp"):
        require(sha(path / name) == sha(root / name), f"trial input: {mode}")
    data = read(path / "traffic.json")
    seconds = trial["seconds"]
    require(data["Mode"] == mode and data["Count"] == meta["viewers"], "scenario")
    require(data["Seconds"] == seconds and len(data["SentNS"]) == FPS * seconds, "duration")
    with (path / "samples.csv").open() as f:
        samples = [ints(line) for line in csv.DictReader(f)]
    require(len(samples) > seconds * HZ and all(a["ns"] < b["ns"] for a, b in pairwise(samples)), "samples")
    evidence = connection_log(path, data, trial)
    regular, groups = cohorts(data, prefix)
    frames = len(data["SentNS"])
    packets = first(prefix, frames)
    normal = group_counts(regular)
    normal["incomplete"] = sum(
        c["Received"] != packets or c["LastFrame"] != frames - 1 or not c["FirstNS"] for c in regular
    )
    tables["windows"].extend(windows(data, prefix, samples))
    affected = [c for group in groups for c in group]
    if affected:
        disturbed = group_counts(affected)
        disturbed["incomplete"] = sum(
            c["Missing"] != 0
            or c["Received"] < c["Expected"] + c["PausedPackets"]
            or (not c["PauseNS"] and c["Received"] != c["Expected"])
            or c["LastFrame"] < c["EndFrame"] - 1
            or not c["FirstNS"]
            for c in affected
        )
        evidence["affected"] = disturbed
        for r, (old, new) in enumerate(pairwise(groups), 1):
            tables["rejoins"].append(rejoin(mode, r, old, new, samples, data["BeginNS"]))
            tables["pictures"].extend(pictures(mode, old, new, data["SentNS"]))
    if mode == "steady":
        span = min(900, (seconds - data["Warmup"]) // 2)
        for key, start in (("first", data["Warmup"]), ("last", seconds - span)):
            rss = [s["rss"] for s in samples if start * SECOND <= s["ns"] < (start + span) * SECOND]
            evidence[f"rss_{key}"] = {"seconds": span, "samples": len(rss), "median": int(median(rss))}
    return {
        "started": trial["started"],
        "seconds": seconds,
        "warmup": data["Warmup"],
        "start_sample_ns": samples[0]["ns"],
        "send_ns": data["EndNS"] - data["BeginNS"],
        "sampling_ns": samples[seconds * HZ]["ns"] - samples[0]["ns"],
        "missing_load_samples": sum(s["load_cpu"] < 0 for s in samples[: seconds * HZ + 1]),
        "regular": normal,
        **evidence,
        "recovery": after_load(samples, data, trial),
        "raw_sha256": trial["sha256"],
    }


def collect(root, out):
    manifest = read(root / "metadata.json")
    prefix = checked_input(root, manifest)
    tables = {"windows": [], "rejoins": [], "pictures": []}
    trials = {mode: summarize(root, manifest, prefix, mode, tables) for mode in manifest["modes"]}
    out.mkdir(parents=True)
    for name, rows in tables.items():
        write(out / f"{name}.csv", rows)
    summary = {
        "metadata": manifest,
        "rtp_by_second": [prefix[i + FPS] - prefix[i] for i in range(0, 720, FPS)],
        "trials": trials,
        "csv_sha256": {k: sha(out / f"{k}.csv") for k in tables},
    }
    save(out / "results.json", summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("raw", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    collect(args.raw, args.out)

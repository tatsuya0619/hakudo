"""Save results for every viewer and distinguish stale frames from recovery with fresh video."""

import argparse
import csv
import itertools
import json
import math
from collections import defaultdict
from pathlib import Path
from statistics import median

from cases import MODES, ROUNDS, SEND_BUFFERS, SERVERS, report


def export(source, directory):
    from measure import HERE, sha

    meta = json.loads((source / "recovery.json").read_text())
    measured = [HERE / "recovery.py", HERE / "viewers.go", HERE.parent / "phase3/wire.py"]
    if meta["source_sha256"] != {f.name: sha(f) for f in measured}:
        raise ValueError("recovery sources changed")
    if sha(source / "viewers") != meta["viewers_sha256"] or sha(source / "input.sdp") != meta["sdp_sha256"]:
        raise ValueError("viewer binary or SDP changed")
    rows = []
    for trial in meta["rows"]:
        key = {k: trial[k] for k in ("rep", "server", "mode")}
        for i, viewer in enumerate(trial.pop("viewers")):
            viewer["continuous_to_end"] = int(viewer["continuous_to_end"])
            rows.append(key | {"viewer": i} | viewer)
    directory.mkdir(parents=True)
    (directory / "metadata.json").write_text(json.dumps(meta, indent=2) + "\n")
    report.save_csv(directory / "viewers.csv", rows)


def validate(r, resume_after=20):
    planned = r["mode"] == "planned"
    if r["first_end"] not in {"cut", "deadline", "planned", "end"} or r["retry_end"] not in {
        "none",
        "play_failed",
        "cut",
        "deadline",
        "end",
    }:
        raise ValueError("unknown end reason")
    if (r["first_end"] == "planned") != planned or not (7.25 if planned else resume_after) <= r[
        "resume_s"
    ] < 26:
        raise ValueError("wrong recovery window")
    if not planned and not (0 < r["pause_s"] < r["resume_s"] and r["pause_rcvbuf"] > 0):
        raise ValueError("wrong pause time or receive buffer")
    if not 0 <= r["max_gap"] < 5485 or min(r["bad_cseq"], r["decoder_errors"], r["unmatched"]) < 0:
        raise ValueError("invalid diagnostic count")
    if not 0 <= r["retry_unmatched"] <= r["unmatched"]:
        raise ValueError("invalid mismatch count")
    if not 0 <= r["fresh_on_original"] <= r["fresh"]:
        raise ValueError("invalid fresh picture count")
    if r["retry_end"] in {"none", "play_failed"} and r["fresh"] != r["fresh_on_original"]:
        raise ValueError("no session for new pictures")
    if r["retry_end"] != "none":
        earliest = max(r["disconnected_s"], r["resume_s"]) + (0 if planned else 0.1)
        if r["first_end"] not in {"planned", "cut"} or r["retry_s"] + 1e-6 < earliest:
            raise ValueError("unexpected or early retry")
        if r["retry_end"] != "play_failed" and r["play_s"] < r["retry_s"]:
            raise ValueError("PLAY precedes retry")
    if r["live"] not in (0, 1) or r["continuous_to_end"] not in (0, 1):
        raise ValueError("wrong decoder flags")
    if not 0 <= r["fresh"] + max(0, r["stale"]) <= r["decoded"] - r["unmatched"]:
        raise ValueError("wrong picture count")
    if not r["live"] and any(
        r[key] != -1 for key in ("recovery_ms", "lag_ms", "retry_ms", "stale", "latest")
    ):
        raise ValueError("time assigned to offline decoding")
    if not r["fresh"]:
        if any(r[k] != -1 for k in ("first", "latest", "recovery_ms", "lag_ms")) or r["continuous_to_end"]:
            raise ValueError("time or picture for failed recovery")
        return
    if not 0 <= r["first_eligible"] <= r["first"] < 720:
        raise ValueError("picture from before read resumption")
    if r["continuous_to_end"] and r["fresh"] != 720 - r["first"]:
        raise ValueError("incomplete tail")
    if r["live"]:
        if not r["first"] <= r["latest"] < 720 or r["stale"] < 0:
            raise ValueError("inconsistent live decoder")
        if not 0 <= r["recovery_ms"] <= (26 - r["resume_s"]) * 1000 + 1e-6:
            raise ValueError("picture outside recovery window")
        if not math.isclose(r["lag_ms"], (r["latest"] - r["first"]) * 1000 / 30):
            raise ValueError("wrong lag")


def planned_ok(r):
    return (
        r["retry_end"] == "end"
        and not r["decoder_errors"]
        and r["idr_missing"] == 0
        and r["first"] == r["planned_idr"] == 240
        and r["continuous_to_end"] == 1
    )


def background_ok(trial):
    stats = trial["background"]
    if trial["mode"] == "planned":
        if stats or trial["regular"]:
            raise ValueError("unexpected background load")
        return True
    missed = 4301600 - trial["regular"]
    incomplete, worst = stats["Incomplete"], stats["MaxMissing"]
    if (
        stats["Received"] != trial["regular"]
        or any(type(n) is not int or n < 0 for n in stats.values())
        or max(incomplete, stats["Cuts"], stats["LateStarts"]) > 950
        or worst > 4528
        or not max(incomplete, worst) <= missed <= incomplete * worst
    ):
        raise ValueError("inconsistent background counts")
    warm = 950 if trial["server"] in ("mtx1", "mtx2") else 0
    return (
        not missed
        and stats["WarmMissing"] == warm
        and not any(stats[k] for k in ("Cuts", "Duplicates", "Reordered", "LateStarts"))
    )


def read(directory):
    meta = json.loads((directory / "metadata.json").read_text())
    main = json.loads((directory.parent / "main/metadata.json").read_text())
    modes = ["stop"] if meta["resume_after"] == 20.5 else [*MODES, "planned"]
    if (
        meta["input_sha256"] != main["input"]["normalized_sha256"]
        or meta["sdp_sha256"] != main["sdp_sha256"]
        or meta["binary_sha256"] != main["binary_sha256"]
        or meta["ffmpeg"] != main["ffmpeg"]
        or meta["servers"] != [*SERVERS, *SEND_BUFFERS]
        or meta["resume_after"] not in (20, 20.5)
        or meta["modes"] != modes
        or meta["rounds"] != ROUNDS
        or meta["live"] != 5
        or meta["retry_seconds"] != 0.1
        or meta["attempt_limit"] != 1
    ):
        raise ValueError("wrong setup for recovery tests")
    cases = [(s, mode) for mode in modes for s in (*SERVERS, *SEND_BUFFERS)]
    groups = defaultdict(list)
    trials = iter(meta["rows"])
    with (directory / "viewers.csv").open(newline="") as f:
        records = csv.DictReader(f)
        for rep in range(1, ROUNDS + 1):
            for s, mode in cases if rep % 2 else reversed(cases):
                trial = next(trials)
                if (trial["rep"], trial["server"], trial["mode"]) != (rep, s, mode):
                    raise ValueError("wrong order")
                background_ok(trial)
                if not math.isfinite(trial["send_lag_ms"]) or trial["send_lag_ms"] < 0:
                    raise ValueError("invalid sender clock")
                if len(trial["resume_host_pct"]) != 4 or not all(
                    0 <= x <= 100 for x in [trial["host_pct"], *trial["resume_host_pct"]]
                ):
                    raise ValueError("missing host samples")
                for i in range(1 if mode == "planned" else 50):
                    r = next(records)
                    for k, v in r.items():
                        if k not in {"server", "mode", "first_end", "retry_end"}:
                            r[k] = json.loads(v)
                            if not math.isfinite(r[k]):
                                raise ValueError("invalid value")
                    if (r["rep"], r["server"], r["mode"], r["viewer"]) != (rep, s, mode, i):
                        raise ValueError("wrong viewer identity")
                    if r["live"] != int(i % 10 == 0):
                        raise ValueError("wrong timed sample")
                    validate(r, meta["resume_after"])
                    groups[s, mode].append(r)
        if next(trials, None) or next(records, None):
            raise ValueError("unexpected extra data")
    return groups


def quality_issues(directory):
    meta = json.loads((directory / "metadata.json").read_text())
    return [
        (r["rep"], r["server"], r["mode"])
        for r in meta["rows"]
        if not background_ok(r)
        or max(r["host_pct"], *r["resume_host_pct"]) >= 80
        or r["send_lag_ms"] >= 1000 / 30
    ]


def by_trial(rows, field):
    return [
        median(r[field] for r in group)
        for _, group in itertools.groupby(
            (r for r in rows if r["live"] and r[field] >= 0), key=lambda r: r["rep"]
        )
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--export", type=Path)
    args = parser.parse_args()
    if args.export:
        export(args.export, args.directory)
    groups = read(args.directory)
    print("quality issues", quality_issues(args.directory))
    for (server, mode), rows in groups.items():
        passed = [r for r in rows if planned_ok(r)] if mode == "planned" else [r for r in rows if r["fresh"]]
        print(
            server, mode, f"{len(passed)}/{len(rows)}", "retries", sum(r["retry_end"] != "none" for r in rows)
        )
        timed = [r for r in passed if r["live"]]
        if timed:
            print("timed", len(timed))
            for field in ("recovery_ms", "lag_ms"):
                by_rep = by_trial(timed, field)
                print(field, f"{median(by_rep):.2f} [{min(by_rep):.2f}, {max(by_rep):.2f}]")


if __name__ == "__main__":
    main()

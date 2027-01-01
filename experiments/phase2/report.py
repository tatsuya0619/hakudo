"""Export completed runs to CSV and compute medians and ranges for each test case."""

import argparse
import csv
import hashlib
import json
import math
import re
from collections import defaultdict
from pathlib import Path
from statistics import median

RUNS, GROUPS, META = "phase-2-runs.csv", "phase-2-viewers.csv", "phase-2.json"
SETTINGS = ("n", "mode", "queue", "timeout_s", "server_procs", "load_procs")
QUANTILES = ("P50us", "P95us", "P99us", "MaxUs")
KINDS = ("Regular", "Affected")


def sequence(meta):
    keys = meta["cases"]
    if not keys or len(keys) != len(set(keys)) or meta["rounds"] < 1:
        raise ValueError("empty or duplicate case list")
    for rep in range(1, meta["rounds"] + 1):
        for key in keys if rep % 2 else reversed(keys):
            yield key, rep


def save_csv(path, rows):
    with path.open("x", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def peak_window(path, info):
    """Check up to eight frames per half-open 250 ms window at a constant 30 fps."""
    if info["fps"] != 30:
        raise ValueError("expected 30 fps")
    digest = hashlib.sha256()
    frames = []
    count = size = 0
    with path.open("rb") as f:
        while header := f.read(4):
            length = int.from_bytes(header[2:], "big")
            data = f.read(length)
            if (
                header[:2] != b"$\x00"
                or len(header) != 4
                or len(data) != length
                or not 13 <= length <= 1200
            ):
                raise ValueError("invalid input block")
            digest.update(header + data[:2])
            digest.update(data[12:])
            count += 1
            size += 4 + length
            if data[1] & 128:
                frames.append((count, size))
                count = size = 0
    if count or len(frames) != info["frames"] or digest.hexdigest() != info["normalized_sha256"]:
        raise ValueError("input differs from metadata")
    windows = [frames[i : i + 8] for i in range(len(frames) - 7)]
    return {
        "max_packets": max(sum(n for n, _ in w) for w in windows),
        "max_wire_bytes": max(sum(b for _, b in w) for w in windows),
    }


def export(source, dest):
    meta = json.loads((source / "metadata.json").read_text())
    root = Path(__file__).resolve().parent
    for name, digest in meta["source_sha256"].items():
        if Path(name).name != name:
            raise ValueError("expected a file name")
        file = root.parent / "phase1" / name if name in {"rtsp-only.yml", "rtsp-probe.py"} else root / name
        if hashlib.sha256(file.read_bytes()).hexdigest() != digest:
            raise ValueError(f"measurement source changed: {name}")
    rows, groups = [], []
    for key, rep in sequence(meta):
        record = json.loads((source / f"{rep:02}-{key}" / "result.json").read_text())
        if (record.pop("case"), record.pop("rep")) != (key, rep):
            raise ValueError(f"wrong result for {rep}-{key}")
        ident = {"case": key, "rep": rep}
        row = {
            **ident,
            "started": record.pop("started"),
            **dict(zip(SETTINGS, record.pop("settings"), strict=True)),
        }
        for kind in KINDS:
            group = record.pop(kind)
            if group["Readers"]:
                delay = group.pop("Delay")
                groups.append({**ident, "group": kind, **group, **delay})
        for k in ("SendLag", "Write"):
            row.update({f"{k}{q}": v for q, v in record.pop(k).items()})
        rows.append({**row, **{k: round(v, 6) for k, v in record.items()}})
    meta["peak_250ms"] = peak_window(source / "input.rtp", meta["input"])
    dest.mkdir()
    (dest / META).write_text(json.dumps(meta, indent=2) + "\n")
    save_csv(dest / RUNS, rows)
    save_csv(dest / GROUPS, groups)


def read_rows(path):
    with path.open(newline="") as f:
        for row in csv.DictReader(f):
            for k, v in row.items():
                if k not in {"case", "started", "group", "mode"}:
                    x = float(v)
                    if not math.isfinite(x) or x < 0:
                        raise ValueError(f"{path.name}: invalid {k}")
                    row[k] = int(x) if x.is_integer() else x
            yield row


def validate_windows(mode, group):
    fields = {"IDRExpected", "IDRReceived", "IDRMissing", "WaitExpected", "WaitMissing", "MinOnTime"}
    if fields.isdisjoint(group):
        return
    if not fields.issubset(group) or group["Expected"] <= 0:
        raise ValueError("incomplete delivery windows")
    after = group["IDRExpected"]
    waiting = group["WaitExpected"]
    before = group["Expected"] - after - waiting
    earlier_losses = group["Missing"] - group["IDRMissing"] - group["WaitMissing"]
    if not (
        0 <= earlier_losses <= before
        and 0 <= group["WaitMissing"] <= waiting
        and 0 <= group["IDRMissing"] <= after
        and group["IDRReceived"] + group["IDRMissing"] == after
    ):
        raise ValueError("wrong IDR packet counts")
    if group["group"] == "Regular" or mode not in ("late", "reconnect"):
        if waiting or before:
            raise ValueError("unexpected join window")
    elif (mode == "late" and before) or not after:
        raise ValueError("wrong post-PLAY interval")
    fraction = (group["Received"] - group["OverFrame"]) / group["Expected"]
    if not 0 <= group["MinOnTime"] <= fraction or (group["Readers"] == 1 and group["MinOnTime"] != fraction):
        raise ValueError("wrong minimum on-time fraction")


def validate(row, group):
    if group["Expected"] + group["Excluded"] != row["InputPackets"] * group["Readers"]:
        raise ValueError("wrong packet denominator")
    if group["Excluded"] and (group["group"] != "Affected" or row["mode"] not in ("late", "reconnect")):
        raise ValueError("unplanned exclusions")
    if group["Received"] + group["Missing"] != group["Expected"]:
        raise ValueError("missing packet accounting")
    if not (0 <= group["ReadersMissing"] <= min(group["Missing"], group["Readers"])):
        raise ValueError("invalid number of affected readers")
    if not group["MaxMissing"] <= group["Missing"] <= group["MaxMissing"] * group["ReadersMissing"]:
        raise ValueError("invalid missing packet maximum")
    if group["OverFrame"] > group["Received"] or group["AfterEnd"] > group["Received"]:
        raise ValueError("excess delayed packets")
    if group["Bytes"] > row["InputBytes"] * group["Readers"]:
        raise ValueError("excess delivery")
    window_bytes = group["BeforeResumeBytes"] + group["LastFourBytes"]
    if window_bytes > group["Bytes"] or (window_bytes == group["Bytes"]) != (group["AfterEnd"] == 0):
        raise ValueError("inconsistent received bytes")
    if (
        not group["Excluded"]
        and not group["Missing"]
        and group["Bytes"] != row["InputBytes"] * group["Readers"]
    ):
        raise ValueError("wrong total bytes")
    delays = [group[k] for k in QUANTILES]
    if delays != sorted(delays) or (group["Received"] > 0) != (delays[-1] > 0):
        raise ValueError("invalid delay distribution")
    if group["Duplicate"] or group["Reordered"]:
        raise ValueError("duplicate or reordered packets")
    validate_windows(row["mode"], group)


def read(dest):
    meta = json.loads((dest / META).read_text())
    runs = list(read_rows(dest / RUNS))
    if [(r["case"], r["rep"]) for r in runs] != list(sequence(meta)):
        raise ValueError("incomplete or unordered run list")
    if len({(r["InputPackets"], r["InputBytes"]) for r in runs}) != 1:
        raise ValueError("inconsistent input")
    groups = defaultdict(dict)
    for g in read_rows(dest / GROUPS):
        pair = g["case"], g["rep"]
        if g["group"] not in KINDS or g["group"] in groups[pair]:
            raise ValueError(f"unexpected group for {pair}")
        groups[pair][g["group"]] = g
    result = defaultdict(list)
    for row in runs:
        pair = row["case"], row["rep"]
        members = groups.pop(pair, {})
        if "Regular" not in members:
            raise ValueError(f"missing regular group for {pair}")
        if result[row["case"]] and any(result[row["case"]][0][k] != row[k] for k in SETTINGS):
            raise ValueError(f"settings changed for {pair}")
        mode = row["mode"]
        if mode in ("normal", "direct"):
            expected = 0
        elif mode in ("late", "reconnect"):
            expected = 1
        elif mode in ("slow", "stop"):
            expected = row["n"] // 20
        else:
            raise ValueError(f"unknown mode for {pair}")
        if (
            members["Regular"]["Readers"] != row["n"] - expected
            or members.get("Affected", {}).get("Readers", 0) != expected
        ):
            raise ValueError(f"unexpected reader count for {pair}")
        for g in members.values():
            validate(row, g)
        if not (19900 <= row["sample_ms"] <= 20100 and abs(row["ElapsedMs"] - row["sample_ms"]) <= 50):
            raise ValueError(f"window mismatch for {pair}")
        if row["rss"] > row["peak"] or row["counts"] < 150 or row["host_pct"] > 100:
            raise ValueError(f"invalid resource samples for {pair}")
        result[row["case"]].append({**row, **members})
    if groups:
        raise ValueError("orphan group")
    return result


def span(values):
    return f"{median(values):.2f} [{min(values):.2f}, {max(values):.2f}]"


def rss_increments(results):
    """Return steady-state RSS growth in KiB per viewer against a matching one-viewer run."""

    def setting(row):
        return tuple(row[k] for k in SETTINGS if k != "n")

    one = {
        setting(rows[0]): median(r["rss"] for r in rows) for rows in results.values() if rows[0]["n"] == 1
    }
    increments = {}
    for name, rows in results.items():
        first = rows[0]
        key = setting(first)
        if first["mode"] == "normal" and first["n"] > 1 and key in one:
            delta = median(r["rss"] for r in rows) - one[key]
            increments[name] = delta / (first["n"] - 1) / 1024
    return increments


def report(results):
    print(
        "Case | Group | Runs | p50 ms | p95 ms | p99 ms | Total missing RTP packets | "
        "Total viewer disconnects | Received Mbit/s | Receive rate % | Within 1/30 s % | CPU % | "
        "Steady-state RSS MiB | Peak RSS MiB | RSS growth KiB/viewer | Total server timeouts"
    )
    increments = rss_increments(results)
    for name, rows in results.items():
        resources = (
            span([r["cpu"] for r in rows]),
            span([r["rss"] / 2**20 for r in rows]),
            span([r["peak"] / 2**20 for r in rows]),
            f"{increments[name]:.2f}" if name in increments else "-",
            sum(r["timeouts"] for r in rows),
        )
        for k in KINDS:
            if k not in rows[0]:
                continue
            groups = [r[k] for r in rows]
            latency = [
                span([g[q] / 1000 for g in groups]) if all(g["Received"] for g in groups) else "-"
                for q in QUANTILES[:3]
            ]
            mbps = span(
                [
                    (r[k]["BeforeResumeBytes"] + r[k]["LastFourBytes"]) * 8 / r["ElapsedMs"] / 1000
                    for r in rows
                ]
            )
            expected = sum(g["Expected"] for g in groups)
            received = sum(g["Received"] for g in groups)
            on_time = received - sum(g["OverFrame"] for g in groups)
            print(
                name,
                k,
                len(rows),
                *latency,
                sum(g["Missing"] for g in groups),
                sum(g["Cuts"] for g in groups),
                mbps,
                f"{received * 100 / expected:.3f}" if expected else "-",
                f"{on_time * 100 / expected:.3f}" if expected else "-",
                *(resources if k == "Regular" and name != "direct" else ["-"] * len(resources)),
                sep=" | ",
            )


def interop(path):
    """Check that FFplay decoded the same 180 frames in every run."""
    times = {"1200": [], "default": []}
    reference = None
    order = [(r, s) for r in range(1, 6) for s in (times if r % 2 else reversed(times))]
    with path.open(newline="") as f:
        for row, (rep, label) in zip(csv.DictReader(f), order, strict=True):
            digest = row["showinfo_sha256"]
            if not re.fullmatch("[0-9a-f]{64}", digest) or (reference and digest != reference):
                raise ValueError("FFplay checksum mismatch")
            reference = digest
            ms = float(row["first_ms"])
            if (
                (int(row["rep"]), row["pkt_size"]) != (rep, label)
                or int(row["repacketized"]) != int(label == "default")
                or not 20 <= int(row["start_frame"]) < 60
                or int(row["frames"]) != 180
                or not 0 < ms < 10_000
            ):
                raise ValueError("unexpected FFplay run")
            times[label].append(ms)
    return times


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "directory", type=Path, help="directory with saved CSV files, or a new output directory with --export"
    )
    parser.add_argument("--export", type=Path, help="directory with all completed runs from run.py")
    args = parser.parse_args()
    if args.export:
        export(args.export, args.directory)
    report(read(args.directory))
    live = args.directory / "phase-2-interop.csv"
    if live.is_file():
        for label, values in interop(live).items():
            print(f"FFplay {label} / time to first decoded frame (ms) / {span(values)}")

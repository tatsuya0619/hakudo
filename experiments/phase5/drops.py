"""Summarize MediaMTX drop reports for normal viewers without session names or ports."""

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "phase4"))
from cases import ROUNDS, order
from sessions import viewer_ports

JST = timezone(timedelta(hours=9))


def summarize(case, path, row):
    ports = viewer_ports(case, path)
    log = (path / "server.log").read_bytes()
    start = datetime.fromisoformat(row["started"])
    sessions = {}
    by_second = {}
    counts = Counter()
    for line in log.decode().splitlines():
        created = re.search(r"\[session (\w+)\] created by 127\.0\.0\.1:(\d+)$", line)
        if created:
            if created[1] in sessions:
                raise ValueError("ambiguous session")
            sessions[created[1]] = int(created[2])
        warning = re.fullmatch(
            r"(\S+ \S+) WAR \[RTSP\] \[session (\w+)\] reader is too slow, discarding (\d+) frames?", line
        )
        if warning and ports[sessions[warning[2]]] == "Regular":
            count = int(warning[3])
            counts[warning[2]] += count
            local = datetime.strptime(warning[1], "%Y/%m/%d %H:%M:%S").replace(tzinfo=start.tzinfo)
            stamp = local.astimezone(JST).strftime("%Y/%m/%d %H:%M:%S")
            second = by_second.setdefault(stamp, {"messages": 0, "reported_drops": 0})
            second["messages"] += 1
            second["reported_drops"] += count

    group = row["Regular"]
    if not counts or counts.total() != group["ReportedDrops"]:
        raise ValueError("regular group does not match server log")
    last = datetime.strptime(max(by_second), "%Y/%m/%d %H:%M:%S").replace(tzinfo=JST)
    return {
        "case": case.key,
        "rep": row["rep"],
        "started": row["started"],
        "reported_drops": counts.total(),
        "warm_missing": group["WarmMissing"],
        "measured_missing": group["Missing"],
        "warnings": sum(s["messages"] for s in by_second.values()),
        "last_warning_within_seconds_of_start": int((last - start).total_seconds()) + 1,
        "by_second_jst": by_second,
        "readers_with_warnings": len(counts),
        "reader_drops_min": min(counts.values()),
        "reader_drops_median": median(counts.values()),
        "reader_drops_max": max(counts.values()),
        "server_log_sha256": hashlib.sha256(log).hexdigest(),
    }


def scan(directory):
    found = []
    for rep, case in order("main", ROUNDS):
        if not case.parallelism:
            continue
        path = directory / f"{rep:02}-{case.key}"
        row = json.loads((path / "result.json").read_text())
        if (row["case"], row["rep"]) != (case.key, rep):
            raise ValueError(f"wrong trial in {path}")
        if row["Regular"]["ReportedDrops"]:
            found.append(summarize(case, path, row))
    return found


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="output directory from measure.py --suite main")
    print(json.dumps(scan(parser.parse_args().directory), indent=2))

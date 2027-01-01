"""Match viewer source ports to the reasons the server closed each connection."""

import json
import re
from collections import Counter


def viewer_ports(case, path):
    roles = json.loads((path / "sessions.json").read_text())
    expected = Counter(range(case.n))
    if case.mode == "reconnect":
        expected[0] += 1
    if Counter(r["Reader"] for r in roles) != expected:
        raise ValueError("unexpected set of viewer connections")
    ports = {}
    for r in roles:
        port = r["LocalPort"]
        affected = r["Reader"] < case.affected
        role = case.mode if affected else "normal"
        group = "Affected" if affected else "Regular"
        if port in ports or r["Role"] != role or r["Group"] != group:
            raise ValueError(f"ambiguous viewer: {r}")
        ports[port] = group
    return ports


def mediamtx(log, ports, counts):
    if "remuxing them into smaller ones" in log or " ERR " in log:
        raise ValueError("unexpected MediaMTX stream or error")
    sessions, readers = {}, set()
    for session, event in re.findall(r"\[session ([0-9a-f]+)\] (.*)", log):
        if match := re.fullmatch(r"created by 127\.0\.0\.1:(\d+)", event):
            if session in sessions:
                raise ValueError("ambiguous MediaMTX session")
            sessions[session] = int(match[1])
        elif event.startswith("is reading from path 'live'"):
            if session in readers or sessions[session] not in ports:
                raise ValueError("unexpected MediaMTX reader")
            readers.add(session)
        elif event.startswith("reader is too slow"):
            match = re.fullmatch(r"reader is too slow, discarding (\d+) frames?", event)
            if not match or session not in readers:
                raise ValueError("unmapped MediaMTX warning")
            counts[ports[sessions[session]]]["ReportedDrops"] += int(match[1])
        elif event.startswith("destroyed: ") and session in readers:
            readers.remove(session)
            port = sessions[session]
            group = counts[ports.pop(port)]
            if event.startswith("destroyed: write tcp ") and event.endswith(
                f"->127.0.0.1:{port}: i/o timeout"
            ):
                group["Timeouts"] += 1
            elif event != "destroyed: not in use":
                raise ValueError(f"unclassified MediaMTX close: {event}")
    if readers or ports or log.count("i/o timeout") != sum(c["Timeouts"] for c in counts.values()):
        raise ValueError("incomplete MediaMTX session log")


def hakudo(rows, ports, counts, packets, frames):
    (source,) = [row for row in rows if row["event"] == "source_end"]
    if int(source["rtp"]) != packets or int(source["frames"]) != frames:
        raise ValueError("wrong publication length")
    if any(int(source[key]) for key in ("missing", "duplicate", "late", "damaged", "incomplete")):
        raise ValueError("damaged input")
    publishers = 0
    for row in rows:
        if row["event"] != "closed":
            continue
        if row["status"] != "200" or row["gen"] != source["gen"]:
            raise ValueError(f"unexpected generation or response: {row}")
        reason = row["reason"]
        if row["state"] == "Stage.Recording" and reason == "eof":
            publishers += 1
            continue
        if row["state"] not in ("Stage.Playing", "Stage.Waiting"):
            raise ValueError(f"unexpected state: {row}")
        name = ports.pop(int(row["port"]))
        group = counts[name]
        if reason == "queue_timeout":
            group["Timeouts"] += 1
        elif reason not in ("eof", "source_end") or int(row["pending"]):
            group["OtherFailures"] += 1
        group["SkippedFrames"] += int(row.get("skipped", 0))
        group["Resumes"] += int(row.get("resumes", 0))
        if name == "Regular" and int(row["rtp"]) != packets:
            group["ShortSends"] += 1
    if ports or publishers != 1 or int(rows[-1]["refused"]):
        raise ValueError("incomplete Hakudo session log")


def summarize(case, path, rows, packets, frames):
    ports = viewer_ports(case, path)
    counts = {
        name: dict.fromkeys(
            ("Timeouts", "OtherFailures", "ShortSends", "ReportedDrops", "SkippedFrames", "Resumes"), 0
        )
        for name in set(ports.values())
    }
    if case.parallelism:
        mediamtx((path / "server.log").read_text(), ports, counts)
    else:
        hakudo(rows, ports, counts, packets, frames)
    return counts

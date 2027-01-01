import signal
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BINARY = ROOT / "server" / "hakudo"


def entries(directory, event=None):
    lines = (directory / "server.log").read_text().splitlines(keepends=True)
    rows = []
    for line in lines:
        if not line.endswith("\n"):
            continue
        if not line.startswith("event="):
            raise RuntimeError(f"unexpected server output in {directory}: {line}")
        item = dict(word.split("=", 1) for word in line.split())
        if event is None or item["event"] == event:
            rows.append(item)
    return rows


def wait_for(directory, event, count=1, timeout=4):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        found = entries(directory, event)
        if len(found) >= count:
            return found[-1]
        time.sleep(0.005)
    raise TimeoutError(f"{directory}: expected {count} {event} events, got {entries(directory)[-4:]}")


def released(directory):
    rows = entries(directory)
    if not rows or rows[-1]["event"] != "stopped" or rows[0]["event"] != "ready":
        raise RuntimeError(f"incomplete log in {directory}")
    for row in rows:
        if row["event"] == "error":
            raise RuntimeError(f"server error: {row}")
        if row["event"] in ("idle", "stopped"):
            for name in ("active", "refs", "bodies", "queued", "log_drops"):
                if int(row[name]) != 0:
                    raise RuntimeError(f"{name}: {row}")
            for name in ("bytes", "stream"):
                expected = "0" if row["event"] == "stopped" else rows[0][name]
                if row[name] != expected:
                    raise RuntimeError(f"{name} should be {expected}: {row}")
    connections = {}
    for row in rows:
        if row["event"] == "accepted":
            if row["token"] in connections:
                raise RuntimeError(f"duplicate connection in {directory}: {row}")
            connections[row["token"]] = row["port"]
        elif row["event"] == "closed":
            if connections.pop(row["token"], None) != row["port"]:
                raise RuntimeError(f"unknown or repeated disconnect in {directory}: {row}")
        elif row["event"] in ("idle", "stopped") and connections:
            raise RuntimeError(f"unreleased connections: {connections}")
    final = rows[-1]
    for key in ("accepted", "closed", "refused"):
        if sum(r["event"] == key for r in rows) != int(final[key]):
            raise RuntimeError(f"incomplete {key} log in {directory}")
    return final


@contextmanager
def relay(binary, directory, *flags, port=0, stop=signal.SIGTERM):
    directory.mkdir(parents=True, exist_ok=True)
    log = directory / "server.log"
    with log.open("wb") as out:
        proc = subprocess.Popen(
            [Path(binary).resolve(), "--port", str(port), *map(str, flags)],
            cwd=directory,
            env={"PATH": "/usr/bin:/bin"},
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
        )
        try:
            ready = wait_for(directory, "ready")
            yield int(ready["port"]), proc
        finally:
            if proc.poll() is None:
                proc.send_signal(stop)
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                    raise
        if proc.returncode:
            raise RuntimeError(f"server exited {proc.returncode}, see {log}")
        released(directory)

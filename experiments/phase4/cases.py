"""Use the same ADR 0007 test order to run comparisons and validate saved results."""

import sys
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "phase2"))
import report

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]

SERVERS = ("mtx1", "cut", "resume", "mtx2")
SEND_BUFFERS = {"snd64": 65536, "snd256": 262144}
BUFFER_SERVERS = ("mtx1", "resume", *SEND_BUFFERS, "mtx2")
SIZES = (1, 10, 100, 250, 500, 1000)
MODES = ("slow", "stop")
ROUNDS = 5


class Case(NamedTuple):
    server: str
    n: int
    mode: str = "normal"
    wide: bool = False

    @property
    def key(self):
        return f"{self.server}-{self.n}-{self.mode}" + ("-512" if self.wide else "")

    @property
    def parallelism(self):
        return {"mtx1": 1, "mtx2": 2}.get(self.server, 0)

    @property
    def queue(self):
        return 512 if self.wide else (64 if self.parallelism else 128)

    @property
    def affected(self):
        return self.n // 20 if self.mode in MODES else int(self.mode == "reconnect")

    @property
    def resync(self):
        return self.server == "resume" or self.server in SEND_BUFFERS

    @property
    def flags(self):
        flags = ["--resync", "1"] if self.resync else []
        if self.server in SEND_BUFFERS:
            flags += ["--send-buffer", str(SEND_BUFFERS[self.server])]
        if self.wide:
            flags += ["--queue-packets", str(self.queue)]
        return flags


def cases(suite):
    if suite == "tuning":
        return [Case(server, 1000) for server in ("original", "cut")]
    if suite == "smoke":
        return [Case(server, 100) for server in SERVERS]
    if suite == "buffer":
        return [Case(server, 1000, mode) for mode in MODES for server in BUFFER_SERVERS]
    if suite != "main":
        raise ValueError(f"unknown suite {suite}")
    regular = [Case(server, n) for n in SIZES for server in SERVERS]
    mixed = [Case(server, 1000, mode, wide) for wide in (False, True) for mode in MODES for server in SERVERS]
    return regular + mixed + [Case(server, 100, "reconnect") for server in SERVERS]


def order(suite, rounds):
    by_key = {c.key: c for c in cases(suite)}
    for name, rep in report.sequence({"cases": list(by_key), "rounds": rounds}):
        yield rep, by_key[name]

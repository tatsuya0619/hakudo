"""Compare RTSP and mutually authenticated RTSPS on loopback with 1,000 viewers."""

import argparse
import sys
import tempfile
from pathlib import Path

from credentials import flags, issue

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "phase7"))
from measure import BINARY, finish, prepare, trial
from results import LIMITS, order, summarize

TRANSPORTS = ("rtsp", "rtsps")
LIMITS_8 = {**LIMITS, "process_limit": 256 << 20}
SOURCES = (HERE / "compare.py", HERE / "credentials.py")


def compare(out, binary, rounds):
    meta = prepare(out, binary, rounds, limits=LIMITS_8, extra=SOURCES)
    rows = []
    with tempfile.TemporaryDirectory() as directory:
        keys = Path(directory).resolve()
        issue(keys)
        for rep, transport in order(rounds, TRANSPORTS):
            secured = transport == "rtsps"
            rows.append(trial(
                binary, out, meta, rep, 1, transport=transport,
                server_args=flags(keys) if secured else (),
                loader_args=("-tls-dir", keys) if secured else (),
            ))
    finish(out, binary, meta, rows, extra=SOURCES)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--binary", type=Path, default=BINARY)
    parser.add_argument("--rounds", type=int, choices=(1, 5), default=5)
    parser.add_argument("--summarize", action="store_true", help="check existing metadata.json and runs.csv")
    args = parser.parse_args()
    if not args.summarize:
        compare(args.out.resolve(), args.binary.resolve(), args.rounds)
    summarize(args.out, transports=TRANSPORTS, limits=LIMITS_8)

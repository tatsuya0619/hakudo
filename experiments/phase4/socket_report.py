"""Read initial send buffer sizes and completed IDR sends from Hakudo logs."""

import argparse
from pathlib import Path

from cases import MODES, ROUNDS, SEND_BUFFERS, Case, report
from measure import entries


def rows(suite, directory, modes):
    for rep in range(1, ROUNDS + 1):
        for mode in modes:
            for server in ("resume", *SEND_BUFFERS):
                case = Case(server, 1000, mode)
                log = entries(directory / f"{rep:02}-{case.key}")
                sizes = [int(r["snd"]) for r in log if r["event"] == "accepted"]
                resumed = [int(r["resumes"]) for r in log if r["event"] == "closed"]
                final = log[-1]
                if (
                    len(sizes) != len(resumed)
                    or len(sizes) != int(final["accepted"])
                    or final["event"] != "stopped"
                    or int(final["log_drops"])
                ):
                    raise ValueError(f"incomplete {suite} log: {rep} {case.key}")
                yield {
                    "suite": suite,
                    "case": case.key,
                    "rep": rep,
                    "accepted": len(sizes),
                    "min_snd": min(sizes),
                    "max_snd": max(sizes),
                    "resumed_connections": sum(n > 0 for n in resumed),
                    "resumes": sum(resumed),
                }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("buffer", type=Path)
    parser.add_argument("late", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    combined = [*rows("buffer", args.buffer, MODES), *rows("late", args.late, ["stop"])]
    report.save_csv(args.output, combined)


if __name__ == "__main__":
    main()

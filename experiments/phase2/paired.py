"""Run pairs of tests with a 64-entry write queue and vary only server parallelism."""

import run

CASES = {}
for n, mode in [(1, "normal"), (1000, "normal"), (1000, "slow"), (1000, "stop")]:
    for procs in (1, 2):
        CASES[f"mtx{procs}-{n}-{mode}"] = (n, mode, 64, 10, procs, 14)

if __name__ == "__main__":
    run.CASES = CASES
    run.main()

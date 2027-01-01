"""Measure viewer scaling separately with server parallelism set to 2 and a 64-entry write queue."""

import run

base = run.CASES["mtx2-q64-normal"]
CASES = {f"mtx2-q64-{n}": (n, *base[1:]) for n in (1, 10, 100, 250, 500, 1000)}
CASES["mtx1-q64-1000"] = (1000, "normal", 64, 10, 1, 14)

if __name__ == "__main__":
    run.CASES = CASES
    run.main()

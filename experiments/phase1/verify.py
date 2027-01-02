"""Test Blood features and compare contended and independent locks in separate processes."""

import mmap
import os
import re
import resource
import statistics
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENV = dict(os.environ, BLOOD_THREADS="2", BLOOD_NO_VERDICT_CACHE="1")
for key in ("BLOOD_TOOLCHAIN", "BLOOD_STD_STORE", "BLOOD_CPU", "BLOOD_CC", "MACOSX_DEPLOYMENT_TARGET"):
    ENV.pop(key, None)


def run(*args, capture=False, timeout=15):
    return subprocess.run(
        args,
        cwd=HERE,
        env=ENV,
        timeout=timeout,
        check=True,
        text=True,
        stdout=subprocess.PIPE if capture else None,
    ).stdout


def check_mapping(exe, path):
    with path.open("x+b") as file:
        file.truncate(4)
        with mmap.mmap(file.fileno(), 4) as shared:
            shared[:] = (41).to_bytes(4, "little")
            run(exe, "map", path)
            if int.from_bytes(shared[:], "little") != 42:
                raise RuntimeError("shared control word did not change")
    print("shared mapping between processes ok")


def measure(exe, mode):
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    line = run(exe, mode, capture=True)
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    match = re.fullmatch(r"contended=(true|false) left=(\d+) right=(\d+) ns=(\d+)\n", line)
    expected = ("true", "1000000", "0") if mode == "contended" else ("false", "500000", "500000")
    if not match or match.groups()[:3] != expected or int(match[4]) <= 0:
        raise RuntimeError(f"{mode}: {line!r}")
    return (int(match[4]) / 1e6, after.ru_nvcsw - before.ru_nvcsw, after.ru_nivcsw - before.ru_nivcsw)


def main():
    version = run("blood", "--version", capture=True).strip()
    print(version, flush=True)
    manifest = (HERE / "package.blood").read_text()
    fields = re.findall(r"(?m)^[ \t]*toolchain\b(.*)$", manifest)
    pin = re.fullmatch(r'\s*:\s*"([0-9]+\.[0-9]+\.[0-9]+)"\s*', fields[0]) if len(fields) == 1 else None
    if not pin:
        raise RuntimeError("Expected one toolchain version in package.blood")
    if not version.startswith(f"blood {pin[1]} "):
        raise RuntimeError(f"Blood {pin[1]} is required")
    for command in (["check"], ["lint"], ["test", "--engine", "native", "--timeout", "10"]):
        run("blood", "--frozen", *command, timeout=120)
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "probe"
        run("blood", "--frozen", "build", "--release", "-o", exe, timeout=120)
        check_mapping(exe, Path(tmp) / "control")
        observations = [run(exe, capture=True) for _ in range(5)]
        if len(set(observations)) != 1:
            raise RuntimeError(f"probe results differed across runs: {observations!r}")
        print("5 identical runs", observations[0], sep="\n", end="")
        trials = {"independent": [], "contended": []}
        for mode in trials:
            measure(exe, mode)
        for i in range(10):
            for mode in trials if i % 2 == 0 else reversed(trials):
                row = measure(exe, mode)
                print(mode, *row)
                trials[mode].append(row)
        for mode, rows in trials.items():
            for label, values in zip(("ms", "voluntary", "involuntary"), zip(*rows)):
                print(mode, label, "median", statistics.median(values), "range", min(values), max(values))


if __name__ == "__main__":
    main()

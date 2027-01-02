"""Build Hakudo in a temporary directory. Test the binary on its own with two FFplay viewers."""

import argparse
import json
import os
import platform
import resource
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "experiments/phase4"))
from cases import SERVERS, Case
from results import delivered, quality, read


def build(work):
    target = work / "server"
    target.mkdir()
    source = ROOT / "server"
    for path in [source / "package.lock", *source.glob("*.blood"), *source.glob("*.c")]:
        shutil.copyfile(path, target / path.name)
    (work / "scripts").mkdir()
    shutil.copy(ROOT / "scripts" / "build", work / "scripts")
    env = os.environ.copy()
    for key in ("BLOOD_TOOLCHAIN", "BLOOD_STD_STORE", "BLOOD_CPU", "BLOOD_CC", "MACOSX_DEPLOYMENT_TARGET"):
        env.pop(key, None)
    env["BLOOD_THREADS"] = "2"
    subprocess.run(["./scripts/build"], cwd=work, env=env, check=True)
    return target / "hakudo"


def compare(directory):
    runs = read(directory)
    checks = {}
    for case, (row,) in runs.items():
        checks[case.key] = {
            "received": row["Regular"]["Received"],
            "reported_drops": row["Regular"]["ReportedDrops"],
            "send_lag_max_us": row["SendLagMaxUs"],
            "host_pct": row["host_pct"],
            "load_cpu": row["load_cpu"],
            "max_gap_ms": row["max_gap_ms"],
            "delivery": delivered(row),
            "quality": quality(row),
        }
    return checks


def passed(checks):
    return set(checks) == {Case(name, 100).key for name in SERVERS} and all(
        r["delivery"] and r["quality"] for r in checks.values()
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--mediamtx", type=Path, help="also run the short comparison with the official MediaMTX v1.23.0 binary"
    )
    args = parser.parse_args()
    if sys.version_info < (3, 10):
        parser.error(
            f"Python 3.10 or later is required. Found {platform.python_version()}. "
            "Replace python3 with the path to a supported Python interpreter."
        )
    if sys.platform != "darwin" or platform.machine() != "arm64":
        parser.error("run this test on a Mac with Apple silicon")
    tools = {"blood": "--version", "ffmpeg": "-version", "ffplay": "-version"}
    if args.mediamtx:
        if not args.mediamtx.is_file() or not os.access(args.mediamtx, os.X_OK):
            parser.error("check the path to the MediaMTX executable")
        tools["go"] = "version"
    for tool in tools:
        if not shutil.which(tool):
            parser.error(f"could not find {tool}. See the setup instructions in docs/release.md.")

    work = Path(tempfile.mkdtemp(prefix="hakudo-")).resolve()
    print(f"Working in {work}", flush=True)
    started = datetime.now().astimezone().isoformat(timespec="seconds")
    binary = build(work)

    def run(script, *options):
        subprocess.run([sys.executable, "-B", ROOT / "experiments" / script, *options], check=True)

    run("phase5/distribution.py", work / "install", "--binary", binary)
    run("phase3/playback.py", work / "playback", "--binary", binary)
    install = json.loads((work / "install/result.json").read_text())
    summary = {
        "started": started,
        "host": install["host"],
        "python": platform.python_version(),
        "tools": {
            tool: subprocess.check_output([tool, flag], text=True, timeout=10).splitlines()[0]
            for tool, flag in tools.items()
        },
        "fd_limit": resource.getrlimit(resource.RLIMIT_NOFILE)[0],
        "binary": install["binary"],
        "uninstalled": install["uninstalled"],
        "playback": json.loads((work / "playback/result.json").read_text()),
        "comparison": None,
    }
    if args.mediamtx:
        run(
            "phase4/measure.py",
            work / "smoke",
            "--suite",
            "smoke",
            "--hakudo",
            binary,
            "--mediamtx",
            args.mediamtx.resolve(),
        )
        run("phase4/results.py", work / "comparison", "--export", work / "smoke")
        summary["comparison"] = compare(work / "comparison")

    report = work / "summary.json"
    report.write_text(json.dumps(summary, indent=2) + "\n")
    print(f"Saved the summary to {report}")
    if args.mediamtx:
        if not passed(summary["comparison"]):
            for name, row in summary["comparison"].items():
                if not row["delivery"] or not row["quality"]:
                    print(name, row, file=sys.stderr)
            sys.exit("At least one case in the short comparison failed the delivery or measurement checks.")
        print("All 4 cases in the short comparison passed the delivery and measurement checks.")
    print("Verified standalone installation, video relay, removal, and decoding by two FFplay viewers.")


if __name__ == "__main__":
    main()

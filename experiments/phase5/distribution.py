"""Install the standalone Hakudo binary on the development Mac, test relaying video, and remove it."""

import argparse
import hashlib
import json
import platform
import re
import select
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "phase3"))
from host import released, wait_for
from wire import DELTA, Client, rtp


def library(path):
    if not re.fullmatch(r"/usr/lib/[\w.+/-]+\.dylib", path) or ".." in Path(path).parts:
        raise ValueError("unexpected library outside the verified macOS library set")
    return path.removeprefix("/")


def inspect_binary(binary):
    def output(*args):
        return subprocess.check_output([*args, binary], stderr=subprocess.STDOUT, text=True).strip()

    kind = output("/usr/bin/file", "-b")
    if kind != "Mach-O 64-bit executable arm64":
        raise ValueError("expected an arm64 Mach-O executable")
    loads = output("/usr/bin/otool", "-l")
    build = re.search(
        r"cmd LC_BUILD_VERSION\s+cmdsize \d+\s+platform (?:1|MACOS)\s+minos ([\d.]+)\s+sdk ([\d.]+)",
        loads,
    )
    if not build:
        raise ValueError("missing macOS LC_BUILD_VERSION")
    links = output("/usr/bin/otool", "-L").splitlines()[1:]
    signature = output("/usr/bin/codesign", "-dv").splitlines()
    output("/usr/bin/codesign", "--verify", "--strict")
    return {
        "file": kind,
        "minos": build[1],
        "sdk": build[2],
        "bytes": binary.stat().st_size,
        "sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
        "signature": "adhoc" if "Signature=adhoc" in signature else "signed",
        "codesign_verify_strict": True,
        "linked": sorted(library(row.strip().partition(" (compatibility version ")[0]) for row in links),
    }


def loaded_libraries(trace, binary, pid, linked):
    images = set()
    for line in trace.splitlines():
        match = re.fullmatch(rf"dyld\[{pid}\]: <[0-9A-Fa-f-]+> (.+)", line)
        if not match:
            raise ValueError("unexpected dyld trace format or process")
        images.add(match[1])
    if str(binary) not in images:
        raise ValueError("executable missing from dyld trace")
    images.remove(str(binary))
    loaded = sorted(library(image) for image in images)
    if not linked or not set(linked).issubset(loaded):
        raise ValueError("incomplete dyld trace")
    return loaded


def exercise(logs, port):
    with closing(Client(port)) as source, closing(Client(port, 2)) as viewer:
        source.publish()
        viewer.play()
        with closing(Client(port, 4)) as dropped:
            dropped.play()
            source.send(rtp(1))
            viewer.expect(rtp(1))
            dropped.expect(rtp(1))
            dropped.socket.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        closed = wait_for(logs, "closed")
        if int(closed["port"]) != dropped.port or closed["reason"] != "read_error":
            raise ValueError("viewer reset was not observed")
        source.send(rtp(2, DELTA))
        viewer.expect(rtp(2, DELTA))
        source.call("TEARDOWN")
        if viewer.file.read(1):
            raise ValueError("viewer still receiving after teardown")
    wait_for(logs, "idle")


def check_listener(pid, port):
    sockets = subprocess.check_output(
        ["/usr/sbin/lsof", "-nP", "-a", "-p", str(pid), "-iTCP", "-sTCP:LISTEN", "-Fn"],
        text=True,
        timeout=5,
    )
    names = [line[1:] for line in sockets.splitlines() if line.startswith("n")]
    if names != [f"127.0.0.1:{port}"]:
        raise ValueError(f"unexpected listener: {names}")


def relay_check(logs, binary, linked=None):
    env = {"PATH": "/usr/bin:/bin"}
    if linked is not None:
        env["DYLD_PRINT_LIBRARIES"] = "1"
    trace = logs / "stderr"
    with (logs / "server.log").open("wb") as out, trace.open("wb") as err, closing(select.kqueue()) as queue:
        proc = subprocess.Popen(
            [binary, "--port", "0"],
            cwd=binary.parent,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=err,
        )
        try:
            watch = select.kevent(
                proc.pid,
                filter=select.KQ_FILTER_PROC,
                flags=select.KQ_EV_ADD,
                fflags=select.KQ_NOTE_FORK | select.KQ_NOTE_EXEC | select.KQ_NOTE_EXIT,
            )
            queue.control([watch], 0)
            ready = wait_for(logs, "ready")
            check_listener(proc.pid, ready["port"])
            exercise(logs, int(ready["port"]))
            if proc.poll() is not None:
                raise RuntimeError("server exited before SIGTERM")
            proc.terminate()
            if proc.wait(timeout=3):
                raise RuntimeError("server failed to stop cleanly")
            events = queue.control(None, 1, 0)
            if not events or events[0].fflags != select.KQ_NOTE_EXIT:
                raise RuntimeError("unexpected fork, exec or incomplete process observation")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    stopped = released(logs)
    if int(stopped["closed"]) != 3 or int(stopped["refused"]):
        raise ValueError("unexpected connection counts")
    result = {
        "environment": env,
        "listener": "127.0.0.1",
        "limits": {key: int(ready[key]) for key in ("max", "process_limit", "stream_limit")},
        "viewers_received": 2,
        "viewer_reset": "read_error",
        "received_after_reset": 1,
        "closed": int(stopped["closed"]),
        "kqueue_after_spawn": ["exit"],
        "sigterm_exit_code": proc.returncode,
    }
    if linked is not None:
        result["loaded"] = loaded_libraries(trace.read_text(), binary, proc.pid, linked)
    elif trace.stat().st_size:
        raise ValueError("unexpected server stderr")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--binary", type=Path, required=True)
    args = parser.parse_args()
    if sys.platform != "darwin" or platform.machine() != "arm64":
        parser.error("requires native macOS arm64")
    if not args.binary.is_absolute() or not args.binary.is_file():
        parser.error("--binary must be an absolute path to a file")
    try:
        args.out.mkdir(parents=True)
    except FileExistsError:
        parser.error("output directory already exists")
    with tempfile.TemporaryDirectory(dir=args.out) as tmp:
        logs = Path(tmp).resolve()
        stage = logs / "install"
        stage.mkdir()
        binary = stage / "hakudo"
        shutil.copy2(args.binary, binary)
        metadata = inspect_binary(binary)
        installed = [item.name for item in stage.iterdir()]
        if installed != ["hakudo"]:
            raise ValueError("unexpected files in install directory")
        clean = relay_check(logs, binary)
        traced = relay_check(logs, binary, metadata["linked"])
        binary.unlink()
        stage.rmdir()
    result = {
        "host": {"macos": platform.mac_ver()[0], "arch": platform.machine()},
        "binary": metadata,
        "installed_files": installed,
        "runs": [clean, traced],
        "uninstalled": True,
    }
    (args.out / "result.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()

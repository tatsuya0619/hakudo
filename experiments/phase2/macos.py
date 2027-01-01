"""Read cumulative CPU time, RSS, open file descriptor counts, and host CPU ticks on macOS."""

import ctypes as c
import os
import struct
import sys
import time
from functools import cache

# These definitions match sys/proc_info.h, mach/host_info.h, and mach/machine.h in the macOS SDK.
_PROC_PIDTASKINFO = 4
_PROC_PIDLISTFDS = 1
_TASK = struct.Struct("=6Q12i")
_FD = struct.Struct("=iI")
_HOST_CPU_LOAD_INFO = 3
_IDLE = 2


@cache
def _counters():
    if sys.platform != "darwin":
        raise RuntimeError("live CPU, RSS and FD measurements require macOS")
    lib = c.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
    lib.proc_pidinfo.argtypes = (c.c_int, c.c_int, c.c_uint64, c.c_void_p, c.c_int)
    lib.mach_host_self.restype = c.c_uint32
    lib.host_statistics.argtypes = (c.c_uint32, c.c_int, c.c_void_p, c.POINTER(c.c_uint32))
    return lib, lib.mach_host_self()


def _read(pid, flavor, buf):
    lib, _ = _counters()
    n = lib.proc_pidinfo(pid, flavor, 0, buf, len(buf))
    if n <= 0:
        error = c.get_errno()
        raise OSError(error, f"proc_pidinfo({pid}, {flavor}): {os.strerror(error)}")
    return n


def _task(pid):
    buf = c.create_string_buffer(_TASK.size)
    if _read(pid, _PROC_PIDTASKINFO, buf) != _TASK.size:
        raise RuntimeError("unexpected proc_taskinfo size")
    _, rss, user, system, *_ = _TASK.unpack(buf)
    return user + system, rss


@cache
def calibrate():
    """Check this process before a run to distinguish Mach ticks from nanoseconds."""
    lib, _ = _counters()
    base = (c.c_uint32 * 2)()
    if lib.mach_timebase_info(base) != 0 or not all(base):
        raise RuntimeError("cannot read Mach timebase")
    pid = os.getpid()
    raw0, _ = _task(pid)
    start = time.process_time_ns()
    while time.process_time_ns() - start < 30_000_000:
        sum(range(100_000))
    elapsed = time.process_time_ns() - start
    raw = _task(pid)[0] - raw0
    for num, den in (base, (1, 1)):
        if abs(raw * num / den - elapsed) <= elapsed * 0.02:
            return {
                "mach_timebase": list(base),
                "ns_numer": num,
                "ns_denom": den,
                "raw_delta": raw,
                "process_time_ns": elapsed,
            }
    raise RuntimeError(f"unexpected CPU clock: {raw} units in {elapsed} ns")


def process(pid):
    """Return cumulative user and system time in ns, current RSS in bytes, and the open FD count."""
    if not isinstance(pid, int) or not 0 < pid < 2**31:
        raise ValueError("expected a positive pid_t")
    scale = calibrate()
    cpu, rss = _task(pid)
    cpu_ns = cpu * scale["ns_numer"] // scale["ns_denom"]
    capacity = 2048 * _FD.size
    while True:
        buf = c.create_string_buffer(capacity)
        n = _read(pid, _PROC_PIDLISTFDS, buf)
        if n % _FD.size:
            raise RuntimeError("partial proc_fdinfo")
        if n < capacity:
            return cpu_ns, rss, n // _FD.size
        capacity *= 2


def host():
    """Return host totals for user, system, idle, and nice ticks. Short intervals may show no change."""
    ticks = (c.c_uint32 * 4)()
    count = c.c_uint32(len(ticks))
    lib, host_port = _counters()
    status = lib.host_statistics(host_port, _HOST_CPU_LOAD_INFO, ticks, c.byref(count))
    if status or count.value != len(ticks):
        raise RuntimeError(f"host_statistics: status={status}, count={count.value}")
    return tuple(ticks)


def busy(before, after):
    """Return CPU usage as a percentage of all cores. Each tick counter wraps at 32 bits."""
    if len(before) != 4 or len(after) != 4:
        raise ValueError("expected four CPU states")
    delta = [(b - a) % 2**32 for a, b in zip(before, after)]
    total = sum(delta)
    if not total:
        raise ValueError("CPU counters have not advanced")
    return 100 * (total - delta[_IDLE]) / total

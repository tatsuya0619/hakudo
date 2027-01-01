# Phase 1 microbenchmarks

[Research summary](../research/index.md) · [Prototype behavior](../research/blood.md) · [All 20 lock trials](phase-1-locks.csv)

**Sharing the payload eliminated allocations for copies in this prototype. Contention for the same lock increased elapsed time.** Hakudo did not exist yet, so we could not determine the effect on RSS per connection or relay latency. [MediaMTX also shares outgoing data](../research/mediamtx.md), so the copy strategy below cannot stand in for MediaMTX.

## Reproduction conditions

- We ran the tests on 2026-12-29 on a Mac mini with an Apple M4 Pro, 14 logical CPUs, 64 GiB of memory, and macOS 27.3.1 arm64. Just before the tests, `uptime` reported load averages of 1.65 / 1.61 / 1.59. No other builds or load tests ran at the same time. We left CPU affinity and frequency unconstrained.
- We used Blood 0.0.26 (`#26b18274`, store `#33f2e756`), `--frozen build --release`, `BLOOD_THREADS=2`, and Python 3.14.6. Run `python3 experiments/phase1/verify.py` from the repository root. The [script](../../experiments/phase1/verify.py) stops on abnormal termination, a timeout, or an output mismatch. The reported runs had no failures or retries.

## Distributing a 1,200 B payload to 1,000 entries

In [counters.blood](../../experiments/phase1/counters.blood), [std.perf](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/std/perf.blood#L1-L24) measures changes in cumulative counters on the executing thread. We ran the test 5 times, each in a fresh process. All 5 runs produced the same values.

| Method | Heap allocations | Cumulative bytes allocated (B) | Buffer copies | Total payload capacity referenced by the outputs (B) |
| --- | ---: | ---: | ---: | ---: |
| Copy the payload with `clone` | 1,000 | 1,544,000 | 1,000 | 1,200,000 |
| Copy the reference with `share` | 0 | 0 | 0 | 1,200 |

Before measurement, we prepared the input and the shared source, then reserved space in the output vector. We measured the extra allocations and copies needed to hold 1,000 entries at once. We verified the contents of the copies, each shared payload's length, and the return of the reference count from 1,001 to 1. We measured capacity with [Bytes.cap()](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/std/bytes.blood#L79-L88) and counted each distinct payload once. The total excludes the output vector, references, bookkeeping, and sockets. The count of 1,000 refers to in-memory items. It does not measure connections.

## Reusing a single payload slot

In each of 1,000 iterations, the test created 1 reference and the reader released it immediately. The measurement includes the initial allocation. All 5 runs produced the same result.

| Method | Heap allocations | Cumulative bytes allocated (B) | Buffer copies | Spare payload capacity retained at the end (B) |
| --- | ---: | ---: | ---: | ---: |
| Allocate on every iteration | 2,000 | 1,248,000 | 0 | 0 |
| Reclaim with `try_unwrap` | 1,001 | 41,208 | 0 | 1,200 |

Even when the test reuses the payload, `Shared.new` allocates bookkeeping data on each iteration. We did not test mixed payload sizes or cases where slow readers prevented reclamation. These results do not justify any particular pool size. Cumulative allocation tells us neither how much memory was in use at once nor the RSS. Copy counts exclude work inside the OS and operations outside the counters' scope.

## Contention for the same lock across 2 threads

[locks.blood](../../experiments/phase1/locks.blood) checks that the executing threads have distinct IDs before starting. Each thread performed 500,000 increments under a `CachePadded<Mutex<u64>>`, for 1,000,000 increments in total. A monotonic clock measured the time from just before the start signal until the last thread finished. We checked that the counters reached 500,000 each with separate locks and 1,000,000 and 0 with a shared lock. After 1 warm-up per condition, we ran each condition 10 times in separate processes, reversing the order for each pair.

| Lock | Median elapsed time in ms (min to max) | Voluntary context switches | Involuntary context switches |
| --- | ---: | ---: | ---: |
| One per thread | 2.349 (2.281 to 2.584) | 0 (0 to 0) | 14 (12 to 16) |
| Shared | 15.910 (15.030 to 16.213) | 0 (0 to 0) | 15.5 (13 to 20) |

The switch counts also show the median and range. We read `RUSAGE_CHILDREN` with [resource.getrusage](https://docs.python.org/3/library/resource.html#resource.getrusage) before and after each launch and took the difference for the whole process. The counts include startup, shutdown, and idle pool threads. The ranges overlap. Dividing the elapsed time difference by the switch count cannot give the cost of a single context switch.

For diagnostics, we made a separate copy, changed only `STEPS` to 250,000,000, and built it with `--release --symbols`. We used `sample <PID> 1 2` on macOS to sample each process for 1 second at 2 ms intervals. With a shared lock, we saw waits and wakeups in `increment` through [mutex_lock_slow_inner](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/std/sync/mutex.blood#L254-L310) and [mutex_unlock_slow](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/std/sync/mutex.blood#L370-L398). We did not see this path in the samples with separate locks. The table excludes the diagnostic runs.

The test deliberately makes threads contend for the same lock during short operations. Elapsed time includes cache contention and signaling. We have yet to determine how often this happens during real relay traffic, how long a context switch alone takes, or how adding cores affects performance. In [Phase 4](../phases/04-optimization.md), we will compare wait time and CPU time under real load with p99 latency, missing packets, and disconnects for normal viewers.

# Can Blood share a receive buffer?

[Research summary](index.md) · [Toolchain and distribution](distribution.md) · [Measurements](../benchmarks/phase-1.md)

**Yes, within the scope of this prototype.** We sent the same received data to a second peer while preserving a slow peer's write offset. We reclaimed the original buffer after releasing the last shared reference. The peer whose TCP writes had stalled also received the correct bytes once writes resumed.

## Reproduction steps

We used Blood 0.0.26 and Python 3.14.6 on a Mac mini with an M4 Pro running macOS 27.3.1 arm64. The [package](../../experiments/phase1/package.blood) specifies the version and the [lock file](../../experiments/phase1/package.lock) lists no external dependencies. The application declares no custom foreign functions. Run the following command at the repository root.

```sh
python3 experiments/phase1/verify.py
```

The [verification script](../../experiments/phase1/verify.py) checks versions, runs check, lint, and native tests with `--frozen`, builds in release mode, tests sharing between processes, runs 5 functional checks, and [compares locks](../benchmarks/phase-1.md), in that order. It needs an ephemeral loopback port, a writable temporary directory, and the OS copy of `/bin/cat`. The FFmpeg and MediaMTX experiments have a [separate procedure](relay-observation.md).

Run individual tests in `experiments/phase1`. All 7 standard native tests passed and lint reported 0 issues. All 7 tests also passed with each of the following settings.

```sh
(
  set -e
  cd experiments/phase1
  unset BLOOD_TOOLCHAIN BLOOD_STD_STORE BLOOD_CPU BLOOD_CC MACOSX_DEPLOYMENT_TARGET
  export BLOOD_THREADS=2 BLOOD_NO_VERDICT_CACHE=1
  for flag in --release --guard --asan --tsan --ubsan; do
    blood --frozen test --engine native --timeout 15 "$flag"
  done
)
```

## Pausing and resuming TCP writes

[fanout.blood](../../experiments/phase1/fanout.blood) creates 1 publisher connection and 2 viewer connections using real TCP sockets in the same process.

1. Use `recv_upto` to read a predictable sequence of 1,200 B from the publisher into `Bytes`. Transfer ownership with `Shared.new(move input)`. Use the original reference for the normal viewer and pass another reference to the stalled viewer with `share()`.
2. Stop reads on one connection. Repeatedly send the same payload in nonblocking mode until the write returns `WouldBlock`. Fail the test if this takes more than 16,384 attempts. Save the total number of bytes the OS accepted.
3. Before reading from the stalled connection, check the 4 B `$` header and payload on the normal connection. Test a write starting at the beginning, then send prefixes of 2, 4, and 17 B before writing the remainder. This deliberately sets resume points inside the header, at its end, and inside the payload. The test does not determine whether the OS returned a short write on its own.
4. Register for `Writable` on the stalled connection and start reading slowly. Read up to 1,024 B at a time. After each read, receive and verify 4 blocks (4,816 B) on the normal connection. After reading at least 4,096 B on the slow connection, use `Poll.wait` to check for an event with the same token. Verify that writes progress and then reach `WouldBlock` again. Run this cycle twice in total.
5. Drain the slow connection and wait for a writable event. Calculate each resume offset as the total bytes sent modulo 1,204. At a block boundary, send 1 more block. Check the channel and payload of every block.
6. Release the stalled viewer's reference. Reclaim the original buffer with `try_unwrap` and compare it with the input. In a separate local copy, we changed the expected channel after resumption from 2 to 3. Only that one test failed in both standard and release builds.

In the [Net send API](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/std/sys/net.blood#L87-L103), if `send` fails after a partial write, the caller cannot tell how much it sent. To track the write offset, use `send_vectored2` while any header bytes remain and `send_from` for the payload alone. Advance by the [number of bytes accepted](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/std/sys/net.blood#L824-L897). The [macOS implementation](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/std/os/net.blood#L1204-L1255) can pass references to 2 memory regions. The normal connection's `buffer_copies` counter increased by 0 during this send. The counter excludes work in the kernel.

The release build passed this sequence 25 times in a row, each in a separate process. The prototype tests stalls, slow reads, and resumption in sequence. It also uses blocking reads to verify reception. We control the ratio of bytes read on the two connections without fixing a data rate over time. The media consists of arbitrary bytes. [ADR 0003](../decisions/0003-concurrency-model.md) and [ADR 0004](../decisions/0004-buffer-management.md) leave two questions for testing. Can the loop stay fair while also handling real RTSP control messages? Can we bound memory when different packets accumulate?

## Asynchronous I/O and concurrency

We ran the following checks in [runtime.blood](../../experiments/phase1/runtime.blood) and [main.blood](../../experiments/phase1/main.blood).

| Test | Observation | Outside the test scope |
| --- | --- | --- |
| UDP and [Poll](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/std/sys/poll.blood#L1-L20) | The nonblocking receiver had no pending event. After sending 5 B, we verified the readable event, token, and contents. | Port negotiation, reordering, loss recovery, IPv6, and Linux epoll |
| [PoolTasks](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/std/tasks.blood#L1-L18) | We waited for a notification from the child task before joining it. The child's thread ID differed from the parent's. | We could not establish that each `fork` gets a dedicated OS thread. In some runs with an immediate join, both tasks ran on the same thread. |
| [Channel with capacity 1](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/std/sync/channel.blood#L2499-L2516) | The second `try_send` returned the reference with `Full`. We released the returned reference. While an item was still pending, `try_unwrap` failed. We recovered the buffer after [close_drain](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/std/sync/channel.blood#L2588-L2603) released the remaining reference. | Races between disconnects and sends, cancellation, and multiple streams |
| [Child process](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/std/sys/process/capture.blood#L591-L660) | We used `spawn_io` to start `/bin/cat` and `try_wait` to confirm it was running. We wrote to the pipe, closed the input, and used `wait_within` to verify exit code 0 and the output. | Partial restarts, socket handoff, and high-volume IPC |
| [Shared mapping](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/std/sys/shared_rw_map.blood#L1-L24) | We verified a 4 B value through read-only and writable mappings of the same file. A Python parent then wrote 41, a Blood child updated it to 42, and the parent confirmed the change after the child exited. | Concurrent updates, video transfer, and cleanup after failure. The mapping did not provide a regular slice. Multiword updates lack atomicity. |

Borrow through [Shared](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/std/sync/shared.blood#L125-L191) with `with` only for the duration of the call. Use `strong_count` for observation only. Transfer ownership to `try_unwrap` and use its result to decide whether the buffer can be reused. These results provide no evidence that another process can use the same reference.

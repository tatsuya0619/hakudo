# Repeat the Phase 5 stability tests

[Test conditions](../decisions/0008-phase-5-scope.md#phase-5-test-conditions) · [Development environment](../development.md) · [Test runner](../../experiments/phase5/stability.py)

## Before you start

Run the publisher, Hakudo, and viewers on the same Apple Silicon Mac. Use only `127.0.0.1` for sending and receiving. Avoid concurrent load tests and builds. Allow about 2 hours 50 minutes for the full suite and account for power use and heat. Check `ulimit -n`. The server and load generator each need a file descriptor (FD) limit of at least 1,064.

For current builds, open the [Nix development shell](../development.md#set-up-the-development-environment-with-nix) from the repository root. These 4 tests run without MediaMTX. Repeat the comparison separately. Run where `sysctl` and `libproc` can read the host's CPU information and test process resource use. Choose a new output directory for each run. Never append to existing results.

```sh
BLOOD_THREADS=2 ./scripts/build &&
  work=$(mktemp -d) &&
  python3 -Bu experiments/phase5/stability.py "$work/smoke" --short &&
  caffeinate -i python3 -Bu experiments/phase5/stability.py "$work/main"
```

Use `--short` to check connections, playback, and recording. To run a single workload, use a flag such as `--modes churn`. A short, incomplete, or skipped test cannot establish a pass for the whole suite. Each test starts a fresh Hakudo process with default settings. At the end, it checks resource release and republishes on the same process. Keep the files from any interrupted test and retry in a separate directory.

### Changes after pilot runs

The first attempt stopped before publishing because `sysctl` could not read the CPU name. We then ran a short test with 1,000 viewers where we could read the host data. Churn and stalled reads both missed the last load generator CPU sample. Sampling occurred after sending and receiving ended and the process exited. We moved the last sample 20 ms earlier before the full tests. Pilot runs did not count toward the verdict.

For planned disconnects, the analysis distinguishes data handed to the OS send buffer from data actually received. It also distinguishes FD sampling time from log read time during cleanup and defines a separate starting point for CPU observations during recovery. Changes in `35618d3` affected only the [analysis](../../experiments/phase5/evidence.py) and [its tests](../../experiments/phase5/test_reduction.py). The server, input, load generator, sampling, and decision thresholds stayed fixed for the full tests.

We reran the short version of all 4 conditions after the full tests. The server and load generator hashes matched the full runs. No samples were missing. All 4 verdicts were inconclusive because the runs were short. The current CLI labels these results `inconclusive short run`. The overall exit code was 2.

## Input and delivery

- Verify the normalized hash of the [Phase 2 input](phase-2-method.md). Loop the 24-second video. Start RTP sequence numbers at 64,000 and the timestamp at `0xfff00000`. Advance the 90 kHz timestamp by 3,000 per frame. Keep sequence numbers continuous across loops. The timestamp wraps once after about 11.7 seconds. The next wrap falls after the test.
- The [sender](../../experiments/phase5/timeline.go) computes scheduled times relative to the start and sends a whole frame in 1 `Write`. It records the time just before writing each frame using the same Go monotonic clock as the receivers. Latency ends when the receiver finishes reading the interleaved RTP block from TCP. It excludes verification and decoding.
- The [receiver](../../experiments/phase5/watch.go) accounts for wraparound when finding the frame number and position in the frame. It checks the SSRC from SETUP, the timestamp, the sequence number, and all remaining bytes against the expected input. Each viewer tracks packet presence with 1 bit per packet. A duplicate neither increases the received count nor offsets a missing packet. Viewers reading continuously send an RTCP RR every 20 seconds.
- For steady streaming, warm up for 5 minutes and measure for 120 minutes. Group all RTP packets for normal viewers into 5-minute windows by the scheduled send time of their frame. Compute the 99th percentile (p99) across packets in each window. Do not average viewer percentiles. Save warm-up results separately. Compare all RSS samples in the first and last 15 minutes of measurement.
- For churn, keep 950 viewers connected. The other 50 finish reading the preceding frame, close their connections, and reconnect on schedule. Repeat 180 times at 10-second intervals starting at 5 seconds. For each PLAY response, use send records to find the first IDR whose transmission began after the response. Require all RTP packets from that IDR to the next planned departure. Count missing packets even if the viewer missed the entire first IDR.
- Run slow and stalled reads separately. Starting at 5 seconds, repeat 10 times per test at 30-second intervals. Once 50 viewers receive the preceding frame, either limit them to about 32 KiB/s or stop their reads for 16 seconds. Slow readers wait after each RTP block according to its size including headers. Wait 100 ms from the later of read resumption and confirmation of disconnection, such as EOF. Reconnect once. For the delivery rate, count the RTP packets sent after the preceding frame and before resumption. Divide the number of those packets received by that count. Include any read from the original socket after resumption. Track bytes actually read during the restriction separately.

## How to assess recovery

- Rotate the viewers used for decoding. Pick 1 per churn round and 5 per slow or stalled round. Measure from the start of reconnection until [FFmpeg decodes](../../experiments/phase5/decoder.go) the first complete IDR during reception and produces the frame's SHA-256. Reconstruct H.264 from the viewer's SDP and RTP. Compare the frame against the matching result from a direct decode of all 720 frames in advance. This test excludes player display time and audio synchronization.
- Before sending, issue PLAY and TEARDOWN once on 1 extra connection. Retain its Session only in memory. Exclude it from the viewer load. After sending ends, wait for `idle` in the log and for the load generator to exit. Observe for 60 more seconds. Republish with different sequence numbers and timestamps and verify delivery starting at the first IDR. Check that GET_PARAMETER with the previous Session returns 454.
- Match acceptance tokens, source ports, and connection order in the [server log](../relay.md) against load generator records. Count planned disconnects, queue limit violations for restricted viewers, and unexpected closures of normal viewers separately. After removing the load, compare connections, references, bodies, pending sends, reservations, and FD counts with startup values. If RSS stays high after release, report it alongside the reservations.

## Measurement validity

Apply the following checks in line with the [Phase 4 quality criteria](phase-4-method.md#evaluate-delivery-quality-and-load). If the measurements are unreliable, mark the affected verdict inconclusive and retain the records.

- Require 0 missed deliveries, duplicates, reordered packets, unintended disconnections, and send failures in the normal group. Each window's p99 must be within 1/30 second. Use the rank obtained by multiplying the count by 0.99 and rounding up. Round displayed values up to the next µs, grouping values above 100 ms in one bucket. For the threshold, use the count above 33,333,333 ns before rounding. The increase in median RSS must be at most 2 MiB.
- Investigate measurement interference if send lag reaches 1 frame period, average host CPU across all cores reaches 80%, load generator CPU reaches 1,400%, or the sample interval exceeds 250 ms. During recovery, also check average host use in each 1-second interval over about 4 seconds. Start at the last sample at or before the first reconnection in each round. Verify that all PLAY responses and all selected viewers' completed decodes fall inside that observation window. An overall average cannot rule out brief or localized saturation.
- Record [macOS counters](../../experiments/phase2/macos.py) about every 100 ms. Synchronize the planned start of transmission with a pipe notification before the test, then sample using the monotonic clock. Transmission and resource sampling durations must agree within 50 ms. Allow at most 100 ms of deviation from the plan and require at least 75% of the expected samples. FD and connection log reads occur at slightly different times. The samples exclude peaks between reads and kernel socket memory.

## Aggregate and reassess the results

```sh
python3 -B experiments/phase5/evidence.py "$work/main" "$work/results"
python3 -B experiments/phase5/criteria.py "$work/results"
```

The [raw record analysis](../../experiments/phase5/evidence.py) cross-checks the input, per-connection delivery counts and close logs, send times, and macOS samples. The [verdict script](../../experiments/phase5/criteria.py) uses only the Python standard library. Omit the argument to use the summaries in the repository. Exit code 0 means all conditions passed. Code 1 means a valid test missed its target. Code 2 means a short run, missing test, or measurement quality issue left the result inconclusive. Corrupt records raise an exception.

| File | Units and interpretation |
| --- | --- |
| `results.json` | Environment and file SHA-256 hashes, input counts per second, reference frames for decoding, and summaries of delivery, close reasons, reservations, and cleanup for each test. The `regular` and `source` fields include warm-up. The `rss_first` and `rss_last` fields exclude it. |
| `windows.csv` | 1 row per window. The first `steady` row covers warm-up. Normal viewers missed `input` × number of normal viewers − `received` packets. If `over_frame` × 100 is at most `received`, p99 is on time. Units are µs for `p99_us`, ns for `_ns` fields, and B for RSS. |
| `rejoins.csv` | 1 row per round of reconnections. The delivery rate for the preceding restriction is `pause_received / pause_input`. For a planned departure, `delay_min_ns` and `delay_max_ns` measure delay relative to the schedule. For slow and stalled reads, they measure the wait from the later of resumption and confirmed disconnection. The `required` and `missing` fields cover packets after reconnection. |
| `pictures.csv` | 1 row per selected viewer per round. The send time identifies the expected input frame (`required_idr`). The decoded frame is `decoded_idr`. Match frames by frame number modulo 720. |

The recovery criterion is `elapsed_ns`, the time from starting reconnection to completing the decode, with a limit of 3 seconds. The part spent waiting for transmission of the input IDR to start is `idr_wait_ns`. A separate measure, `interruption_ns`, starts at closure of the previous connection for churn or at the start of restricted reads for slow and stalled viewers. In the latter cases it includes the 16-second restriction, detection of disconnection, and the wait before reconnection. We did not measure how long the displayed picture actually froze.

Take the last CPU sample 20 ms before the scheduled end so the load generator is still running. For RSS, FDs, and connection counts in a window, use samples from its start up to but excluding the final CPU sample. Select RSS values for the first and last 15 minutes by actual sample time. The Go process that sends and receives traffic reports `load_pct` without its FFmpeg children. Host-wide `host_pct` includes them. Reconstruct connection counts from acceptance and close logs. Check references, bodies, and pending items at `idle` and `stopped`. Check reservations at startup, cleanup, and shutdown, plus their peak.

The `restored_ns` interval starts once all viewers have finished and the scheduled sending period has elapsed. It ends at the first observation of `idle`, 0 connections, and the initial FD count together. The script reads the log right after sampling FDs. It waits until both indicate recovery in the same sample and checks that the state persists. It also checks sampling intervals during the return to idle. The exact release time between samples is unknown. The first `idle` event's `accepted` count includes the publisher and the extra setup connection. The count at `stopped` also includes the 2 connections used for republishing. Leave video, individual ports, per-frame send times, and test logs in the working directory. Keep summaries and hashes of the raw records in the repository.

With planned disconnections during slow or stalled reads, the last packets the server passed to the OS may never reach the viewer. Record the difference as `unread_on_pause`, separately from normal group send failures. Check each viewer for missing packets in the required intervals before restriction and after reconnection.

## Repeat the RSS check after removing load

After steady streaming, RSS remained above its startup level even after the relay released its reservations. Run a separate test to see whether usage keeps rising as all viewers reconnect to the same process. This is independent of the verdicts for the 4 tests above.

```sh
caffeinate -i python3 -Bu experiments/phase5/reuse.py "$work/reuse"
```

The [repeated test](../../experiments/phase5/reuse.py) runs 10 cycles on the same server without restarting it. Each cycle starts a new publisher and 1,000 viewers, streams for the same 68 seconds as the short steady test, then disconnects everyone. Sample the server's RSS and FD count immediately after reading `idle` and again 5 seconds later. Check send and receive counts, close reasons, idle reservations after each cycle, and cleanup at shutdown. The script records each cycle in `reuse.json`.

## Generate the chart

Plot p99 and the slowest RTP packet in each window using the steady test summary.

```sh
python3 -B experiments/phase5/latency.py "$work/results" > "$work/latency.svg"
```

## Repeat the comparison with the same build

Check [playback and reconnection with FFplay, plus delivery to as many as 100 viewers](../development.md#check-real-clients-and-the-load-generator-on-a-mac-mini). For the [comparison with short trials](phase-5-comparison.md), use `main` from the [Phase 4 procedure](phase-4-method.md#rerun-the-tests-on-a-mac) to reproduce the [ADR 0007](../decisions/0007-performance-targets.md) verdict. Allow 4 seconds of warm-up and 20 seconds of measurement per trial. Run 5 sets of 44 conditions in varying order for a total of 220 trials. This takes about 1 hour 37 minutes on the development machine. Run it separately from the stability tests above.

Set `mtx` to the absolute path of the MediaMTX v1.23.0 executable verified with the [official binary checks](phase-2-method.md#rerun-the-tests-on-a-mac).

```sh
caffeinate -i python3 -Bu experiments/phase4/measure.py "$work/compare" \
    --suite main --mediamtx "$mtx"
python3 -B experiments/phase4/results.py "$work/comparison" --export "$work/compare"
python3 -B experiments/phase4/results.py "$work/comparison"
```

The `normal` workload covers 1, 10, 100, 250, 500, and 1,000 viewers. Both `slow` and `stop` restrict 50 of 1,000 viewers. Compare the main send queue limits (128 entries for Hakudo, 64 for MediaMTX) with 512 entries for both. With `reconnect`, 1 of 100 viewers reconnects. The 4 configurations are `cut` for default Hakudo, `resume` for `--resync 1`, and `mtx1` and `mtx2` for MediaMTX with parallelism 1 and 2. Evaluate normal streaming, mixed delivery and disconnections, and decoding separately.

### Drops during comparison warm-up

During the initial comparison, MediaMTX reported drops for normal viewers during warm-up. The [analysis](../../experiments/phase4/sessions.py) includes warm-up warnings in `ReportedDrops`. The `delivered` function in the [verdict code](../../experiments/phase4/results.py) checks this field. Even if all packets arrive during the 20 seconds of measurement, any reported drops for normal viewers during the trial make the 1,000-viewer ratio against that configuration inconclusive. Also show differences at viewer counts where both servers delivered correctly.

As in the [Phase 4 rerun](phase-4-method.md#initial-runs-and-rerun), keep the original run and repeat `--suite main` with only the output directory changed. Repeat all 44 conditions × 5 rounds and present the 2 sets separately. Avoid replacing individual failed trials or pooling the 2 sets for a verdict. If drops or measurement issues recur, leave the affected verdict inconclusive.

If raw records are available, check the server's warning count and total drops with the following command. The [warning analysis](../../experiments/phase5/drops.py) uses each trial's `sessions.json` to match Session and source port in the log to viewer groups. Exclude slow and stalled viewers and check the normal group's total against `ReportedDrops`. The output omits Session values and ports.

```sh
python3 -B experiments/phase5/drops.py "$work/compare"
```

Server logs give times to the second. Sum N in `discarding N frames`. This count cannot establish the number of video frames lost or seconds of missing playback. All viewers in the initial `04-mtx2-1000-normal` trial were in the normal group, so you can also use the following command.

```sh
awk '/reader is too slow, discarding/ {
  notices[$2]++
  drops[$2] += $(NF-1)
}
END {for (t in notices) print t, notices[t], drops[t]}' \
  "$work/compare/04-mtx2-1000-normal/server.log" | sort
```

### Inspect system calls and CPU time separately

After the main measurements, start each server configuration once using the [Phase 4 method](phase-4-method.md#reproduce-the-optimization-tests-and-profiles). Set `input` to the raw records directory created by `measure.py`. If you repeated the measurements, use the repeat run. Use `sample` for 6 seconds during streaming. Run `vmmap` after the 20-second measurement. Exclude these 4 trials from the main medians.

```sh
(
  set -eu
  input="$work/compare"
  for s in mtx1 cut resume mtx2
  do
    case "$s" in
      mtx*) binary="$mtx" ;;
      *) binary=server/hakudo ;;
    esac
    python3 -Bu experiments/phase4/diagnose.py "$input" "$binary" "$work/profile-$s" --server "$s"
  done
)
```

Check `binary_sha256` in each `profile.json` against `metadata.json` in `input`. You can [recompute the saved comparisons](../development.md#compare-with-mediamtx) without repeating profiling or load tests.

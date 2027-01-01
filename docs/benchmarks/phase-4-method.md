# Reproduce the Phase 4 comparison

[Comparison results](phase-4.md) · [Additional tests of packet spacing within a frame](phase-4-pacing.md) · [Evaluation criteria](../decisions/0007-performance-targets.md) · [Phase 2 procedure](phase-2-method.md) · [Experiment code](../../experiments/phase4/)

In this report, myaku refers to [Hakudo before the rename](../decisions/0011-hakudo.md#historical-test-records).

## Recompute the saved results

Run these commands from the repository root. You can check trial order, data received, disconnects by cause, latency distributions, and verdicts without starting a server.

```sh
set -e
for suite in batch input initial main buffer
do
    python3 -B experiments/phase4/results.py "docs/benchmarks/phase-4/$suite"
done
python3 -B experiments/phase4/recovery_report.py docs/benchmarks/phase-4/recovery
python3 -B experiments/phase4/recovery_report.py docs/benchmarks/phase-4/late
python3 -B experiments/phase4/ranges.py docs/benchmarks/phase-4
python3 -B experiments/phase4/pacing_report.py docs/benchmarks/phase-4/pacing
python3 -B experiments/phase4/pacing_report.py docs/benchmarks/phase-4/pacing-500
```

In `runs.csv`, 1 row represents 1 trial. For each `case` and `rep`, `viewers.csv` separates normal viewers (`Regular`) from viewers subject to the test action (`Affected`). In `recovery` and `late`, each record represents 1 viewer whose decoding we checked. We do not commit raw source ports, socket data, individual packet timestamps, or video.

## Rerun the tests on a Mac

Set up the [development environment](../development.md) and download the [official MediaMTX v1.23.0 binary](phase-2-method.md#rerun-the-tests-on-a-mac). Set `mtx` to the path of that executable. Check that `ulimit -n` is at least 1,064. Wait for CPU-intensive work and other streaming tests to finish. Run the tests in order, specifying a directory that does not yet exist for each test.

```sh
set -eu
./scripts/check
mtx=/path/to/mediamtx
out=$(mktemp -d)
echo "$out"
for suite in main buffer
do
    caffeinate -i python3 -B experiments/phase4/measure.py "$out/$suite" \
        --suite "$suite" --mediamtx "$mtx"
    python3 -B experiments/phase4/results.py "$out/results/$suite" --export "$out/$suite"
done
caffeinate -i python3 -uB experiments/phase4/recovery.py "$out/main" "$out/decode" \
    --mediamtx "$mtx" > "$out/decoder.log" 2>&1
python3 -B experiments/phase4/recovery_report.py "$out/results/recovery" --export "$out/decode"
caffeinate -i python3 -uB experiments/phase4/recovery.py "$out/main" "$out/late" \
    --mediamtx "$mtx" --modes stop --resume-after 20.5 > "$out/late.log" 2>&1
python3 -B experiments/phase4/recovery_report.py "$out/results/late" --export "$out/late"
python3 -B experiments/phase4/socket_report.py "$out/buffer" "$out/late" "$out/results/sockets.csv"
python3 -B experiments/phase4/gap.py "$out/main" "$out/gap"
```

The `--suite smoke` option runs each of 4 normal streaming conditions once with 100 viewers. For a short decoding test alone, pass `--servers resume --modes stop --rounds 1` to `recovery.py`. Exclude short tests from formal comparisons.

The [launch code](../../experiments/phase4/measure.py) requires the same MediaMTX and normalized RTP hashes as in [Phase 2](phase-2.json). Each test records the OS, versions, input, SHA-256 hashes of the executables, load generator, and measurement code, and run conditions in `metadata.json`. Run `--export` with the same code revision you used for measurement.

During Phase 4, Go sometimes embedded the build's Git revision. The [load generator build](../../experiments/phase2/run.py) now uses `-trimpath -buildvcs=false` to avoid differences caused by local paths or Git metadata. Use the same executable across the trials you compare. When comparing different tests, also verify the source hashes.

## Common test conditions

We ran the tests on 2026-12-30 JST on a Mac mini with an Apple M4 Pro, 14 cores, 64 GiB, and macOS 27.3.1 arm64. We used a Blood 0.0.26 release build, Go 1.27.4, Python 3.14.6, and FFmpeg 9.0.2. We left power management and CPU affinity unconstrained. The [main run record](phase-4/main/metadata.json) includes the initial load and clock calibration results.

- The relay ran on `127.0.0.1` with 1 publisher, 1 path, and RTSP/TCP. The H.264 input was 720p at 30 fps, with a target of 2 Mbit/s and a GOP of 60 frames. We reused 720 frames and 5,485 RTP packets captured from FFmpeg's `testsrc2`. Both sequence numbers and timestamps wrapped. On receipt, we verified the negotiated SSRC and compared the other bytes with the input.
- Start a fresh server for each trial. The [Phase 2 load generator](../../experiments/phase2/main.go) uses `GOMAXPROCS=14`. After all viewers connect, exclude the first 4 seconds and measure for 20 seconds. Continue receiving for only 2 seconds after sending ends. The expected volume per viewer is 4,528 packets totaling 5,091,333 B including RTP headers. The count excludes the 4 B TCP interleaving header and RTCP. We neither replay publisher RTCP nor send viewer RRs. Viewers skip server RTCP and record its block count and maximum length.
- Run 5 rounds in the [listed order](../../experiments/phase4/cases.py), reversing the full order in even rounds. Report the median and range of trial values for each condition. For the delivery rate of slow and stopped viewers only, divide total packets received by total expected across all 5 trials. Sum disconnects and missing packets.

| Label | Server | Settings |
| --- | --- | --- |
| `mtx1`, `mtx2` | MediaMTX | `GOMAXPROCS=1` or `2`, `writeQueueSize=64`, `writeTimeout=10s` |
| `cut` | myaku | Default. Close the connection if the queue cannot stay within 128 entries, 128 KiB, and 250 ms |
| `resume` | Same myaku | Add only `--resync 1`. [Drop unsent frames and resume at an IDR](../relay.md#experimental-recovery-for-slow-viewers) |
| `snd64`, `snd256` | myaku in supplementary tests | Add `--send-buffer 65536` or `262144` to `--resync 1` |

The [main suite](phase-4/main/runs.csv) used 4 settings in the order `mtx1 → cut → resume → mtx2`. Each had 11 conditions, for 220 trials in total. We tested normal streaming to 1, 10, 100, 250, 500, and 1,000 viewers, slow and stopped reads, slow and stopped reads with a queue of 512, and a planned reconnect with 100 viewers. For queues of 512, we changed only the entry limit on both servers. The byte and age limits in myaku stayed the same. Even with the same entry count, the queue units, byte limits, timeouts, and drop policies differ.

In the main suite, the publisher sends 1 frame in 1 write. The [additional pacing tests](phase-4-pacing.md#how-we-varied-the-publishers-writes) also measured the same video with separate writes for each packet. We added `mode` to the key identifying a trial and saved direct tests that bypass the server in `direct.csv`. They have [separate reproduction steps](phase-4-pacing.md#verify-the-results-locally).

### Initial runs and rerun

We kept [all initial trials](phase-4/initial/runs.csv). In round 4 of `resume-100-normal`, the largest delay between the scheduled send time and the start of a write was 117.607 ms. The longest write took 0.289 ms, average host CPU usage was 9.0%, and the longest resource sampling interval was 168.860 ms. All 452,800 packets reached the 100 viewers. The send delay reached at least 1 frame interval, so the initial result for the mode that keeps connections open was inconclusive. These records alone cannot establish the cause of the delay.

We also saved the initial [viewer records](phase-4/initial/viewers.csv) without replacing individual trials. We reran all 44 conditions for 5 rounds with the same settings, servers, load generator code, and input checks. We use the rerun, `main`, for the verdicts and keep the initial results separate. To collect another full set equivalent to the initial suite, follow the steps above with `--suite main` and a different output directory.

### Supplementary send buffer tests

The [supplementary send buffer tests](phase-4/buffer/runs.csv) covered slow and stopped reads in the order `mtx1 → resume → snd64 → snd256 → mtx2` and its reverse, for 50 trials in total. We added these tests after preliminary runs showed that OS buffer settings changed how much data restricted viewers received. They do not affect the main verdicts.

The [log summary](phase-4/sockets.csv) covers myaku configurations that keep connections open in these tests and the additional tests with a later resumption of reads. `min_snd` and `max_snd` give the range of `SO_SNDBUF` at connection acceptance, including the publisher. `resumed_connections` counts connections for which the server finished handing a recovery IDR to the OS. `resumes` counts all such events. Neither measure establishes that buffer capacity stayed the same after connection or that viewers decoded the video.

## Evaluate delivery quality and load

1. Use the same [clocks and counters at both ends](phase-2-method.md#metric-definitions) as in Phase 2. Latency starts just before the publisher writes a frame and ends when the viewer finishes reading the RTP block. It includes OS time and scheduling delays at both ends. For each trial, compute p50, p95, and p99 across all RTP packets received by normal viewers. `MinOnTime` is the lowest fraction any viewer received within 1/30 second. `MaxMissing` is the most packets missed by any 1 viewer. Throughput is the normal group's bytes received before drain × 8 divided by the actual measurement time in seconds.
2. Divide the increase in process user and system CPU time by wall-clock time. Usage of 100% represents 1 core. Sample RSS about every 100 ms. Record the maximum as `peak` and the median as `rss`. These values omit instantaneous peaks between samples and kernel socket memory. For the increase per viewer, subtract median `rss` at 1 viewer from median `rss` at 1,000 viewers and divide by 999. Also compute the increase for each pair using the difference between 1,000 and 1 viewer within the same round.
3. Apply the [Phase 2 criteria](phase-2-method.md#resource-usage-and-trial-validity) to measurement window differences and sample counts. A trial cannot pass if the maximum send delay reaches 1 frame interval, average CPU usage across all cores reaches 80%, a sampling interval exceeds 250 ms, or load generator CPU usage reaches 1,400%. These checks alone cannot rule out saturation of an individual thread.
4. Before applying [ADR 0007](../decisions/0007-performance-targets.md), check that normal viewers received at least 99.9% of expected bytes before drain. Require no missing, duplicate, or out-of-order packets, disconnects, or send failures in that group. Assess the numerical targets and stretch goal separately for the primary condition. For the stretch goal, we counted a difference as clear only if myaku had lower medians on all 4 metrics and its maximum for each metric was below the other server's minimum. We did not test for statistical significance.

### Slow and stopped reads and disconnect counts

For 50 of 1,000 viewers, limit reads to about 32 KiB/s or stop reads after the last warm-up frame arrives. Keep the restriction until 20 seconds into the stream. Apply the normal criteria to the other 950 viewers. For restricted viewers, keep dropped packets and packets scheduled after a disconnect in the denominator. Do not reconnect in the main suite.

The [session matching code](../../experiments/phase4/sessions.py) links viewer source ports to server records. For MediaMTX, it uses session IDs. It stops if a match is ambiguous. Viewer `Cuts` and server `Timeouts` can occur on the same connection, so keep them separate. For myaku, count `queue_timeout` under `Timeouts` and other unexpected terminations under `OtherFailures`. Also check sent counts for normal viewers. The `ReportedDrops` in MediaMTX warnings and the frame count `SkippedFrames` in myaku use different units.

In the planned reconnection test, 1 of 100 viewers disconnects after receiving 6 seconds of video and starts reconnecting at 7.25 seconds. Exclude only packets sent during the absence. Count packets missed while waiting for the first complete IDR after `PLAY` separately from packets missed starting with that IDR.

## Decoding tests

The [decoding tests](../../experiments/phase4/recovery.py) use the same binaries, RTP, and SDP as the main suite. The load and timing methods differ, so do not compare CPU usage or timings here with the main suite's p99.

In a preliminary test with 50 simultaneous FFmpeg clients, CPU usage across all cores reached 100% over the 1-second interval immediately after reads resumed. We stopped in trial 3 when normal viewers also missed packets. We excluded those results from the formal comparison and split decoding as follows.

- For slow and stopped reads, control each of the 50 viewers' connections and reads individually. The remaining [950 viewers](../../experiments/phase4/viewers.go) use the regular Go receive code to check all 4,301,600 packets. If a disconnect occurs, wait at least 100 ms after the later of read resumption and disconnect, then reconnect once. If the connection stays open, continue reading.
- In each trial, viewers 0, 10, 20, 30, and 40 decode independently as they receive data (`live=1`). After the stream ends, decode the bytes received on each of the other 45 connections individually in groups of 5 (`live=0`). For these 45 viewers, we can tell only whether the data they received allowed decoding of fresh video. Exclude them from recovery times during streaming and lag behind the latest input.
- FFmpeg decodes the received RTP over a local RTSP connection. Compare the frames with 720 distinct SHA-256 hashes from direct decoding of the input. Count only frames the publisher sent at or after the return to normal reads. If a read is already pending, use 20 seconds as the starting point. For live decoding, count only frames matched by 26 seconds into the stream. Exclude delayed output from teardown of a disconnected session. For offline decoding, stop reading at 26 seconds and impose no time limit on decoding.
- Recovery time runs from the resumption of reads to receipt of a matching frame hash. It includes reconnection, any FFmpeg restart, decoding, hash output, and scheduling delays in the measurement process. To get the lag behind the latest input, subtract the matched frame number from the latest frame number sent by then and divide by 30. We did not measure time to display. `stale` and `fresh` count old and new frames decoded after reads resumed. `fresh_on_original` counts fresh frames decoded on the initial connection. `retry_ms` measures the time from the start of a reconnect attempt to decoding fresh video on that connection. A time or frame number of `-1` means the field does not apply or the viewer did not recover.
- For a planned departure, run a separate test with 1 viewer and the same reconnect time. Require all packets to arrive and every frame to match, starting with the first complete IDR after reconnection (frame 240 with numbering starting at 0) through frame 719.

The scheduled return to normal reads at 20 seconds coincides with the scheduled IDR at frame 600. The [additional test](phase-4/late/viewers.csv) keeps the start of the pause fixed and delays resumption to 20.5 seconds. It checks whether video returns when reads resume just after an IDR. The end of the stream and the end of observation stay fixed. This extends the pause by 0.5 seconds and shortens the observation window after resumption by 0.5 seconds. Exclude this test from the main verdicts.

The [per-viewer records](phase-4/recovery/viewers.csv) also include `SO_RCVBUF` just before restricting reads, the largest number of missing packets between consecutive RTP arrivals on the first connection (`max_gap`), and the count of FFmpeg `bad cseq` messages. They record frames that did not match the input (`unmatched`) and the subset after reconnection (`retry_unmatched`). `max_gap` excludes sequence gaps across reconnects and packets missing at the end. The [trial records](phase-4/recovery/metadata.json) show the order of the 5 rounds, host CPU usage during recovery, and maximum send delay. We measured host usage in 1-second intervals over seconds 20 to 24 for slow and stopped reads and seconds 7 to 11 for planned reconnection. Treat recovery times as inconclusive if average usage across all cores reaches 80% overall or in any of those 1-second intervals, or if send delay reaches 1 frame interval.

### Why we reran the decoding tests

The [initial decoding test record](phase-4/interrupted.json) retains 39 completed trials and the interrupted 40th trial. In round 3 of the `mtx2` slow-read test, the normal viewer program exited after detecting missing packets. The 50 restricted viewers connect after all 950 normal viewers complete `PLAY`. Server logs showed drop warnings for viewer number 895 before we slowed any reads. A write to that viewer timed out. The server reported a total of 2,067 drops in warnings.

The original receiver exited on the first missing packet and did not report the total received across all viewers. The `0` in the error came from interpreting empty output. The actual count is unknown. We do not know whether the first missing packet the receiver detected belonged to that connection or why the write timed out. The incident occurred in a separate stream, so we keep it apart from the main and send buffer results.

In the rerun, report total packets received by normal viewers, the number of viewers missing packets, and the maximum number missed by 1 viewer. Also record disconnects, duplicates, out-of-order packets, and delays in starting reads across that group. Flag affected trials during quality checks instead of stopping on missing packets alone. Rerun all 90 trials from the beginning with unchanged servers and input.

### Investigate sequence number gaps

The [diagnostic program](../../experiments/phase4/gap.py) bypasses the server. It sends frames 0 through 211, then resumes at the complete IDR at frame 600 or 660. With the same packet sequence, compare the original sequence numbers with a version that changes only the numbering to close the gap. The relay and comparison tests leave sequence numbers unchanged.

## Reproduce the optimization tests and profiles

We tested [batched writes](phase-4/batch/metadata.json) and [smaller initial receive buffers](phase-4/input/metadata.json) with 1,000 normal viewers. We tested 1 change at a time in 5 pairs of trials, each comparing the earlier and later builds. `original` is the earlier build and `cut` the new build. Revision `52285f8` records the comparison code. We later added send buffer conditions but kept the same trial order for `tuning`.

We do not include the binaries for the 3 historical revisions (`1050c7f`, `b66123b`, and `d7b87aa`). You can [recompute the historical differences from saved results](#recompute-the-saved-results). To compare a local change, keep the earlier executable elsewhere and build `server/hakudo` after making the change. Set `original` to the path of the earlier executable. Run the following commands in the same shell as the [main suite](#rerun-the-tests-on-a-mac).

```sh
original=/path/to/previous/hakudo
python3 -B experiments/phase4/measure.py "$out/tuning" --suite tuning \
    --original "$original" --hakudo server/hakudo
python3 -B experiments/phase4/results.py "$out/results/tuning" --export "$out/tuning"
python3 -B experiments/phase4/diagnose.py "$out/main" server/hakudo "$out/profile" --server cut
```

Each [profile](phase-4/profiles.json) covers 1 separate stream with 1,000 normal viewers. In the last command, specify the binary, output directory, and `--server` value (`cut`, `resume`, `mtx1`, or `mtx2`). We sampled stacks for 6 seconds with `sample` on the Mac. During the 20-second measurement window, we used `proc_taskinfo` for total UNIX system calls, context switches, and user and system CPU time. Stack samples include waits and do not measure call counts.

Running `vmmap` during a preliminary stream caused disconnects. We ran `vmmap -summary` after the end-of-measurement notification and also checked received packet counts. The resident sizes of writable regions and allocations in the default malloc zone reflect a different point in time from `peak`. The malloc zone does not show the whole Go heap.

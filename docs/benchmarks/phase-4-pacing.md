# Packet spacing within a frame and relay latency

[Phase 4 main results](phase-4.md) · [All conditions and ranges for the rerun](phase-4/pacing/ranges.md) · [Results for 500 viewers](#where-did-the-result-reverse-at-500-viewers) · [Reproduction steps](#verify-the-results-locally)

In this report, myaku refers to [Hakudo before the rename](../decisions/0011-hakudo.md#historical-test-records).

**Even when the publisher split 1 frame across writes, myaku outperformed both MediaMTX settings on all 4 metrics in some tests with 1,000 viewers.** This happened under 4 conditions, with packets evenly spaced over 5, 10, or 20 ms or with a 20 ms delay on the last packet alone. Including a single write for the whole frame brings the count to 5 of 9 conditions.

With even spacing over 20 ms, MediaMTX delivered the first packet sooner. With myaku, the p99 time to receive all packets in the frame was shorter. At 30 ms, myaku delivered all packets, but the amount received by the end of measurement fell short of the 99.9% threshold in 4 of 5 trials.

At 500 viewers, myaku had lower peak RSS and CPU usage under all 9 conditions. Both MediaMTX settings had lower RTP p99 with even spacing over 25 or 30 ms and with a 20 ms delay on the last packet alone.

We ran the comparison on 2026-12-30 and 31 JST. All tests used the same Mac mini and 1 H.264 stream at 30 fps over RTSP/TCP. The input and servers were the same as in the main suite. The **send span** starts when the publisher begins writing a frame's first RTP packet and ends when it begins writing the last. For example, evenly spacing 8 packets over 20 ms gives a gap of about 2.86 ms between adjacent packets. We did not measure arrival times inside the server. A [direct-send control](#send-span-and-observed-arrival-gaps) also checked gaps between arrivals.

## Results for 1,000 viewers

The table shows p99 latency from the start of the publisher's first write for a frame until a viewer finishes reading each RTP packet in that frame. Values are medians of 5 trials in ms. We tested MediaMTX v1.23.0 with `GOMAXPROCS` set to 1 and 2. The last column lists the settings against which the same myaku build met the [numerical targets](#evaluation-criteria) and had lower peak RSS, RSS increase per viewer, CPU usage, and p99. The trial ranges for each metric also had to be disjoint.

| Publisher writes | myaku | Parallelism 1 | Parallelism 2 | Numerical targets met and all 4 metrics lower |
| --- | ---: | ---: | ---: | --- |
| Whole frame | 10.25 | 36.82 | 39.47 | Both |
| Consecutive packets | 10.30 | 38.87 | 38.31 | Parallelism 1 only. Timing made the comparison with 2 inconclusive |
| Even over 5 ms | 14.98 | 43.57 | 43.74 | Both |
| Even over 10 ms | 19.75 | 45.45 | 44.87 | Both |
| Even over 15 ms | 24.70 | 46.17 | 45.40 | Parallelism 1 only. Warm-up drops made the comparison with 2 inconclusive |
| Even over 20 ms | 29.71 | 47.57 | 54.78 | Both |
| Even over 25 ms | 35.57 | 51.33 | 79.03 | Parallelism 1 only. Missing packets made the comparison with 2 inconclusive |
| Even over 30 ms | 40.35 | 50.27 | 76.30 | myaku delivered too few bytes on time |
| Last packet only, 20 ms | 30.40 | 34.86 | 41.40 | Both |

[Per-trial values](phase-4/pacing/runs.csv) · [Received and missing packets](phase-4/pacing/viewers.csv) · [Criteria and ratios](phase-4/pacing/ranges.md#verdicts-for-1000-viewers)

The table and plot include inconclusive trials and those with missed targets. At 25 ms with parallelism 2, p99 covers only the packets received, so we cannot judge which server performed better. The inconclusive result at 15 ms does not establish a performance limit. Hollow markers in the plot indicate problems in the trials with 1,000 viewers. The table also accounts for the trials with 1 viewer because they affect the RSS increase calculation.

### How much does the wait for a complete frame matter?

![Latency for 1,000 viewers. The plot shows p99 from the first send and from each packet's send, p50 time to first packet, and p99 frame completion time. With myaku, first arrival and completion move later as the send span grows.](phase-4/pacing/latency.svg)

With even spacing over 20 ms, the first packet arrived after about 25 ms with myaku. The median time to finish reading the rest of the frame was under 1 µs. With MediaMTX, the first packet arrived after about 3 to 4 ms, and the median time to read the rest was 24.46 and 25.89 ms. These differences reflect when viewers read the data. They do not reveal how TCP segmented it on the wire.

The table shows medians of the same 5 trials. CPU usage of 100% represents 1 core. See also the ranges for [resource usage](phase-4/pacing/ranges.md#resource-use-for-1000-viewers) and [latency](phase-4/pacing/ranges.md#latency-for-1000-viewers).

| Even over 20 ms | Peak RSS (MiB) | Increase (KiB/viewer) | CPU (%) | First packet p50 (ms) | Completion p99 (ms) | Completion p99 from last send (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| myaku | 12.30 | 10.31 | 14.39 | 24.94 | 29.13 | 9.13 |
| MediaMTX parallelism 1 | 124.70 | 84.16 | 95.48 | 3.66 | 48.17 | 28.17 |
| MediaMTX parallelism 2 | 124.52 | 86.20 | 160.36 | 3.12 | 59.86 | 39.86 |

- **Time to first packet** was lowest with myaku for whole-frame writes (p50 of 4.92 ms versus 9.94 and 11.21 ms). In the 6 tests with even spacing over at least 5 ms, MediaMTX had a lower first-packet p50. [MediaMTX forwards data](../research/mediamtx.md) packet by packet. With even spacing over 20 ms, the first packet arrived before the publisher sent the last in 97.18% and 93.59% of cases. For myaku the figure was 0% because it [waits for the marker](../relay.md#why-the-relay-waits-for-a-complete-frame) to avoid sending part of an incomplete frame. Phase 3 already included this wait. Phase 4 changed how the relay writes a complete frame.
- **Frame completion time** in myaku depends on when the publisher sends the last packet. Across the 6 tests with even spacing over 5 to 30 ms, p99 from the last send to frame completion ranged from 8.86 to 9.58 ms. Almost the entire wait for the last packet adds to frame completion time. With even spacing over 20 ms, completion p99 was 29.13 ms. Over 25 ms, it reached 34.57 ms, longer than 1 frame interval at 30 fps (33.33 ms).
- **With 1 viewer** and even spacing over 20 ms, [completion p99](phase-4/pacing/ranges.md#latency-for-1-viewer) was 20.75 ms for myaku and 20.78 and 20.58 ms for MediaMTX. The ranges overlapped. First-packet p50 was 20.26 ms versus 0.37 and 0.36 ms. We cannot assume the advantage observed with many viewers applies at this count.

Measuring RTP latency from each packet's own send time changes the results even for 1,000 viewers. With even spacing over 25 ms, per-packet p99 was 33.06 ms for myaku and 34.93 ms for parallelism 1. Trial ranges overlapped, and the medians reversed order compared with the [initial runs](phase-4/pacing-initial/ranges.md#latency-for-1000-viewers). With even spacing over 30 ms, individual packets arrived sooner at parallelism 1. The values were 38.14 ms [37.85–38.24] for myaku and 30.96 ms [29.32–33.89] for parallelism 1.

### Separate writes and the wait between writes

With separate packet writes and no added delay, myaku's RTP p99 for 1,000 viewers was 10.30 ms versus 10.25 ms for a whole-frame write. Trial ranges overlapped. With even spacing over 20 ms, it reached 29.71 ms. Delaying only the last packet by 20 ms gave 30.40 ms. For myaku, the last packet's arrival time mattered more than how the publisher split the frame.

With MediaMTX at parallelism 1, the same send span yielded an RTP p99 of 47.57 ms for even spacing over 20 ms and 34.86 ms for a 20 ms delay on the last packet alone. MediaMTX could deliver the first packet sooner, but frame completion p99 was 48.17 and 52.50 ms, with overlapping trial ranges.

### Bytes received on time and missing packets

- **With myaku and even spacing over 30 ms**, the schedule allowed about 3.33 ms between the last send of the final frame and the end of measurement. The final 6 packets totaled 6,328 B per viewer, about 0.124% of the total. By the end of measurement, viewers had received 99.89249% to 99.91014%. Only round 3 reached 99.9%. Using the scheduled end time gave the same verdict. All packets arrived within the additional 2 seconds.
- We also checked **delays for each frame**. To separate the effect of the measurement cutoff, we counted the fraction of frames per viewer that took longer than 1 frame interval to complete after the first send. With myaku this was 4.08% for even spacing over 25 ms and 67.09% for 30 ms. At 30 ms, earlier frames also arrived late.
- **With parallelism 2 and even spacing over 25 ms**, 3 viewers missed a total of 98 packets in round 1 and 1 viewer missed 50 in round 3, even after drain. The counts matched the server's reported drops. There were 20 and 7 incomplete frames across viewers, respectively. These frames do not enter the completion time statistics. Send delays also reached 10.44 ms in round 1 and 7.42 ms in round 3. The cause of the missing packets is unknown.
- **The other inconclusive comparisons with parallelism 2** were even spacing over 15 ms and separate packet writes without a delay. In round 1 with even spacing over 15 ms and 1,000 viewers, 1,102 packets went missing during warm-up. The excess of 102 over the usual count matched the server's reported drops. All steady-state packets arrived. With separate writes and no delay, the publisher fell behind by up to 42.49 ms in round 5 of the test with 1 viewer used to calculate the RSS increase.

### Send span and observed arrival gaps

In the [direct-send test with 1 viewer](phase-4/pacing/direct.csv), even spacing over 5, 10, 15, 20, 25, and 30 ms gave p50 gaps between adjacent RTP arrivals in a frame of 0.81, 1.61, 2.45, 3.27, 4.11, and 4.94 ms, respectively. Even spacing over 20 ms and a 20 ms delay on the last packet alone gave median arrival spans of 19.96 and 20.01 ms. The p99 gaps between adjacent arrivals were 3.60 and 20.07 ms, respectively.

In the direct-send test with even spacing over 25 ms, the send delay reached 70.58 ms in round 1. We include that result for reference only. We did not subtract direct-send times from relay latency. Across all 315 trials in the rerun, [average host CPU usage reached 65.98%](phase-4/pacing/ranges.md#timing-and-cpu-load), and load generator CPU usage reached 566.42% (about 5.7 cores). Individual threads may still have stalled briefly.

## Where did the result reverse at 500 viewers?

**With 500 viewers, both MediaMTX configurations had lower RTP p99 for even spacing over 25 or 30 ms and for a 20 ms delay on the last packet alone.** With 1,000 viewers and even spacing over 25 ms, parallelism 2 had missing packets. Following [ADR 0007](../decisions/0007-performance-targets.md#variability-and-other-configurations), we also compared the servers at a viewer count where both could deliver correctly. In all 135 relay trials with 500 viewers, every packet arrived and the amount received on time met the threshold. myaku had lower peak RSS and CPU usage under all 9 conditions.

The table shows p99 in ms from the first send of a frame to the arrival of each RTP packet, as the median of 5 trials. The last column names the faster server only if the ranges across the 5 trials do not overlap. At 500 viewers, we do not evaluate the RSS increase per viewer or the targets for 1,000 viewers.

| Publisher writes | myaku | Parallelism 1 | Parallelism 2 | Lower RTP p99 |
| --- | ---: | ---: | ---: | --- |
| Whole frame | 6.52 | 20.86 | 21.00 | myaku |
| Consecutive packets | 6.60 | 20.41 | 20.25 | myaku |
| Even over 5 ms | 10.95 | 22.08 | 20.24 | myaku |
| Even over 10 ms | 16.27 | 22.35 | 21.20 | myaku |
| Even over 15 ms | 21.43 | 23.34 | 23.16 | myaku |
| Even over 20 ms | 26.73 | 25.11 | 27.26 | Parallelism 1. The range for 2 overlaps myaku's |
| Even over 25 ms | 31.68 | 28.82 | 29.45 | MediaMTX |
| Even over 30 ms | 37.29 | 33.37 | 33.19 | MediaMTX |
| Last packet only, 20 ms | 26.35 | 23.45 | 22.49 | MediaMTX |

[Latency plot for 500 viewers](phase-4/pacing-500/latency.svg) · [Trial ranges](phase-4/pacing-500/ranges.md) · [Individual trials](phase-4/pacing-500/runs.csv) · [Viewer results](phase-4/pacing-500/viewers.csv)

- **With even spacing over 25 ms**, peak RSS was 7.30 MiB for myaku and 82.95 and 83.17 MiB for parallelism 1 and 2, respectively. CPU usage was 9.89% versus 62.25% and 84.66%. Frame completion p99 was 31.16 ms versus 30.85 and 35.64 ms. The ranges for myaku and parallelism 1 overlapped. Per-packet p99 was 29.95 ms versus 8.82 and 9.97 ms.
- **With even spacing over 30 ms**, the lowest fraction of bytes received on time with myaku was 99.90952%. Yet 44.83% of frames counted per viewer took longer than 1 frame interval to arrive in full. The total received on time cannot establish how late individual frames were.
- In the **[45 direct-send trials](phase-4/pacing-500/direct.csv)**, even spacing over 25 ms yielded maximum send delays of 39.34, 42.93, and 131.35 ms in rounds 1, 2, and 4. We include this direct-send condition for reference only. Every separate relay trial with 500 viewers met the send timing criteria.

## Why CPU usage stayed low with spaced packets

We checked server CPU time and total UNIX system calls over 20 seconds using [separate streams to 1,000 viewers with the same binaries](phase-4/pacing/profiles.json). We ran 1 diagnostic per setting and excluded these runs from the 5 trials used for verdicts.

| Even over 20 ms | User CPU (s) | System CPU (s) | UNIX system calls |
| --- | ---: | ---: | ---: |
| myaku | 0.36 | 2.66 | 616,727 |
| MediaMTX parallelism 1 | 4.78 | 13.54 | 4,562,363 |
| MediaMTX parallelism 2 | 7.29 | 22.70 | 4,908,625 |

Publisher writes increased from 600 for whole frames to 4,528 with even spacing over 20 ms. System calls in myaku increased from 615,918 to 616,727, close to the 600,000 calls expected with 1 write per frame for each of 1,000 viewers. This matches the relay's behavior of [batching each complete frame](phase-4.md#effect-of-each-change) regardless of how the publisher splits it.

Total system calls include operations other than writes. The stacks observed with `sample` over 6 seconds include wait time. We collected `vmmap` data just after measurement ended. These records cannot show counts for individual calls or CPU time per operation.

## Why we kept the initial runs separate

We also saved the [initial 315 trials](phase-4/pacing-initial/runs.csv) and [ranges by condition](phase-4/pacing-initial/ranges.md). All measured RTP packets arrived within the extra 2 seconds in every condition. The following issues made the verdict inconclusive. We reran all conditions without replacing individual trials.

- **The actual send span fell short of 25 ms.** In all 20 trials with 1 viewer, including direct sends, the median span ranged from 24.587 to 24.697 ms. Per-trial p50 delays relative to schedule were 356 to 435 µs for the first write in a frame and 0.08 to 49.38 µs for the last. With 1,000 viewers the span ranged from 25.000 to 25.036 ms. Because the results with 1 viewer enter the RSS increase calculation, we retested both viewer counts.
- **The send delay reached at least 1 frame interval.** In round 2 at 5 ms with `mtx2` and 1 viewer, send delay reached 98.008 ms. The resource sampling interval rose to 193.481 ms around the same time. The cause is unknown.
- **The server dropped packets during warm-up.** In round 2 at 10 ms with `mtx2` and 1,000 viewers, [3,956 packets](phase-4/pacing-initial/viewers.csv) went missing during warm-up. The difference from the usual 1,000 matched the server's reported 2,956 drops. All 4,528,000 packets arrived during measurement.

In the initial 30 ms trials with myaku and 1,000 viewers, the fraction of bytes received by the end of measurement was also low at 99.89162% to 99.89547%. We kept this as a failure to meet the delivery criterion.

The initial measurements and reports used revision `81c979b`. Initially, the sender woke up with 1/8 of the remaining time plus 300 µs to spare. For the rerun we changed this to 1/4 plus 500 µs so the sender could spend longer checking the monotonic clock directly. The new timing method could increase load generator CPU usage, so we checked the actual load as well. We kept the servers, input, trial order, precision requirements, and pass criteria unchanged.

## How we varied the publisher's writes

Under the [same conditions as the main suite](phase-4-method.md#common-test-conditions), we varied the spacing of RTP packets as the publisher sent 1 frame. On 1 Mac mini, we streamed 1 H.264 video at 720p and 30 fps over RTSP/TCP on `127.0.0.1`. We compared the default myaku (`cut`) with the `mtx1` and `mtx2` configurations of MediaMTX v1.23.0. MediaMTX used `GOMAXPROCS` of 1 and 2, respectively, with `writeQueueSize=64` and `writeTimeout=10s`. The SHA-256 hashes of both server binaries, normalized RTP, SDP, and shared measurement code match the [main suite record](phase-4/main/metadata.json).

For even spacing, divide the send span by (packets in the frame − 1). Under every condition, we scheduled the next frame to start 1/30 second after the first packet of the current frame.

| Recorded name | How the publisher sends 1 frame | Writes in 20 seconds |
| --- | --- | ---: |
| `frame` | Write all RTP packets together in 1 call, as in the main suite | 600 |
| `split` | Write 1 packet at a time in succession without waiting | 4,528 |
| `even5` to `even30` | Use 6 spans of 5, 10, 15, 20, 25, or 30 ms from the first packet to the last. Space packets evenly based on the count in each frame | 4,528 |
| `tail20` | Write all packets except the last together. After 20 ms, write the last packet | 1,200 |

The [send code](../../experiments/phase4/pacing.go) sets an absolute deadline for each frame, sleeps until shortly before each scheduled send, then checks the monotonic clock. Publisher and receiver run in the same Go process with `GOMAXPROCS=14`. We pinned the sending goroutine to 1 OS thread. We used the same timing method for every condition and measured load generator CPU usage separately from the server's. Because timing differed from the main suite, we calculated ratios within this experiment.

For each send pattern, the [trial order](../../experiments/phase4/pacing.py) was a direct send to 1 viewer, then `mtx1`, `cut`, and `mtx2` for each of 1 and 1,000 normal viewers. We reversed the full order each round and ran 9 conditions × 7 configurations × 5 rounds, 1 trial at a time. For 500 viewers, we ran 5 separate rounds in the same order, with a direct send to 1 viewer and `mtx1`, `cut`, and `mtx2` for 500 normal viewers. After a 4-second warm-up, we counted 600 frames over 20 seconds, then continued receiving for an extra 2 seconds without sending. During measurement, 1 frame contained 6 to 19 packets. We expected 4,528 packets per viewer, totaling 5,091,333 B including RTP headers. We checked the SSRC and all remaining bytes on each arrival. Full delivery to all 1,000 viewers in 20 seconds corresponds to about 2.04 Gbit/s. All traffic stayed on the same machine and used no physical network bandwidth.

### Timing boundaries

We timestamp sends just before the Go TCP write and arrivals when a viewer finishes reading 1 RTP packet. The interval cannot isolate server processing time. It excludes video decoding and display.

| Metric | Start | End | Unit of observation |
| --- | --- | --- | --- |
| RTP (original p99) | First send of the frame | Arrival of each packet | Received packet |
| Per-packet relay latency (`Packet`) | Send of each packet | Arrival of that packet | Received packet |
| Time to first packet (`First`) | First send | First arrival | Fully received frame |
| Frame completion time (`Complete`) | First send | All packets received | Fully received frame |
| Completion after last send (`FromLast`) | Last send | All packets received | Fully received frame |
| Arrival span (`ArrivalSpan`) | First arrival | All packets received | Fully received frame |

With 1,000 viewers, 1 trial covers 4,528,000 packets and 600,000 frames counted separately for each viewer. Both counts halve with 500 viewers. Larger frames contribute more samples to packet statistics. As a result, p99 over all packets can exceed frame completion p99 even though the first packet of a given frame arrives before completion. For each p99, sort the observations in ascending order and take the value at the rank given by rounding 99% of the count up. We used the median of 5 trials per condition. Arrival span is a time difference computed for each frame. Adding the median time to first packet to the median arrival span need not give the median completion time.

### Evaluation criteria

We applied [ADR 0007](../decisions/0007-performance-targets.md) only to the tests with 1 and 1,000 normal viewers. The supplementary tests with 500 viewers report delivery quality, resource usage, and latency at that count. The additional tests exclude 10, 100, and 250 viewers, slow and stopped reads, and reconnects. They leave the main verdicts unchanged.

1. Require 0 missing, duplicate, and out-of-order packets, disconnects, and server send failures in every trial. Require at least 99.9% of the expected bytes before drain. Check both just before the actual end notification and at the scheduled end time so delays in ending a trial cannot change the verdict.
2. For the numerical targets, peak RSS at 1,000 viewers and the increase per viewer must each be at most 80% of the comparison value. Both must be lower in at least 4 of 5 pairs. CPU usage and the original p99 must each be at most 110% of the comparison value. For the increase, subtract median steady-state RSS at 1 viewer from that at 1,000 viewers and divide by 999. Peak RSS is the highest sample taken at about 100 ms intervals. It excludes OS socket memory.
3. For the stretch goal, the same myaku build must have lower values than both MediaMTX settings on all 4 metrics. Trial ranges for each metric must also be disjoint. Ratios for conditions that miss the prerequisites are for reference only. We added per-packet latency, time to first packet, and frame completion time to examine the effects of different send patterns.

As in the main suite, we require 0 missing packets during warm-up for myaku. For MediaMTX, the total must equal the count expected if each viewer missed one initial SEI. If a trial differs, the comparison with that setting is inconclusive. The records for the first and last MediaMTX connections confirm that the initial SEI was missing. We did not log warm-up misses by packet for every viewer. The direct-send control tests the effects of publisher timing and does not affect the verdicts for either server.

In addition to the [load and timing checks](phase-4-method.md#evaluate-delivery-quality-and-load), we measured the absolute difference between observed and scheduled values for the send span and the gap between adjacent RTP sends. After the pilot, we set the [evaluation criteria](../../experiments/phase4/pacing_report.py) before running the full test. Limits for send span error were 250 µs at p50, 500 µs at p95, and 2 ms at p99. For adjacent gaps, the limits were 250 µs at p95 and 1 ms at p99. For `split`, we recorded how long the consecutive writes actually took and excluded gap error from the verdict.

## Verify the results locally

Recompute the saved results from the repository root. Match trials by `mode`, `case`, and `rep`.

```sh
data=docs/benchmarks/phase-4/pacing
python3 -B experiments/phase4/pacing_report.py "$data"
python3 -B experiments/phase4/pacing_ranges.py "$data" | diff -u "$data/ranges.md" -
python3 -B experiments/phase4/pacing_plot.py "$data" | diff -u "$data/latency.svg" -
python3 -B experiments/phase4/pacing_report.py docs/benchmarks/phase-4/pacing-initial
python3 -B experiments/phase4/pacing_report.py docs/benchmarks/phase-4/pacing-500
```

The historical revisions were `03ce3f6` for 1 and 1,000 normal viewers and `0856ad6` for 500 viewers. Check the saved tables and plots against the main suite from before the rename. To re-export historical raw logs, you need the source and executables used at the time of measurement.

### Measure the current version of Hakudo

Run the [main suite on a Mac](phase-4-method.md#rerun-the-tests-on-a-mac) first. Reuse `out` and `mtx` in the same shell. For both the raw data and report destinations, the check uses `main/metadata.json` under the same parent directory. Store the main and pacing results together.

Check that the hashes of the servers, input, and common measurement code match the main suite. The host, CPU core count, and Go, FFmpeg, and Blood versions must also match. Short runs cannot supply these records. Before the rename, tests for 1 and 1,000 normal viewers plus direct sends took about 2 hours and 20 minutes. Tests for 500 viewers plus direct sends took about 1 hour and 20 minutes.

Raw records for each trial include `result.json`, `trace.json` with every write and the arrival times for the first and last viewers in connection order, and resource samples in `samples.json`. Keep source ports and per-packet records out of the repository.

Run the suite for 1 and 1,000 normal viewers with direct sends first, then the suite for 500 viewers with direct sends. Use separate output directories. Keep the main suite and both sets of inputs for later CPU measurements.

```sh
(
  set -eu
  for suite in main 500
  do
    name=pacing
    if [ "$suite" = 500 ]; then name=pacing-500; fi
    raw="$out/$name"
    result="$out/results/$name"
    caffeinate -i python3 -uB experiments/phase4/pacing.py "$raw" --mediamtx "$mtx" --suite "$suite"
    python3 -B experiments/phase4/pacing_report.py "$result" --export "$raw"
    python3 -B experiments/phase4/pacing_ranges.py "$result" > "$result/ranges.md"
    python3 -B experiments/phase4/pacing_plot.py "$result" > "$result/latency.svg"
  done
)
```

To check send timing first, use the same main suite, specify a separate output directory such as `"$out/pilot"`, and pass `--pilot` to `pacing.py`. For 5 ms and 30 ms, run 1 trial each for a direct send to 1 viewer and the 3 settings with 1,000 normal viewers. For 25 ms, run 1 trial for each of the 7 combinations covering direct sends, 1 normal viewer, and 1,000 normal viewers. Exclude the pilot from the full test.

To profile CPU time, wait for the trials used for verdicts to finish, then run a separate stream. Reuse `out` and `mtx` from the tests with 1 and 1,000 normal viewers. Pass the send pattern name to `--pacing`.

```sh
for mode in frame even20 tail20 even30
do
    for engine in mtx1 cut mtx2
    do
        bin="$mtx"
        if [ "$engine" = cut ]; then bin=server/hakudo; fi
        python3 -B experiments/phase4/diagnose.py "$out/pacing" "$bin" "$out/$mode-$engine" \
            --server "$engine" --pacing "$mode"
    done
done
```

We collected each run's `profile.json` in [profiles.json](phase-4/pacing/profiles.json) in the order of the loop above.

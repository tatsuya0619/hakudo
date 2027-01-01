# Repeating the MediaMTX comparison after changing the connection limit

[Stability tests](phase-5.md) · [Reproduction steps](phase-5-method.md#repeat-the-comparison-with-the-same-build) · [Criteria](../decisions/0007-performance-targets.md) · [Phase 4 comparison](phase-4.md)

In this report, myaku refers to [Hakudo before the rename](../decisions/0011-hakudo.md#historical-test-records).

**In the repeat run with 1,000 normal viewers, default myaku had lower peak RSS, additional RSS per viewer, CPU use, and p99 than both MediaMTX configurations.** Its median peak RSS was 12.31 MiB, about 90% lower than each. In the initial run, drops during warm-up made the comparison with parallelism 2 inconclusive.

**The mixed workloads showed no clear advantage for default myaku.** All 50 viewers with restricted reads disconnected every time. In the repeat run, MediaMTX at parallelism 2 also reported drops for viewers outside the restricted group. We left the affected comparisons inconclusive.

| Condition | Initial run, 220 trials | Repeat run, 220 trials |
| --- | --- | --- |
| 1,000 normal viewers | All 4 metrics favored myaku against parallelism 1. Inconclusive for parallelism 2. | Met the numerical targets and stretch goal against both configurations. |
| 50 slow and 950 normal viewers | Lower delivery rate and more disconnections among slow viewers than with either configuration. | Same outcome against parallelism 1. Inconclusive for parallelism 2. |
| 50 stalled and 950 normal viewers | More disconnections among stalled viewers than with either configuration. | Same outcome against parallelism 1. Inconclusive for parallelism 2. |

The comparison covers a single stream on one Mac with the publisher sending each frame in a burst. It does not establish whether the same differences hold [when packets within a frame arrive at intervals](phase-4-pacing.md) or over a physical network.

## Scope of the comparison

We repeated the main Phase 4 measurement with the release build after [making connection limits and memory budgets independent](../decisions/0009-connection-limits.md). We ran it on 2026-12-31 JST on a Mac mini with a 14-core Apple M4 Pro and macOS 27.3.1 arm64. We alternated the [rebuilt executable](../release.md#rebuild-from-source) and MediaMTX v1.23.0. Both used `127.0.0.1`, 1 publisher, H.264 at 720p and 30 fps, and RTSP/TCP. The publisher sent each frame as a burst.

We ran [44 conditions](../../experiments/phase4/cases.py) for 5 rounds, alternating forward and reverse order. Once all viewers had joined a fresh server, we allowed 4 seconds for warm-up and measured for 20 seconds. We also recorded arrivals for 2 more seconds. Each trial with 1,000 normal viewers covered 4,528,000 RTP packets totaling 5,091,333,000 B. The 2-hour stability test used a different input repetition period, RTCP RR behavior, connection schedule, and aggregation method.

The default myaku configuration, `cut`, limits its send queue to 128 items, 128 KiB, and 250 ms. The experimental `resume` configuration adds `--resync 1`. The [MediaMTX settings chosen in Phase 2](phase-2.md), `mtx1` and `mtx2`, set `GOMAXPROCS` to 1 and 2 respectively, with a queue size of 64 and a 10-second write timeout. Queue units and behavior at the limit differ between servers. The load generator could use 14 cores.

The measurement sources, normalized RTP, SDP, MediaMTX executable, and arguments for each condition matched the [main Phase 4 run](phase-4/main/metadata.json). The hashes of myaku and the Go load generator changed. The output of `go version -m` showed that the Phase 4 load generator recorded a Git revision. This build came from `git archive` and lacked that metadata.

Tables show the median [minimum–maximum] across 5 trials per condition. One fully used core is 100% CPU. Peak RSS is the largest process sample, taken at roughly 100 ms intervals. It excludes OS socket buffers. To calculate incremental RSS, subtract the median steady-state RSS for 1 viewer from that for the target count and divide by the difference in viewer counts. The range uses differences within each round.

The p99 interval starts just before the publisher writes a frame and ends when a viewer finishes reading an individual RTP packet. The [complete tables](phase-5/ranges.md) also give the lowest fraction received within 1/30 second by any viewer and the highest number of missed deliveries per viewer in each trial.

## Why the initial comparison was inconclusive

[Initial environment](phase-5/initial/metadata.json) · [Trials](phase-5/initial/runs.csv) · [Delivery records](phase-5/initial/viewers.csv) · [Warm-up warnings](phase-5/initial/warnings.json)

The round 4 trial of `mtx2` with 1,000 normal viewers started at 17:41:49. Within 4 seconds, 1,468 warnings across all 1,000 viewers reported 128,039 drops. The receivers recorded 129,039 missed deliveries during warm-up. Subtracting the [usual single missed packet at the start for each viewer](phase-3.md) accounts for the difference.

All 4,528,000 packets arrived in the next 20 seconds. CPU use averaged 32.59% across all cores, and maximum publisher send lag was 2.08 ms. These [measurements start after warm-up](../../experiments/phase2/main.go), so we cannot tell how busy the host was during warm-up or what caused the drops. The drop count alone cannot tell us how long playback stalled.

Following the [decision procedure](phase-5-method.md#drops-during-comparison-warm-up), we left the ratios against `mtx2` at 1,000 viewers inconclusive. We retained every initial trial and repeated all 44 conditions for another 5 rounds.

### Initial run with 1,000 normal viewers

| Configuration | Peak RSS (MiB) | Additional RSS (KiB/viewer) | CPU (%) | p99 (ms) | Lowest delivery within 1 frame period (%) |
| --- | ---: | ---: | ---: | ---: | ---: |
| cut | 12.31 [12.31–12.33] | 10.31 [10.30–10.35] | 17.50 [16.96–17.86] | 12.79 [12.76–13.27] | 100.00 [100.00–100.00] |
| resume | 12.31 [12.30–12.34] | 10.31 [10.30–10.35] | 17.81 [17.52–17.83] | 12.56 [12.22–13.42] | 100.00 [100.00–100.00] |
| mtx1 | 125.03 [124.39–125.30] | 86.71 [86.55–87.10] | 58.26 [56.86–59.75] | 35.63 [34.84–36.36] | 97.42 [96.82–97.59] |
| mtx2 | 126.47 [125.81–130.77] | 87.46 [86.76–90.51] | 113.96 [110.15–114.75] | 40.10 [38.05–40.68] | 96.47 [95.87–96.97] |

In all 5 pairs, `cut` had lower peak and incremental RSS than `mtx1`. Their medians were 90.15% and 88.10% lower respectively. CPU use and p99 were also lower. The `mtx2` results include the one inconclusive trial, so the initial run cannot establish whether myaku met the stretch goal against both configurations.

### Initial run with 500 normal viewers

| Configuration | Peak RSS (MiB) | Additional RSS (KiB/viewer) | CPU (%) | p99 (ms) | Lowest delivery within 1 frame period (%) |
| --- | ---: | ---: | ---: | ---: | ---: |
| cut | 7.31 [7.31–7.33] | 10.39 [10.36–10.42] | 17.66 [13.70–17.83] | 9.58 [9.43–10.22] | 100.00 [100.00–100.00] |
| resume | 7.31 [7.31–7.33] | 10.39 [10.36–10.42] | 16.05 [13.95–17.11] | 9.59 [9.18–9.87] | 100.00 [100.00–100.00] |
| mtx1 | 82.53 [82.12–82.62] | 84.84 [83.33–85.61] | 37.77 [37.20–38.67] | 21.11 [20.58–22.05] | 100.00 [99.58–100.00] |
| mtx2 | 83.19 [82.73–83.20] | 84.23 [83.72–84.87] | 63.70 [63.07–64.76] | 20.17 [19.22–20.74] | 100.00 [100.00–100.00] |

In all 4 configurations, every trial delivered 2,264,000 packets within the 20-second measurement window. For peak RSS, incremental RSS, CPU use, and p99, each maximum for `cut` was below the corresponding minimum for both `mtx1` and `mtx2`. We evaluate 500 viewers separately from the 1,000-viewer result.

## Repeat run with 1,000 normal viewers

[Environment and hashes](phase-5/comparison/metadata.json) · [Servers and load generator](phase-5/comparison/runs.csv) · [Viewer summaries](phase-5/comparison/viewers.csv)

We ran 5 rounds with 4 configurations each at 1, 10, 100, 250, 500, and 1,000 viewers. Counts of missed deliveries, duplicates, reordered packets, disconnections, and send failures were all 0 during measurement. With 1,000 viewers, each trial delivered 5,091,333,000 B in 20 seconds. The aggregate rate of about 2,037 Mbit/s counts RTP bytes read across viewers and excludes lower-layer headers such as TCP.

| Configuration | Peak RSS (MiB) | Additional RSS (KiB/viewer) | CPU (%) | p99 (ms) | Lowest delivery within 1 frame period (%) |
| --- | ---: | ---: | ---: | ---: | ---: |
| cut | 12.31 [12.30–12.33] | 10.30 [10.28–10.31] | 17.58 [17.41–18.10] | 12.61 [12.56–12.96] | 100.00 [100.00–100.00] |
| resume | 12.31 [12.31–12.33] | 10.30 [10.30–10.33] | 17.66 [17.52–17.85] | 12.67 [12.41–12.86] | 100.00 [100.00–100.00] |
| mtx1 | 124.69 [124.31–125.09] | 86.85 [86.39–87.32] | 57.91 [56.89–60.13] | 35.04 [33.90–35.70] | 97.61 [97.35–97.77] |
| mtx2 | 125.77 [125.56–126.44] | 87.26 [87.03–87.52] | 114.48 [112.15–115.29] | 39.71 [37.51–42.91] | 96.16 [95.54–96.86] |

**The numerical targets were met.** Peak RSS for `cut` was 90.13% lower than `mtx1` and 90.21% lower than `mtx2`. Incremental steady-state RSS was 88.14% and 88.20% lower respectively. Both memory measures were lower in all 5 pairs. CPU use and p99 met the limit of at most 10% regression.

**The stretch goal was met.** For the same `cut` configuration, the full ranges of all 4 metrics fell below those of both MediaMTX configurations. The `resume` configuration also met the goal. Its ranges overlapped those of `cut` on all 4 metrics.

## Slow and stalled reads

For about 16 seconds, 50 of 1,000 viewers either limited their reads to about 32 KiB/s or stopped reading. In all 5 trials per condition, the 950 normal viewers received 4,301,600 packets within 20 seconds. The table covers the 50 restricted viewers. We used all 1,132,000 scheduled deliveries as the denominator, including those due after disconnection. Viewers did not reconnect. A server write timeout and a viewer disconnection can refer to the same connection, so we [counted them separately](phase-5/ranges.md).

| Run | Configuration | Slow delivery rate | Slow disconnects | Stalled delivery rate | Stalled disconnects | Slow delivery rate with a 512-item queue |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Initial | cut | 15.42% | 250 | 15.42% | 250 | 15.42% |
| Initial | resume | 40.61% | 0 | 35.14% | 0 | 40.61% |
| Initial | mtx1 | 42.53% | 0 | 12.84% | 225 | 52.55% |
| Initial | mtx2 | 42.46% | 0 | 13.23% | 219 | 53.59% |
| Repeat | cut | 15.42% | 250 | 15.42% | 250 | 15.42% |
| Repeat | resume | 40.61% | 0 | 35.14% | 0 | 40.61% |
| Repeat | mtx1 | 42.51% | 0 | 13.26% | 220 | 52.46% |
| Repeat | mtx2 | 43.67% | 0 | 12.79% | 225 | 53.77% |

During the repeat run, `mtx2` [reported drops for normal viewers](phase-5/comparison/warnings.json) in two trials. In round 1 with slow viewers, it reported 104,507 drops across 950 normal viewers. In round 5 with stalled viewers, it reported 108 drops across 3 normal viewers. The normal group missed 105,457 and 1,058 deliveries during warm-up respectively. Subtracting the initial 950 misses in each trial matches the reported drop counts. With the queue set to 64, both comparisons remain inconclusive. The table includes all trials. With a queue of 512, the server reported no drops for normal viewers.

Even when `cut` had a higher delivery rate for stalled viewers, it disconnected more viewers. In the valid stalled comparisons, `resume` improved both delivery and disconnection counts. With slow viewers, its delivery rate fell by more than 1 percentage point. Even a surviving connection can [fail to decode fresh video](phase-4.md#delaying-read-resumption-by-05-seconds). We kept the default policy of disconnecting viewers and [relying on the client to reconnect](phase-5.md#time-to-fresh-video).

In both runs, the planned reconnection of 1 viewer out of 100 succeeded 5 times per configuration. While waiting for the next complete IDR frame, myaku withheld 166 packets that MediaMTX forwarded. Both delivered every packet from the IDR onward.

## Measurement limits

The initial and repeat runs used the same servers, load generator, input, and arguments. Host and load generator CPU use are per-trial averages. Each trial collected 188 to 196 server samples. In each set of 220 trials, normal viewers received a total of 521,625,600 packets within the measurement windows. Every trial met the [measurement quality criteria](phase-4-method.md#evaluate-delivery-quality-and-load). When we included warm-up drops in the normal delivery criteria, 219 initial trials and 218 repeat trials passed.

| Range of trial maxima or averages | Initial | Repeat |
| --- | ---: | ---: |
| Average utilization across 14 cores | 4.93–32.59% | 4.82–27.21% |
| Average load generator CPU (1 core = 100%) | 1.42–132.80% | 1.49–133.23% |
| Maximum sampling interval | 110.15–114.76 ms | 110.11–113.56 ms |
| Maximum send lag | 2.06–15.25 ms | 2.06–31.28 ms |

The highest send lag in the repeat run occurred in round 1 of `resume` with 500 normal viewers. It approached 1 frame period at 30 fps (about 33.33 ms). We did not pin CPU affinity or power management settings. Host-wide values cannot rule out brief saturation of a particular thread.

## CPU time breakdown

We ran [separate profiling trials](phase-5/profiles.json) once per configuration with 1,000 normal viewers. Each delivered 4,528,000 packets in 20 seconds. As the [profiling procedure](phase-5-method.md#inspect-system-calls-and-cpu-time-separately) specifies, these trials were separate from the 5 comparison sets.

| Configuration | User CPU time | System CPU time | Total UNIX system calls | Context switches |
| --- | ---: | ---: | ---: | ---: |
| cut | 0.402 s | 2.882 s | 615,852 | 3,463 |
| resume | 0.423 s | 2.975 s | 687,909 | 3,358 |
| mtx1 | 3.004 s | 8.702 s | 4,580,884 | 48,697 |
| mtx2 | 3.861 s | 17.918 s | 4,904,148 | 277,230 |

For `cut`, system CPU time accounted for about 88% of total CPU time. Stacks frequently included `writev` for writes and `kevent64` for waiting. Samples include waiting time, so sample counts cannot be converted into CPU time.

The relay [assembles a frame](../../server/stream.blood) and, when the [queue is empty and other conditions hold](../../server/relay.blood), [writes the frame in one batch](../../server/queue.blood). At 600 frames × 1,000 viewers, this gives about 600,000 opportunities to send. Sending each RTP packet separately gives about 4.53 million. The totals above include calls other than writes, but they are consistent with [the effect of adding frame batching alone in Phase 4](phase-4.md#effect-of-each-change). These results cannot determine the best batch size at higher connection counts or when accounting for how long the relay waits for the publisher.

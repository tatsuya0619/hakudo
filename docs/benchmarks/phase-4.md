# Phase 4 comparison with MediaMTX for 1,000 viewers

[Reproduction steps](phase-4-method.md) · [Ranges for the main and recovery tests](phase-4/ranges.md) · [Additional pacing tests](phase-4-pacing.md) · [Evaluation criteria](../decisions/0007-performance-targets.md) · [Proposed conditions for the next tests](../decisions/0008-phase-5-scope.md)

In this report, myaku refers to [Hakudo before the rename](../decisions/0011-hakudo.md#historical-test-records).

**myaku met both the numerical targets and the stretch goal when the publisher sent 1 complete frame at a time and 1,000 viewers kept reading at normal speed.** With its default settings, myaku delivered the same video to everyone and reduced peak RSS by about 90% compared with the 2 MediaMTX v1.23.0 configurations we tested. The increase in RSS per viewer, CPU usage, and p99 relay latency were also lower.

**[When the publisher spaced packets apart](phase-4-pacing.md), myaku met both goals with even spacing over 5, 10, or 20 ms and with a 20 ms delay on the last packet alone.** myaku waits for a complete frame, which gives MediaMTX an advantage in delivering the first packet sooner. With even spacing over 30 ms, myaku delivered too few bytes on time. With consecutive individual writes and with even spacing over 15 or 25 ms, myaku met the targets against parallelism 1. The comparison with parallelism 2 was inconclusive.

[With 500 viewers](phase-4-pacing.md#where-did-the-result-reverse-at-500-viewers), both MediaMTX configurations had lower RTP p99 with even spacing over 25 or 30 ms and with a 20 ms delay on the last packet alone. The main results below use 1 write per frame.

**Slow readers change the outcome.** With the default myaku settings, all restricted viewers disconnected. In an experiment that kept connections open, the delivery rate for slow viewers was about 2 percentage points below MediaMTX. For viewers who stopped reading, delivery rates and disconnect counts improved, but an open connection did not guarantee video recovery. We propose keeping the default disconnect policy and prioritizing normal streaming for viewers that can reconnect.

## Conditions and how to read the results

On 2026-12-30 JST, we ran the relay on `127.0.0.1` on 1 Mac mini with an Apple M4 Pro. We used RTSP/TCP for 1 H.264 stream at 720p and 30 fps, with a target of 2 Mbit/s. Once everyone connected, we allowed a 4-second warm-up, measured for 20 seconds, and waited up to 2 seconds for remaining packets. We ran 1 trial at a time and reversed the order each round. Tables show medians over 5 trials, with ranges in brackets. CPU usage of 100% represents 1 core. The p99 measures the time from just before the publisher writes until the viewer finishes reading the RTP packet.

- `cut` uses the default settings of myaku built with Blood 0.0.26. The write queue limits are 128 entries, 128 KiB, and 250 ms. `resume` uses the same executable with [`--resync 1`](../relay.md#experimental-recovery-for-slow-viewers).
- `mtx1` and `mtx2` use the 2 configurations of the official MediaMTX binary selected in [Phase 2](phase-2.md). They set `GOMAXPROCS` to 1 and 2, respectively, with a queue of 64 entries and a 10-second write timeout. The servers differ in what counts as a queue entry and what happens when the queue fills. The comparison applies only to this workload and these settings.

## 1,000 normal viewers

[CPU and RSS by trial](phase-4/main/runs.csv) · [Viewer results](phase-4/main/viewers.csv) · [Recompute the verdicts](../../experiments/phase4/results.py)

In every trial with every configuration, **4,528,000 packets totaling 5,091,333,000 B** arrived within the 20-second measurement window. Counts of missing, duplicate, and out-of-order packets, unexpected disconnects, and server send failures were all 0. All packets also arrived in normal streams with 1, 10, 100, 250, and 500 viewers.

| Setting | Peak RSS (MiB) | Increase (KiB/viewer) | CPU (%) | p99 (ms) |
| --- | ---: | ---: | ---: | ---: |
| cut | 12.30 [12.28–12.30] | 10.30 [10.28–10.30] | 17.80 [16.96–18.10] | 12.85 [12.41–13.29] |
| resume | 12.30 [12.28–12.33] | 10.28 [10.28–10.31] | 17.84 [17.50–18.53] | 12.87 [12.42–13.36] |
| mtx1 | 124.95 [124.34–125.62] | 83.92 [83.33–84.88] | 56.12 [55.49–58.54] | 33.73 [32.44–37.50] |
| mtx2 | 124.41 [124.23–124.55] | 86.17 [84.97–86.79] | 115.28 [112.85–117.21] | 38.63 [37.03–42.13] |

The increase per viewer is the difference between median steady-state RSS at 1,000 viewers and at 1 viewer, divided by 999. The range uses the same calculation within each round. Peak RSS is the highest sample taken at roughly 100 ms intervals. It excludes OS socket memory.

- **Numerical targets met.** Compared with `mtx1` and `mtx2`, respectively, `cut` reduced peak RSS by 90.16% and 90.12% and the increase per viewer by 87.73% and 88.05%. The target for each was a 20% reduction. Both values were lower in all 5 pairs. CPU usage and p99 stayed within the 10% limit on regressions. `resume` also met these criteria.
- **Stretch goal met.** The same `cut` configuration had lower values on all 4 metrics at once. For each metric, the maximum for myaku fell below the minimum for both alternatives. The same held for `resume`. The ranges for `cut` and `resume` overlapped each other.

| Setting | Received (Mbit/s) | p50 (ms) | p95 (ms) | Lowest fraction received within 1 frame interval | Most missed by 1 viewer |
| --- | ---: | ---: | ---: | ---: | ---: |
| cut | 2,036.54 | 6.07 | 9.74 | 100% | 0 |
| resume | 2,036.54 | 6.01 | 9.68 | 100% | 0 |
| mtx1 | 2,036.53 | 10.03 | 19.07 | 97.17% | 0 |
| mtx2 | 2,036.54 | 12.92 | 23.31 | 96.18% | 0 |

We took the lowest on-time rate among viewers in each trial, then the minimum over 5 trials. We computed throughput from total bytes received by all viewers. At 5,091,333,000 B × 8 ÷ 20 seconds, this is about 2.037 Gbit/s. Because the input is fixed, small differences in actual measurement duration affect the reported throughput. We did not measure maximum capacity.

## Slow and stopped reads

For about 16 seconds, we limited 50 of the 1,000 viewers to about 32 KiB/s or stopped their reads completely. Viewers did not reconnect automatically. The denominator for their delivery rate was 1,132,000 packets over 5 trials, including drops and packets scheduled after a disconnect. Disconnects and server write timeouts can occur on the same connection, so we keep the counts separate. There were 0 other send failures.

| Reads | Setting | Restricted delivery rate | Disconnects / timeouts | p99 for 950 normal viewers (ms) | CPU (%) | Peak RSS (MiB) |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Slow | cut | 15.42% | 250 / 250 | 12.52 | 17.53 | 12.34 |
| Slow | resume | 40.61% | 0 / 0 | 12.96 | 17.90 | 12.38 |
| Slow | mtx1 | 42.53% | 0 / 0 | 48.84 | 55.81 | 126.19 |
| Slow | mtx2 | 42.91% | 0 / 0 | 38.04 | 108.95 | 125.91 |
| Stopped | cut | 15.42% | 250 / 250 | 12.40 | 17.50 | 12.34 |
| Stopped | resume | 35.14% | 0 / 0 | 12.80 | 17.95 | 12.36 |
| Stopped | mtx1 | 13.08% | 222 / 222 | 51.47 | 54.89 | 125.03 |
| Stopped | mtx2 | 13.34% | 219 / 219 | 37.53 | 107.71 | 124.83 |

The 950 normal viewers received all 4,301,600 packets within the measurement window in every trial with every setting. For the 2 myaku configurations, normal viewers' p99, server CPU usage, and peak RSS were at most 110% of the corresponding MediaMTX values. The [ADR 0007 evaluation](../decisions/0007-performance-targets.md#slow-viewers-stalled-viewers-and-reconnects) also includes the 50 restricted viewers.

- **The default disconnect policy missed the targets for both slow and stopped reads.** Normal viewers had good results, but more viewers disconnected than with either MediaMTX configuration. Slow viewers also had a lower delivery rate.
- **Keeping connections open missed the target for slow reads.** There were 0 disconnects, but delivery rates fell by 1.92 and 2.30 percentage points, beyond the allowance of 1 percentage point.
- **Keeping connections open met the packet criteria for stopped reads.** Delivery rates increased by 22.05 and 21.80 percentage points, and no viewers disconnected. We assessed separately whether viewers could decode fresh video after they resumed reading.

### Raising the queue limit to 512 entries

| Setting | Slow delivery rate | Slow disconnects | Peak RSS with slow reads (MiB) | Stopped delivery rate | Stopped disconnects |
| --- | ---: | ---: | ---: | ---: | ---: |
| cut | 15.42% | 250 | 32.88 | 15.42% | 250 |
| resume | 40.61% | 0 | 32.89 | 35.14% | 0 |
| mtx1 | 52.46% | 0 | 145.20 | 13.70% | 226 |
| mtx2 | 53.32% | 0 | 146.16 | 14.96% | 215 |

A longer queue raised the delivery rate for slow viewers on MediaMTX. In myaku the byte and age limits stayed in place, and the delivery rate did not change. Raising only the entry limit would require an extra reservation of 48 B × 384 slots per connection, so we ruled out this change.

### What happens when the send buffer changes?

In [supplementary tests](phase-4/buffer/viewers.csv), we added `--send-buffer` to `resume`. We ran 5 rounds separately from the main suite and retested MediaMTX over the same period. With both slow and stopped reads, normal viewers received 4,301,600 packets in every trial, with 0 missing packets or disconnects. Disconnect counts in the table are totals across trials for the 50 restricted viewers. We also saved the [ranges across all trials](phase-4/ranges.md#send-buffer-tests) for normal viewers' p99, CPU usage, and peak RSS.

| Setting | Slow delivery rate | Slow disconnects | Stopped delivery rate | Stopped disconnects | Normal p99 with slow reads (ms) | Peak RSS with slow reads (MiB) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| resume | 40.61% | 0 | 35.14% | 0 | 12.74 | 12.38 |
| snd64 | 38.85% | 0 | 33.55% | 0 | 12.68 | 12.38 |
| snd256 | 60.18% | 0 | 37.41% | 0 | 12.87 | 12.38 |
| mtx1 | 42.54% | 0 | 13.26% | 220 | 50.26 | 126.09 |
| mtx2 | 42.46% | 0 | 14.87% | 207 | 39.36 | 126.23 |

`snd256` met the packet criteria in both cases. In the first 16 seconds, the amount received per slow viewer was 496.0 KiB with `resume` and 497.2 KiB with `snd256`. In the final 4 seconds after normal reads resumed, the figures were 1,521.4 KiB and 2,495.6 KiB, respectively. These are medians of the trial totals divided by the number of viewers. Most of the additional data arrived after we lifted the restriction.

The [`SO_SNDBUF` values at connection time](phase-4/sockets.csv) were 146,988 B for `resume`, 65,536 B for `snd64`, and 262,144 B for `snd256`. Across 1,000 viewers, the difference between `snd256` and the default totals about 110 MiB. This is a difference in settings at connection time. We did not measure the difference in actual resident kernel memory. Process RSS alone cannot tell us the cost. Because the delivery rate includes old video, a decision on changing the setting also needs decoding results.

## Video recovery

For recovery, a viewer had to decode a frame correctly from the received RTP. We counted the first such frame sent after normal reads resumed. We matched frames decoded by FFmpeg 9.0.2 against SHA-256 hashes of the input. Playback of old video did not count as recovery. [Test method](phase-4-method.md#decoding-tests) · [Per-viewer records](phase-4/recovery/viewers.csv) · [Timing ranges and failures](phase-4/ranges.md#video-recovery)

We used a separate stream for this test. If a viewer detected a disconnect, it waited at least 100 ms after the later of read resumption and disconnect detection, then tried to reconnect once. Reconnect counts reflect actual attempts in this test. The receive code, CPU load, and receive buffer sizes also differed from the main suite.

### Resuming reads at 20 seconds

Each row covers 50 viewers × 5 trials. **In every condition, the data from all 250 viewer sessions yielded fresh frames.** We decoded during reception for 5 viewers per trial, 25 in total, and measured recovery time and lag behind the latest input at recovery. For the other 225 viewers, we recorded the data from each connection and decoded it later. Recovery time, lag, and stale frame count are medians of per-trial medians for viewers decoding live. We do not know recovery times for all 250 viewers.

| Reads | Setting | Reconnects | Matched through the end | Recovery (ms) | Lag behind latest input (ms) | Stale frames after resumption |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Slow | cut | 250 | 250 | 2,053 | 33 | 8 |
| Slow | resume | 0 | 250 | 320 | 300 | 69 |
| Slow | snd64 | 0 | 250 | 261 | 233 | 58 |
| Slow | snd256 | 0 | 239 | 2,051 | 33 | 200 |
| Slow | mtx1 | 0 | 246 | 453 | 400 | 48 |
| Slow | mtx2 (reference only) | 35 | 239 | 2,063 | 67 | 62 |
| Stopped | cut | 250 | 250 | 2,050 | 33 | 26 |
| Stopped | resume | 0 | 250 | 393 | 367 | 93 |
| Stopped | snd64 | 0 | 250 | 2,042 | 33 | 83 |
| Stopped | snd256 | 0 | 250 | 451 | 433 | 107 |
| Stopped | mtx1 | 250 | 250 | 2,061 | 33 | 23 |
| Stopped | mtx2 (reference only) | 229 | 250 | 2,076 | 67 | 17 |

- "Matched through the end" counts viewers for whom every frame matched in order from the first match through frame 719. With `cut`, everyone recovered at the IDR at frame 660 after 1 reconnect. When the initial connection closed mid-frame, the decoder sometimes produced an image during teardown that differed from the input. Every setting had 0 mismatches after reconnection.
- With `resume`, viewers recovered at frame 600 or 601. With `snd64` and stopped reads, all 250 viewers recorded a gap of 3,009 packets and a `bad cseq` warning. They could not decode frame 600 and recovered at frame 660. Even with an open connection, an unusable first IDR can make the wait as long as after a disconnect.
- With `snd256`, slow viewers received more data but decoded more stale frames and recovered later. For 11 viewers, fresh frames appeared but did not continue to match through the end. Continuous matches occurred for 14/25 viewers decoding live and 225/225 decoding afterward. We could not isolate the effect of the live decoding load. We summarize recovery time and lag separately. Even after a slow recovery, lag can be small if the first fresh frame is close to the latest input. We decided against a 256 KiB default send buffer.
- With `mtx2`, normal viewers missed 107,786 packets during warm-up in round 2 with stopped reads and 1,000 in round 4 with slow reads. Both counts exceeded the usual 950 missing initial SEI packets. Recovery time comparisons for these 2 conditions were inconclusive. We show all 5 trials for each. Even in the decoding streams, the normal group received all 4,301,600 packets in the measurement window every time. We also recorded [a separate interrupted series](phase-4-method.md#why-we-reran-the-decoding-tests).

### Delaying read resumption by 0.5 seconds

The 20-second mark coincides with a scheduled IDR. We kept the start of the pause fixed and ran [an additional test with reads resuming at 20.5 seconds](phase-4/late/viewers.csv). The stream ended at 24 seconds. We verified data received through 26 seconds. For the 5 viewers decoding live, we assessed frames output by the same 26-second deadline.

| Setting | Reconnects | Viewers who decoded fresh frames | Recovery (ms) | Viewers with sequence warnings |
| --- | ---: | ---: | ---: | ---: |
| cut | 250 | 250/250 | 1,551 | 0 |
| resume | 0 | 0/250 | — | 250 |
| snd64 | 0 | 0/250 | — | 250 |
| snd256 | 0 | 0/250 | — | 250 |
| mtx1 | 250 | 250/250 | 1,555 | 0 |
| mtx2 | 234 | 250/250 | 1,571 | 0 |

All 3 configurations that kept connections open [finished handing the IDR to the OS for all 50 viewers in every trial](phase-4/sockets.csv). We could not verify fresh video after reads resumed. The consecutive gaps were 3,387 RTP packets with `resume`, 3,459 with `snd64`, and 3,284 with `snd256`. If the last IDR is unusable, this input offers no further opportunity to recover. We do not know how long recovery would take if the stream continued. With `cut`, viewers decoded the IDR at frame 660 on a new connection.

**We will keep disconnection as the default and limit the option to keep connections open to experiments.** Keeping a connection open can shorten recovery, but the server cannot control when a viewer resumes reading. Connection and packet counts alone cannot tell us whether viewers can see video.

### Large jumps in sequence numbers

In a [diagnostic test that bypassed the relay](phase-4/gap.json), we decoded the same 212 frames, then resumed at a complete IDR. We kept the RTP packets in the same order after resumption and changed only their sequence numbers.

| RTP packets omitted | Resume frame | Matches with original sequence numbers | Matches with gap removed |
| ---: | ---: | ---: | ---: |
| 2,937 | 600 | 120/120 | 120/120 |
| 3,387 | 660 | 0/60 | 60/60 |

Omitting 3,387 packets creates a difference of 3,388 from the previous sequence number. Once reception stabilizes, the [FFmpeg 9.0.2 sequence check](https://github.com/FFmpeg/FFmpeg/blob/n9.0.2/libavformat/rtpdec.c#L234-L276) rejects the first jump if the difference is between 3,000 and 65,436 inclusive. It resynchronizes on the next consecutive packet. The [receive code](https://github.com/FFmpeg/FFmpeg/blob/n9.0.2/libavformat/rtpdec.c#L655-L661) reported `bad cseq` only in the 0/60 case. In this input, the first packet after resumption carried the first IDR fragment. Without it, the remaining fragments were insufficient to decode the frame. No further IDR arrived before the test ended.

We closed the sequence gap only in the comparison copy for this diagnostic. The [relay and main tests](../decisions/0006-mvp-scope.md) preserve all RTP bytes except the SSRC. The same number of missing packets may have different effects with other clients or inputs.

### Planned reconnection

In the [main reconnection test](phase-4/main/viewers.csv), only 1 of 100 viewers left. We measured the time from the `PLAY` response on reconnection to receipt of the first complete IDR. We excluded 293 packets sent during the absence and kept the wait for the IDR separate from the period starting with it.

| Setting | Missing / expected while waiting for IDR (each trial) | Received / expected from first complete IDR (each trial) | Time to IDR (ms) |
| --- | ---: | ---: | ---: |
| cut | 166 / 166 | 3,625 / 3,625 | 752.22 [751.13–754.19] |
| resume | 166 / 166 | 3,625 / 3,625 | 750.94 [748.68–753.23] |
| mtx1 | 0 / 166 | 3,625 / 3,625 | 754.74 [752.65–756.99] |
| mtx2 | 0 / 166 | 3,625 / 3,625 | 759.15 [755.68–760.36] |

myaku waits for the first complete IDR before sending. MediaMTX starts sending RTP before that IDR.

In the [separate decoding test for planned reconnections](phase-4/recovery/viewers.csv), all 480 frames from 240 through 719 matched the input in sequence for all 6 settings × 5 trials. Across the trials, the time from the start of reconnection to the first verified matching frame ranged from 788 to 809 ms.

## Effect of each change

We compared [batched writes](phase-4/batch/runs.csv) and [receive buffer allocation](phase-4/input/runs.csv) with 1,000 normal viewers, testing 1 change at a time. We alternated the before and after builds for 5 trials each. CPU usage of 100% represents 1 core, RSS is in MiB, and p99 is in ms. All 4,528,000 packets arrived in every trial without disconnects. Do not calculate differences between rows from different experiments.

| Test | Implementation | CPU (%) | Peak RSS | p99 |
| --- | --- | ---: | ---: | ---: |
| Batched writes | Phase 3 | 47.19 [46.74–48.07] | 30.55 [30.55–30.58] | 28.28 [27.36–28.41] |
| Batched writes | After change | 16.62 [16.07–17.44] | 30.58 [30.58–30.59] | 12.08 [11.99–12.52] |
| Receive buffer | Initial 16 KiB | 17.31 [16.54–17.45] | 30.58 [30.58–30.61] | 12.63 [12.15–12.75] |
| Receive buffer | Initial 2 KiB | 17.60 [16.64–18.31] | 12.30 [12.28–12.30] | 12.48 [11.62–13.29] |

### We adopted batched writes per frame

In a [profile from a separate stream](phase-4/profiles.json), the Phase 3 build used 8.74 seconds of system CPU time and 0.61 seconds of user CPU time in 20 seconds. Stack samples frequently showed `writev`. For 600 frames × 1,000 viewers in the measurement window, sending each RTP packet separately would take 4,528,000 sends. Sending by frame takes 600,000.

We changed the relay to [assemble each frame once and reuse it across viewers](../../server/stream.blood). The change adds up to 64 KiB of scratch space per stream and the cost of copying the frame into it. The relay uses the previous code path for large frames or when writes are queued. We tested channel changes and [where writes resume](../../server/queue_tests.blood) after a partial write across multiple packets.

In separate trials before and after the change, total UNIX system calls fell from 4,536,000 to 609,000. System CPU time fell from 8.74 seconds to 2.99 seconds. These counts include calls unrelated to sends. These results support the explanation that batching reduced work in the OS. They do not isolate the cost of copying or establish maximum streaming capacity.

### We adopted incremental receive buffer allocation

Viewers often send short control requests. Allocating the full 16 KiB header limit up front for everyone would take about 15.6 MiB for 1,000 viewers. We [reduced the initial allocation to 2 KiB](../../server/framing.blood) and allocate more space when a long request or RTCP arrives. Growth requires a copy. If the budget cannot cover both the old and new buffers, the relay closes the connection. We tested long control requests, fragmented RTCP, and budget exhaustion during growth.

The allocation in the default malloc zone reported by `vmmap` fell from 27.1 MiB to 10.0 MiB. Allocation granularity and residency also change, so the difference in RSS does not match the calculated savings. Trial ranges for CPU usage and p99 overlapped, leaving the differences inconclusive.

### Keeping connections open is optional

The [recovery code](../../server/resync.blood) checks available send capacity on macOS and drops only unsent frames. In preliminary tests, when reads resumed near an IDR, a few milliseconds could mean waiting 1 more GOP. We added a capacity recheck within the existing queue limits and deadlines. The limits on count, bytes, and time in the queue stayed the same.

The extra work consists of OS-specific queries, tracking partially written frames, and managing retry and recovery deadlines. In a separate test with 1,000 normal viewers, total UNIX system calls rose from 616,000 with the default settings to 688,000 with connections kept open. We verified [reference release and control response ordering](../../server/resync_tests.blood) and [resumption at an IDR and timeouts on real sockets](../../experiments/phase3/test_relay.py).

### Remaining costs and changes we ruled out

In a [separate trial](phase-4/profiles.json) with the final build and default settings, CPU time was 2.99 seconds in the system and 0.41 seconds in user space. Sending 30 frames per second to 1,000 viewers still takes about 30,000 writes per second with a write per frame. Waiting for multiple frames before writing would delay the first frame, so we prioritized p99 and ruled out that change.

The same observation recorded 4,219 context switches for myaku with default settings, 49,535 for MediaMTX at parallelism 1, and 266,405 at parallelism 2. We sampled each configuration once. The stack samples include waits and cannot isolate the cost of lock contention. In myaku, 1 event loop manages the connections. We found no evidence in this workload to justify parallelizing it or changing the approach. We did not measure total allocations or copies.

## Regression tests after optimization

We reran the [Phase 3 live streaming and load tests](../development.md#check-real-clients-and-the-load-generator-on-a-mac-mini) using the main suite's executable and default settings.

- When [2 FFplay clients joined midstream](phase-4/regression/playback.json), each client's checksums for 180 frames matched direct decoding of the input. We ran [reconnection after planned departures, slow reads, and stopped reads](phase-4/regression/recovery.json) 3 times each. In all 9 trials, video returned on the first FFplay launch after a 100 ms wait.
- Across the [9 load test conditions](phase-4/regression/load.json), all 452,800 packets reached the 100 normal viewers. Viewers joining midstream or reconnecting missed no packets starting with the first complete IDR. When 5 of 100 viewers slowed or stopped their reads, all 5 disconnected at the queue deadline in both cases. The other 95 viewers received all 430,160 packets.
- The [required checks](../development.md#required-pr-and-ci-checks) passed, including 52 Blood tests, 76 Python tests, and Go static analysis and race detection. All Blood tests also passed in release mode with `--asan`, `--ubsan`, `--guard`, and `--guard=underflow` enabled separately. The rebuilt executable's SHA-256 matched the main suite's, and its only dynamic dependency was `/usr/lib/libSystem.B.dylib`.

## Measurement validity and limits

Across the 220 [main trials](phase-4/main/metadata.json), normal viewers received all 521,625,600 packets before drain. We took 187 to 197 server CPU and RSS samples per trial. The longest sampling interval was 113.25 ms. Load generator CPU usage peaked at 134.60% (about 1.35 cores). The highest trial average across all cores was 27.68%. The largest send delay was 14.81 ms. All trials met the [measurement criteria](phase-4-method.md#evaluate-delivery-quality-and-load). A single thread could still have stalled briefly.

- In the [initial 220 trials](phase-4/initial/runs.csv), normal viewers also missed no packets. At 1,000 viewers, `cut` recorded peak RSS of 12.30 MiB, an increase of 10.28 KiB per viewer, CPU usage of 17.48%, and p99 of 12.92 ms. It met the numerical targets and stretch goal. For `resume`, [a send delay of 117.607 ms](phase-4-method.md#initial-runs-and-rerun) in 1 trial with 100 viewers made the initial verdict inconclusive. We reran all conditions without replacing individual trials and did not observe the same delay again. Its cause remains unknown.
- During the 4 seconds before measurement, each normal viewer on MediaMTX missed 1 packet. It was the [same initial SEI as in Phase 2](phase-2-method.md#metric-definitions). With myaku the count was 0. Over the full stream in every trial with 1,000 normal viewers, the group received 3,000 RTCP blocks on MediaMTX (maximum 28 B) and 2,000 on myaku (maximum 48 B). We recorded these separately from RTP volume and included their processing cost in CPU usage.
- In every myaku trial, the file descriptor count returned to the listening baseline at the end of the stream. At shutdown, connections, references, payloads, queued entries, and reservations all totaled 0. These short tests set up connections sequentially before streaming. Long-term stability with many simultaneous joins or viewer churn remains untested.
- Sending and receiving on the same Mac also consume CPU and memory. These results do not generalize to a LAN, real network links, other operating systems or codecs, audio, multiple streams, authentication, or encryption. The [proposed conditions for the next tests](../decisions/0008-phase-5-scope.md) call for a decision on whether to proceed.

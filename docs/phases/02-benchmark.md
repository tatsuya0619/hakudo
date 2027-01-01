# Phase 2. MediaMTX baseline and MVP requirements

[Roadmap](../roadmap.md) · [Project status](../status.md)

[Phase 2 results](../benchmarks/phase-2.md) · [Methods and reproduction steps](../benchmarks/phase-2-method.md) · [MVP scope](../decisions/0006-mvp-scope.md) · [Performance targets](../decisions/0007-performance-targets.md)

## Goal

Establish a reproducible MediaMTX baseline on the Mac mini. Choose the metrics to improve in Hakudo and the minimum implementation needed for comparison.

## Measurement scope

Use only IPv4 loopback on the Mac mini. Publish 1 H.264 video track on 1 path without re-encoding, using RTSP 1.0 with interleaved media over plaintext TCP. Set FFmpeg's `-pkt_size 1200` for primary runs. Separate normal streaming, slow and stalled readers, midstream joins, and reconnections. Check decoding at the default packet size separately.

## Work and decisions

- **Must** · Record the MediaMTX version and settings, OS, CPU, memory, load generator, sending and receiving hosts, and localhost or LAN setup. Fix the resolution, bit rate, frame rate (FPS), keyframe interval (GOP), and transport.
- **Must** · Count publishers, streams, and viewers separately. Increase the load in stages, starting with candidate counts of 1, 10, 100, and 1,000 viewers for 1 publisher. Keep trials with slow viewers or reconnections separate from normal runs.
- **Must** · Define the start and end of each latency measurement, how to match packets, and the clock error. Distinguish time inside the server, relay latency, and time until playback. Report p50, p95, and p99 for the interval under comparison alongside missing packet and disconnection counts.
- **Must** · Define the denominator for CPU utilization, steady-state and peak RSS, additional RSS per connection, and the units and aggregation windows for send and receive throughput. Record warm-up time, measurement duration, trial count, and how to handle variation.
- **Must** · Stop other heavy workloads. Check the load generator's CPU, network interface, file descriptor limits, and other constraints. If the measurement system saturates first, leave server capacity undetermined.
- **Should** · Check whether multiple publishers or a LAN change the trend. Consider storage formats and how to handle outliers in scheduled measurements.
- **Later** · Decide on scheduled runs and automatic merging separately after verifying reproducibility and permissions.

## Deliverables and exit criteria

Record procedures, commands, settings, results, and limitations in `docs/benchmarks/`. Repeat measurements to explain variation. Use the baseline to choose priority metrics, numerical targets, and acceptable changes in other metrics.

Record the MVP scope, exclusions, expected behavior on connection and disconnection, and pass criteria in an ADR. The proposed relay accepts H.264 from FFmpeg, interleaves RTP and RTCP on the RTSP control connection, and forwards to multiple FFplay viewers without re-encoding.

## Results and deferred work

- We tested normal, slow, and stalled readers, midstream joins, and reconnections. Controls covered direct delivery and changes in parallelism. We [varied viewer counts with adjusted settings](../benchmarks/phase-2-scale/phase-2.json) to compare incremental memory use. We also [compared parallelism 1 and 2](../benchmarks/phase-2-paired/phase-2.json) for CPU use and latency with normal, slow, and stalled readers. The [measurement report](../benchmarks/phase-2.md) records the evidence for our decisions.
- We deferred multiple publishers to isolate the effects of viewer count and stream count. Revisit this after Phase 4 checks the single-stream case and we consider broader use cases. LAN tests fall outside [ADR 0001](../decisions/0001-use-blood.md). Before measuring across machines, agree on network exposure and clock synchronization.
- The initial format uses JSON for conditions and inputs and CSV for trials and receiver groups. For scheduled runs, separate versions, environment details, and raw data by run. Keep trials that miss the [criteria](../benchmarks/phase-2-method.md) and explain why. Use the Phase 4 repeat measurements to decide separately on scheduling and automatic merging.

## Next steps and unresolved issues

Agree on performance targets and MVP requirements before Phase 3. If the baseline is unstable, revise the method and retry. Revisit the relevant ADRs if assumptions about the Phase 1 design or dependencies change.

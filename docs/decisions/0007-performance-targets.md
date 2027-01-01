# ADR 0007. Reduce memory use at 1,000 viewers while maintaining latency and delivery

**Accepted on 2026-12-30 JST** · [Phase 2 results](../benchmarks/phase-2.md) · [MVP scope](0006-mvp-scope.md)

## Context

[Our goal](../vision.md) is to keep memory use and latency low when many viewers receive the same video. With MediaMTX v1.23.0 and 1,000 viewers, changing Go parallelism made a large difference to the results. Shorter queues also reduced memory use. To assess the value of Hakudo, we need to compare it with what MediaMTX can achieve through configuration alone.

## Options

| Priority | Example target | Considerations |
| --- | --- | --- |
| **Memory** | Reduce peak RSS and the increase per connection by 20% each | We can test whether [bounded send queues](0004-buffer-management.md) limit memory growth as viewer count increases. Reducing fixed costs alone would fall short. |
| Latency | Deliver 99% of RTP packets within one frame interval at 30 fps (33.33 ms) | The target corresponds to the video frame interval and lets us check delivery. Scheduling by the load generator and the OS can affect the result. |
| CPU | Use 20% less CPU time than MediaMTX at parallelism 1 | We can evaluate how the relay batches writes. For some uses, higher p99 can outweigh CPU savings. |

## Phase 4 evaluation

The main [Phase 4](../phases/04-optimization.md) test uses the same Mac mini, 1 publisher, 1 path, H.264 at 720p and 30 fps, RTSP/TCP, and 1,000 normal viewers. Follow the [benchmark procedure](../benchmarks/phase-2-method.md). Set `writeQueueSize=64` and `writeTimeout=10s` for MediaMTX and `GOMAXPROCS=14` for the load generator. Use the same settings for runs with 1 viewer.

**Keep both comparison configurations.** With `GOMAXPROCS=2` on the server, p99 for normal viewers remained stable even when some viewers stopped reading. With `GOMAXPROCS=1`, CPU usage was lower during normal streaming. Based on the [alternating runs](../benchmarks/phase-2-paired/phase-2-runs.csv), apply the criteria below separately to each level of parallelism.

### Prerequisites

- Deliver the same content to all viewers in every run. Across the 4,528,000 steady-state packets, require 0 missing, duplicate, or out-of-order packets, unintended disconnects, or server-side send failures.
- In every run, viewers must receive at least 99.9% of the expected bytes before the drain period. For 1,000 viewers, that means at least 5,086,241,667 B of 5,091,333,000 B in 20 seconds. Deliver the rest within 2 seconds.

### Example numerical targets

Each arrow starts at a MediaMTX value based on the median of [5 pairs of alternating runs in the same period](../benchmarks/phase-2-paired/phase-2-viewers.csv). It points to the corresponding example target for Hakudo. We rounded after calculation. CPU usage of 100% represents 1 core. For Phase 4, evaluate ratios against fresh baselines measured alongside Hakudo.

| Metric | Target | Against parallelism 1 | Against parallelism 2 |
| --- | --- | ---: | ---: |
| Peak RSS (MiB) | Reduce by at least 20% | 125.1 → at most 100.1 | 125.3 → at most 100.2 |
| Increase in steady-state RSS (KiB per viewer) | Reduce by at least 20% | 84.8 → at most 67.8 | 84.0 → at most 67.2 |
| p99 relay latency (ms) | Increase by at most 10% | 31.96 → at most 35.15 | 35.71 → at most 39.28 |
| CPU usage (%) | Increase by at most 10% | 54.4 → at most 59.8 | 110.3 → at most 121.4 |

If Hakudo meets the targets against only one configuration, report which configuration and which metrics it maintained. If it meets them against both, report a memory advantage over the 2 configurations tested.

We chose 20% to exceed both run-to-run variation and the change in peak RSS from adjusting queue length alone. A reduction of that size warrants considering the cost of maintaining a dedicated implementation. We allow a 10% increase in other metrics in exchange for lower memory use. The 99.9% target allows for a small number of late arrivals at the end of each run. These values express our criteria only. They have no basis in an external standard or a test of statistical significance.

### The stretch goal is to outperform MediaMTX on every metric at once

Use one Hakudo build and configuration under the main conditions above. Against MediaMTX at both parallelism 1 and 2, **reduce peak RSS, the increase in steady-state RSS, CPU usage, and p99 relay latency**. Check correctness and delivery first. In tests with slow or stalled viewers, exclude results that violate the delivery rate or disconnect criteria below from any claim of improvement.

In Phase 4, report separately whether Hakudo met the numerical targets and whether it outperformed MediaMTX on every metric. For example, a 20% reduction in each memory metric with a 5% increase in CPU usage stays within the CPU allowance but misses the stretch goal. Leave a metric undecided if variation between runs obscures the difference. The next phase can proceed even if we miss the stretch goal.

### Variability and other configurations

- In Phase 4, use the official MediaMTX binary and a Hakudo release build. For each comparison configuration, measure at least 5 pairs with the same input. Alternate which server runs first in each pair. If conditions change, rerun both servers. Keep the comparison configurations fixed after seeing the results.
- Report the median, minimum, and maximum across runs for each condition. To calculate the increase per connection, subtract median steady-state RSS at 1 viewer from the median at 1,000 viewers and divide by 999. Both peak RSS and the increase must meet their targets. Both must also be lower in at least 80% of all pairs. For each pair, divide the difference between steady-state RSS at 1,000 viewers and 1 viewer by 999. If variation obscures the difference, defer the verdict, investigate, and repeat all conditions.
- Apply the p99 and delivery criteria to the normal viewer group as a whole. Aggregate values can hide persistent delays for a few viewers. In Phase 3, add per-viewer summaries to the same input and receiver checks. Also report the lowest fraction of packets delivered within 1/30 second to any viewer and the highest missing packet count for any viewer.
- Evaluate correctness and delivery first. If packets are missing, the measurement system saturates, or timestamps disagree, retain the result. A favorable p99 for packets that arrived is insufficient to pass. If the comparison server fails, also report the difference at a viewer count both servers can serve correctly. Defer the ratio verdict at 1,000 viewers.
- Also test 1, 10, 100, 250, and 500 viewers. Require normal streaming to meet the correctness and delivery criteria at each count. Limit claims of improvement under the main conditions to the viewer count and settings tested.

### Slow viewers, stalled viewers, and reconnects

Make 50 of 1,000 viewers read slowly or stop reading. Apply the same correctness, delivery, and p99 criteria to the 950 normal viewers. Peak RSS and CPU usage must stay within 10% above MediaMTX under the same mixed load.

Match server sessions to viewer groups when counting send failures. Exclude failures for slow or stalled viewers when evaluating the impact on normal viewers. If the groups cannot be distinguished, defer that verdict. Report server timeouts and receiver disconnects separately without adding them together.

Disable automatic reconnects in the main benchmark. Run the same number of trials for slow and stalled viewers. For each condition, divide the total packets received by the 50 affected viewers across all runs by their total expected packets. Include the 2-second drain in the numerator. Keep packets scheduled after a disconnect in the denominator. For disconnects, compare the sum of receiver-side `Cuts` across all runs. Also report delivery to slow viewers with a queue of 512 items. **Make no claim of improvement under mixed load if the delivery rate falls by more than 1 percentage point or if there is even 1 extra disconnect.** If early disconnects improve results for normal viewers, state the cost to the affected viewers and compare [dropping whole frames and resuming](0004-buffer-management.md).

Test recovery after a disconnect separately, with the same wait and retry limit on both servers. Record reconnect attempts, time until decoding resumes, and the number of viewers who fail to resume. For planned reconnects, verify successful decoding and 0 missing packets starting at the first complete input IDR.

## Consequences and when to revisit

To complete [Phase 3](../phases/03-mvp.md), verify functionality and ensure the comparison procedures match. Test the numerical targets in Phase 4. If Hakudo falls short, examine CPU saturation, write counts, queues, fixed costs, and allocations per connection. If tuning eliminates the difference or we cannot maintain delivery quality, compare narrowing the use case, redesigning the relay, and continuing to use MediaMTX.

## Phase 4 results

The [comparison with fresh baselines](../benchmarks/phase-4.md) and [ranges by condition](../benchmarks/phase-4/ranges.md) report separate verdicts for the numerical targets, the stretch goal across all metrics, and mixed loads. The [Phase 5 test criteria](0008-phase-5-scope.md) assess long runs and video recovery separately.

We repeated the comparison after [changing the connection limit](0009-connection-limits.md). The [initial results and rerun](../benchmarks/phase-5-comparison.md) include conditions where drops during warmup prevented a verdict, plus differences at 500 viewers, where both servers delivered correctly.

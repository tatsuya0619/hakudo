# Phase 4. Comparison and optimization

[Roadmap](../roadmap.md) · [Project status](../status.md)

## Goal

Identify which loads expose Hakudo's strengths and limitations. Decide whether further optimization is worthwhile and which use cases to prioritize.

## Work and decisions

- **Must** · Measure MediaMTX and Hakudo one at a time under [Phase 2](02-benchmark.md) conditions. Record differences in versions or environment. Repeat the baseline if needed.
- **Must** · Compare CPU use, memory, throughput, latency distributions, missing packets, and disconnections. Report the [ADR 0007](../decisions/0007-performance-targets.md) numerical targets separately from the stretch goal of beating MediaMTX on every metric at once. Check whether any p99 improvement comes solely from disconnecting slow viewers.
- **Must** · Try [keeping slow viewers connected and resuming video at the next IDR frame](#recovery-after-slow-or-stalled-reads). Compare all 3 approaches under the same conditions, including the current disconnect policy and MediaMTX.
- **Must** · Use CPU and memory profiles to narrow down potential improvements. For each change, record the hypothesis, results before and after, regression tests, and maintenance cost. Decide whether to keep it.
- **Should** · Inspect system calls, allocations and copies per packet, lock contention, and context switches as needed. Assess the portability cost of OS-specific optimizations.
- **Later** · Consider a different architecture or target platform once we can explain what limits further gains and why another approach is worth trying.

## Recovery after slow or stalled reads

In [Phase 3](../benchmarks/phase-3.md#the-5-viewers-with-restricted-reads), all 5 affected viewers disconnected in both the slow and stalled cases. Find out whether viewers can catch up to live video without reconnecting once they resume normal reads.

- **Proposed behavior** · For a connection that reaches a [send queue limit](../decisions/0004-buffer-management.md), discard old, unsent video in whole frames and release the corresponding references to shared buffers. Leave other connections alone. Finish any partially written interleaved block. Once writes can resume, start video at the next complete IDR frame. If dropping frames cannot keep the queue within limits, close the connection and log the reason.
- **Comparison** · Run separate trials in which 50 of 1,000 viewers slow down or stop reading. Disable automatic reconnection in the main measurement. Include dropped packets and data scheduled after disconnection in the delivery rate denominator. Test reconnection separately.
- **Recovery** · Measure the time from resuming normal reads to the first correct decode of a frame that entered the relay after that point. Exclude old frames in OS buffers. Record how many seconds the decoded frame trails the latest input and how many viewers fail to recover.
- **Decision** · Apply the [ADR 0007 criteria](../decisions/0007-performance-targets.md#slow-viewers-stalled-viewers-and-reconnects). Compare delivery rates and disconnections for the 50 affected viewers, data received and p99 for the 950 normal viewers, and server CPU and peak RSS. Include recovery success and time in the decision. Record the choice and reasons in the comparison table.

## Deliverables and exit criteria

Keep comparison tables, reproduction steps, change history, and measurement limitations in `docs/benchmarks/`. Explain which goals we met, the conditions that reproduce an advantage, and the weaknesses. If we meet the goals or gains fall within measurement noise, reassess the cost and benefit of further optimization.

## Next steps and unresolved issues

If we continue, agree on the priority use case, test conditions, and tolerances for Phase 5. If the benefit is unclear, weigh further tests, a design or use case change, and stopping. Document the choice in an ADR. Record missed targets as results too.

## Review materials

[Comparison and decisions by change](../benchmarks/phase-4.md) · [Reproduction steps and measurement limits](../benchmarks/phase-4-method.md) · [Trial ranges and decoding results](../benchmarks/phase-4/ranges.md) · [Additional tests of packet timing within a frame](../benchmarks/phase-4-pacing.md)

[ADR 0008](../decisions/0008-phase-5-scope.md) explains why we focused on normal streaming, what remains unresolved for persistent connections, and the proposed Phase 5 loads, durations, and tolerances.

# Goals for Hakudo

How low can memory use and latency stay as more viewers join a live stream? We are building a relay in Blood and comparing it with MediaMTX to find out.

## Hypotheses

- [MediaMTX already shares queued RTP packets](research/mediamtx.md). Passing a connection-specific header and a shared payload separately to the TCP send operation can avoid a copy per viewer. We want to know whether this reduces CPU use.
- [Limits on queued items, bytes, time in the queue, and memory per stream](decisions/0004-buffer-management.md) may contain memory growth and protect other viewers from delays when a few connections slow down. We also check how much viewers receive, which packets they miss, when they disconnect, and whether they can reconnect.

## How we evaluate the relay

Use the same Mac mini, video input, transport, and connection count for both servers. Track how memory grows with the number of connections. Use the 99th percentile (p99) to track the high end of the latency distribution. Record CPU use, throughput, and long-term stability as well.

**Our stretch goal is to beat MediaMTX on memory use, CPU use, and p99 relay latency at the same time while delivering the same video at the same quality to the same number of viewers.** Compare both peak resident set size (RSS) and the increase in steady-state RSS per viewer. Improvements that cost more missed deliveries or disconnections do not count.

[ADR 0007](decisions/0007-performance-targets.md) defines the numerical targets for Phase 4 and a separate test for the stretch goal. Document the conditions needed to reproduce each result, including results that contradict our hypotheses.

## Dependencies and distribution

[ADR 0005](decisions/0005-dependencies.md) requires the plaintext relay to run on the target Mac with only Hakudo and standard OS facilities. [ADR 0010](decisions/0010-oss-distribution.md) adopts the MIT license and a single executable for Mac distribution. Only `hakudo` is needed to start the local server. [ADR 0017](decisions/0017-protected-access.md) uses static OpenSSL so that the same build handles [protected access](protected-access.md) with operator-supplied credentials and grants. Include instructions, the license and required notices with any distribution.

The development machine met both runtime requirements in [Phase 3](benchmarks/phase-3.md) and [Phase 5](release.md#distribution-checks-on-the-development-machine). So did the [MacBook Air build](benchmarks/phase-5-macbook.md#build-and-runtime-dependencies). We still need to check a machine without development tools. [Source publication and the v0.1.0 release](release.md) are separate decisions.

For authenticated connections, measure the extra cost of a TLS session per viewer on the same executable. Keep plaintext and encrypted results separate. A relative claim about MediaMTX requires equivalent transport, authentication and delivery on both servers.

## Decisions informed by measurements

The [Phase 2 baseline](benchmarks/phase-2.md) informed the [minimum viable product (MVP) scope](decisions/0006-mvp-scope.md) and [performance targets](decisions/0007-performance-targets.md). In the [Phase 4 comparison](benchmarks/phase-4.md), batching each frame once for multiple viewers reduced TCP send calls and CPU time. Keeping a slow viewer connected did not guarantee that video resumed. [Phase 5](decisions/0008-phase-5-scope.md) prioritizes viewers that can read at the normal rate and reconnect after a disconnection.

## What Phase 5 should make possible

Someone outside the development team should be able to try the relay on a supported machine and judge whether it fits their use case.

- Users can follow the instructions to build and start Hakudo, then run sample commands to relay video from one publisher to multiple viewers. They can find the supported environments and known limits.
- Viewers can disconnect and reconnect. Automated tests show that other viewers keep receiving video when a connection ends unexpectedly or a client sends invalid input.
- Evaluators can repeat the MediaMTX comparison, compare performance at different connection counts, and observe the relay over a long run. Developers can repeat the tests before and after a change to detect regressions.

We have [results from the development machine](benchmarks/phase-5.md) and [instructions for a fresh environment](release.md). Limit trials to conditions verified on the development machine until someone outside the team reproduces the build, playback, and comparison on another Mac.

[Roadmap](roadmap.md) · [Project status](status.md)

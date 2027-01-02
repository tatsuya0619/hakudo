# Development roadmap

[Project status](status.md) · [Goals](vision.md) · [Development guide](development.md)

After approving the [initial design](research/index.md), we used the [Phase 2 measurements](benchmarks/phase-2.md) to agree on the [MVP scope](decisions/0006-mvp-scope.md) and [performance targets](decisions/0007-performance-targets.md). We completed the [Phase 3 implementation and checks](benchmarks/phase-3.md) and the [Phase 4 comparison](benchmarks/phase-4.md).

We [removed the fixed connection limit](decisions/0009-connection-limits.md) and verified that connection count and memory budget can each limit admission independently. The [Phase 5 stability tests](benchmarks/phase-5.md) met the [criteria](decisions/0008-phase-5-scope.md) for 2 hours of continuous streaming, viewer turnover, slow readers, and stalled readers.

We chose [MIT licensing and single-binary distribution](decisions/0010-oss-distribution.md) and [renamed the project Hakudo](decisions/0011-hakudo.md). [Nix and CI](decisions/0012-nix-ci.md) cover [builds and decoded video checks on Mac and Linux](decisions/0013-linux-playback.md). Ubuntu also tests the [static build](decisions/0014-linux-static.md). We [verified the source import](release.md#source-import) in a fresh repository.

## Next steps

We [published the source](release.md#source-publication) on 2027-01-02 JST. We completed the [Phase 6 compatibility checks](benchmarks/phase-6.md). The [current relay](relay.md) handles independent local streams with one H.264 track per path. The order below is agreed. Each phase starts with its own plan and ends with a review of the evidence before we start the next one.

| Phase | What changes | What to verify before moving on |
| --- | --- | --- |
| [7. Multiple streams](phases/07-multiple-streams.md) | Serve independent paths in one process. Keep publisher ownership, viewers and queues separate per path. Design the path and session model so a stream can later carry multiple tracks. | Stop one publisher, stall one viewer and exhaust one path's budget without interrupting other paths. Compare the two workloads below and review how to share process memory. |
| 8. LAN access, authentication and monitoring | Keep loopback as the default. Define who may publish and watch each path, how to protect credentials and traffic, and which per-path counters to expose. | Review access control and transport security before enabling off-host use. Test allowed and denied clients and check that operators can identify a stalled path without sensitive log data. |
| 9. Audio | Relay audio alongside H.264. Start with AAC and evaluate Opus. Give each track its own RTP and RTCP state. | Test audio and video together on join, after loss and on reconnect. Measure synchronization and drift over a long run. Keep video-only playback working. |
| 10. RTSP pull and H.265 | Let Hakudo connect to an upstream RTSP source. Evaluate H.265 forwarding separately from the new source mode. | Test upstream loss and reconnect, then verify H.265 decoding and H.264 compatibility independently. Reassess scope and operating limits. |

The [Phase 7 comparison](benchmarks/phase-7.md) uses one stream with 1,000 viewers and 100 streams with 10 viewers each. Including publishers, these need 1,001 and 1,100 connections. Both runs use [the same limits](development.md#set-connection-and-memory-limits) of 1,100 connections, 32 MiB per path and 128 MiB for the process. Review [path ownership and admission](decisions/0016-multiple-streams.md) before Phase 8.

**Binary distribution remains on hold.** The owner decides separately whether to release v0.1.0 after reviewing platforms, practical use and [distribution requirements](release.md#decisions-before-distribution).

## Phase history

The phase plans explain the work and the decisions behind the current scope.

| Phase | Main work | Decision at the end |
| --- | --- | --- |
| [0. Project setup](phases/00-foundation.md) | Set development and handoff rules. | Who decides what, and which questions should we study first? |
| [1. Technical research](phases/01-research.md) | Try Blood and study MediaMTX and the relay protocols. | Should we use Blood? Choose a process model, concurrency model, buffer strategy, dependencies, and distribution goals. |
| [2. Baseline](phases/02-benchmark.md) | Measure MediaMTX on the Mac mini. | What should improve, and under which conditions? Set performance targets and define the minimum viable product (MVP). |
| [3. MVP](phases/03-mvp.md) | Test video forwarding and failure handling. | Does the relay work correctly, and can we compare the servers under the same conditions? |
| [4. Comparison and optimization](phases/04-optimization.md) | Compare Hakudo with MediaMTX and measure each change. Try keeping slow viewers connected and resuming at the next IDR frame. | Which use cases should we prioritize? Decide whether to continue, redesign, test further, or stop. |
| [5. Stability and quality](phases/05-release.md) | Test long runs and distribution under the [agreed loads and tolerances](decisions/0008-phase-5-scope.md). Write instructions for first-time users. | Which source files should we publish? Decide on v0.1.0 separately. |
| [6. H.264 compatibility and diagnostics](phases/06-h264-compatibility.md) | Check B-frames, default FFmpeg packet sizes and dynamic RTP payload types. Explain rejected input in the server log. | Keep one H.264 track per publisher and [use the validated defaults](decisions/0015-h264-compatibility.md). |

## How to read a phase plan

- **Must** items are required to complete the phase. If an item remains open, describe the gap and alternatives. Discuss changing the scope or stopping.
- **Should** items merit consideration by default. If deferred, record why and when to revisit them.
- **Later** items are candidates for future work. They fall outside the current exit criteria.

Include sources and reproduction steps with research findings. For major decisions, write an architecture decision record (ADR) in `docs/decisions/`. Explain the choice, why alternatives fell short, and when to reconsider. Update the relevant plan and [status](status.md) as plans and results change.

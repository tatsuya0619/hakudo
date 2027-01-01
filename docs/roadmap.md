# Development roadmap

[Project status](status.md) · [Goals](vision.md) · [Development guide](development.md)

Each phase links to its plan. After approving the [initial design](research/index.md), we used the [Phase 2 measurements](benchmarks/phase-2.md) to agree on the [MVP scope](decisions/0006-mvp-scope.md) and [performance targets](decisions/0007-performance-targets.md). We completed the [Phase 3 implementation and checks](benchmarks/phase-3.md) and the [Phase 4 comparison](benchmarks/phase-4.md).

We [removed the fixed connection limit](decisions/0009-connection-limits.md) and verified that connection count and memory budget can each limit admission independently. The [Phase 5 stability tests](benchmarks/phase-5.md) met the [criteria](decisions/0008-phase-5-scope.md) for 2 hours of continuous streaming, viewer turnover, slow readers, and stalled readers.

We chose [MIT licensing and single-binary distribution](decisions/0010-oss-distribution.md) and [renamed the project Hakudo](decisions/0011-hakudo.md). [Nix and CI](decisions/0012-nix-ci.md) cover [builds and decoded video checks on Mac and Linux](decisions/0013-linux-playback.md). Ubuntu also tests the [static build](decisions/0014-linux-static.md). We [verified the source import](release.md#source-import) in a fresh repository.

## Next steps

Our first priority is [source publication](release.md#before-publishing-the-source). The [current relay](relay.md) accepts one stream per process on the local machine. We plan to evaluate the following changes in order.

1. **Multiple streams.** Allow independent paths in one process. Verify that the other paths keep running when a viewer stalls or a publisher disconnects. Compare one stream with 1,000 viewers against 100 streams with 10 viewers each. The second case needs 1,100 TCP connections including publishers. Use the same [connection and memory limits](development.md#set-connection-and-memory-limits) for both runs. Set `--max-connections` above the default of 1,024 to fit all 1,100 connections.
2. **LAN access and authentication.** Define who may publish and watch each path. Review access controls and transport security before accepting connections from other machines. Keep loopback as the default.
3. **Audio.** Test audio and video together, including synchronization when viewers join or reconnect.
4. **Binary distribution.** Reassess practical use, target platforms, and the [release criteria](release.md#decisions-before-distribution). The owner decides separately whether to distribute v0.1.0.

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

## How to read a phase plan

- **Must** items are required to complete the phase. If an item remains open, describe the gap and alternatives. Discuss changing the scope or stopping.
- **Should** items merit consideration by default. If deferred, record why and when to revisit them.
- **Later** items are candidates for future work. They fall outside the current exit criteria.

Include sources and reproduction steps with research findings. For major decisions, write an architecture decision record (ADR) in `docs/decisions/`. Explain the choice, why alternatives fell short, and when to reconsider. Update the relevant plan and [status](status.md) as plans and results change.

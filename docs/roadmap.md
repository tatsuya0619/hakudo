# Development roadmap

[Project status](status.md) · [Goals](vision.md) · [Development guide](development.md)

After approving the [initial design](research/index.md), we used the [Phase 2 measurements](benchmarks/phase-2.md) to agree on the [MVP scope](decisions/0006-mvp-scope.md) and [performance targets](decisions/0007-performance-targets.md). We completed the [Phase 3 implementation and checks](benchmarks/phase-3.md) and the [Phase 4 comparison](benchmarks/phase-4.md).

We [removed the fixed connection limit](decisions/0009-connection-limits.md) and verified that connection count and memory budget can each limit admission independently. The [Phase 5 stability tests](benchmarks/phase-5.md) met the [criteria](decisions/0008-phase-5-scope.md) for 2 hours of continuous streaming, viewer turnover, slow readers, and stalled readers.

We chose [MIT licensing and single-binary distribution](decisions/0010-oss-distribution.md) and [renamed the project Hakudo](decisions/0011-hakudo.md). [Nix and CI](decisions/0012-nix-ci.md) cover [builds and decoded video checks on Mac and Linux](decisions/0013-linux-playback.md). Ubuntu first added a [separate static build](decisions/0014-linux-static.md). [Phase 8](decisions/0017-protected-access.md) uses a single static Linux executable. We [verified the source import](release.md#source-import) in a fresh repository.

We [published the source](release.md#source-publication) on 2027-01-02 JST and completed the [Phase 6 compatibility checks](benchmarks/phase-6.md). [Phase 7](phases/07-multiple-streams.md) added independent local streams with one H.264 track per path. We checked [path ownership and admission](decisions/0016-multiple-streams.md) and [compared one stream with 1,000 viewers against 100 streams with 10 viewers each](benchmarks/phase-7.md). [Phase 8](phases/08-protected-access.md) added opt-in [mutual TLS and path grants](protected-access.md) with static OpenSSL. We checked [authentication, stream health and delivery](benchmarks/phase-8.md).

## Next steps

The second part of Phase 10 adds H.265 to both source modes. Review interoperability and the supported camera settings before expanding the scope. Upstream authentication and encryption need a separate PR.

| Phase | What changes | What to verify before moving on |
| --- | --- | --- |
| [10. H.265](phases/10-h265.md) | Share RTP delivery, queues and clocks across codecs. Relay one fixed H.264 or H.265 track with optional AAC per path. | Review [the supported subset and CRA recovery](decisions/0020-h265.md), [decoded playback and H.264 regression checks](benchmarks/phase-10-h265.md). Decide which real cameras and network conditions to test next. |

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
| [7. Multiple streams](phases/07-multiple-streams.md) | Isolate publishers and viewers by path. | Keep one publisher per path with [shared process and per-path limits](decisions/0016-multiple-streams.md). |
| [8. LAN access, authentication and monitoring](phases/08-protected-access.md) | Add per-path grants, mutual TLS and progress logs. | Keep [one build](decisions/0017-protected-access.md) and plaintext loopback by default. |
| [9. Audio](phases/09-audio.md) | Relay H.264 with [optional AAC-LC](decisions/0018-aac.md). | Keep one optional audio track after [playback, synchronization and recovery checks](benchmarks/phase-9.md). [Evaluate Opus](research/audio.md#opus) separately. |
| [10. RTSP pull](phases/10-rtsp-pull.md) | Map trusted loopback or private IPv4 RTSP sources to local paths while keeping viewer grants. | [Reserve each path](decisions/0019-rtsp-pull.md) and retry failed connections. Use [sender reports by default](benchmarks/phase-10-pull.md) and allow an [arrival estimate per source](rtsp-pull.md#check-audio-synchronization). |

## How to read a phase plan

- **Must** items are required to complete the phase. If an item remains open, describe the gap and alternatives. Discuss changing the scope or stopping.
- **Should** items merit consideration by default. If deferred, record why and when to revisit them.
- **Later** items are candidates for future work. They fall outside the current exit criteria.

Include sources and reproduction steps with research findings. For major decisions, write an architecture decision record (ADR) in `docs/decisions/`. Explain the choice, why alternatives fell short, and when to reconsider. Update the relevant plan and [status](status.md) as plans and results change.

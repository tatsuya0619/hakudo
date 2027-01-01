# Phase 5. Stability and quality

[Roadmap](../roadmap.md) · [Project status](../status.md)

## Goal

Check whether someone outside the team can reproduce the [intended outcome](../vision.md). Decide whether to release v0.1.0.

Use the [priority use case and test conditions](../decisions/0008-phase-5-scope.md) selected after the [Phase 4 comparison](../benchmarks/phase-4.md). Assume that the server disconnects slow viewers by default and clients reconnect. Evaluate the impact on normal delivery and the recovery of video separately.

We verified [removal of the fixed connection cap](../decisions/0009-connection-limits.md) before this phase. Run the endurance test with 1,000 viewers and the default 1,024 connection slots. Record the admission limit and memory budgets from the startup log.

## Work and decisions

- **Must** · Test continuous operation and repeated connections and disconnections at the loads, durations, and tolerances chosen in Phase 4. Track memory, file descriptors, connection count, latency, and missing packets over time. Record recovery after removing the load.
- **Must** · Test overload, unexpected termination and restart, invalid input, and publisher shutdown. Check recovery procedures, effects on other streams, and known limitations. Review the listen address, authentication, input limits, and potential exposure of sensitive data in logs.
- **Must** · Confirm supported operating systems and CPUs. On each target, build or install the server, start it, relay video, stop it, and remove it. Record binary size and actual runtime dependencies. Compare them with the distribution policy.
- **Must** · Check versioning, distribution, licensing, third-party notices, and the release procedure. Have someone outside the development team reproduce the sample relay and comparison.
- **Should** · Fuzz the protocol parser and add regression tests for any bugs found.
- **Later** · Consider production guarantees, more supported platforms, and automated continuous quality monitoring separately.

## Deliverables and exit criteria

Collect the test report, supported environments, instructions, known issues, and distribution checks. Distinguish passed, failed, and untested cases. Explain what others can try.

## Tests and decisions

- [Continuous streaming, viewer turnover, slow reads, and stalled reads](../benchmarks/phase-5.md) passed on an Apple M4 Pro Mac mini. The [reproduction guide](../benchmarks/phase-5-method.md) explains fixes from pilot runs, aggregation, and when to leave a measurement inconclusive.
- We ran the [MediaMTX comparison](../benchmarks/phase-5-comparison.md) twice, each time with 5 rounds of 44 conditions. The repeat run reproduced the differences across 4 metrics for 1,000 normal viewers. We recorded drops in some comparison configurations during the initial normal run and the repeated mixed workloads.
- [Failure tests and generated parser tests](../benchmarks/phase-5.md#failure-impact-and-recovery) passed on the development machine. The [recovery guide](../recovery.md) covers how to distinguish publisher and viewer issues, listener and log restrictions, and restart order.
- The [MacBook Air playback check](../release.md#playback-on-a-macbook-air) passed. The developer watched the stream in FFplay using the executable built on the Mac mini.
- The [MacBook Air source build and short comparison](../benchmarks/phase-5-macbook.md) also passed. We checked standalone deployment through removal. All 4 conditions with 100 normal viewers met the delivery and measurement criteria. Each ran once. Only the Mac mini ran the main comparison and endurance tests.
- We still need someone outside the team to [build, play video, and run the short comparison](../release.md#instructions-for-first-time-testers). We have yet to test a Mac without development tools.
- We checked the [Blood 0.0.26 notices](../research/distribution.md#notices-checked-in-phase-5) against upstream and adopted [MIT licensing and single-binary distribution](../decisions/0010-oss-distribution.md). Keep the Phase 5 results as a record of the [build before the rename](../decisions/0011-hakudo.md#historical-test-records). Complete the [source publication checks](../release.md#before-publishing-the-source) first. Required notices and the distribution channel for the binary remain undecided.

## Next steps and unresolved issues

The user decides separately whether to release v0.1.0 and whether to open-source the project. Hold distribution if critical defects or questions about redistribution rights remain. Record what to fix and when to retest. Obtain separate approval for each release or publication.

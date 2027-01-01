# Phase 3. Minimum viable product

[Roadmap](../roadmap.md) · [Project status](../status.md)

## Goal

Relay video from 1 publisher to multiple viewers within the scope agreed in Phase 2. Make both normal operation and failures reproducible.

Check the features and failure cases in [ADR 0006](../decisions/0006-mvp-scope.md) with unit tests first, then real TCP connections with FFmpeg and multiple FFplay viewers, and finally the shared load generator. For midstream joins, count all input after the response separately from input starting at the next complete IDR frame. Check what small groups and 100 viewers receive. Record the lowest on-time delivery rate and highest number of missed deliveries for any viewer. Phase 4 covers the 1,000-viewer evaluation in [ADR 0007](../decisions/0007-performance-targets.md).

## Work and decisions

- **Must** · Separate control, packet forwarding, and operations. Define module interfaces, session transitions, error propagation, and responsibility for releasing sockets and buffers on disconnect.
- **Must** · Connect the receive path to multiple destinations and check interoperability with the agreed clients. Write parser unit tests, session integration tests, and end-to-end tests that send and receive real traffic.
- **Must** · Test midstream joins, reconnections, publisher shutdown, abrupt disconnects, invalid input, and viewers that stop reading. Check the impact on other viewers, memory limits, and cleanup.
- **Must** · Make failures, missing packets, and disconnections traceable through logs and metrics. Separate required CI checks from Mac mini tests. Add commands to the [development guide](../development.md).
- **Should** · Keep inputs that reproduce failures in regression tests. Check repeatedly that no connection work remains after shutdown.
- **Later** · Defer protocols and configuration compatibility outside the MVP, along with major redesigns for performance.

## Deliverables and exit criteria

The PR links the implementation, startup examples, tests, and results. Hakudo meets the functional criteria set in Phase 2 and accepts connections using the same load generation procedure.

## Review materials

- The [relay guide](../relay.md) covers how the [server](../../server/) manages connections and releases shared payloads. The [development guide](../development.md) lists startup examples and required checks.
- [TCP and FFplay tests](../../experiments/phase3/) examined behavior before and after reconnection, disconnection of slow viewers, and references and file descriptors at the end of a stream.
- The [Phase 3 results](../benchmarks/phase-3.md) separate delivery to normal viewers from the amounts received and disconnections for slow and stalled viewers.

## Next steps and unresolved issues

Review forwarding correctness and consistency of measurement conditions before Phase 4. If data goes to the wrong viewer, resources leak, or comparison conditions differ, record the reproduction steps. Fix the problem or agree on revised requirements first.

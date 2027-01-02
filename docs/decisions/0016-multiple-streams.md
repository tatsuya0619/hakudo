# ADR 0016. Share one RTSP listener across independent paths

**Accepted on 2027-01-02 JST** · [PR #4](https://github.com/tatsuya0619/hakudo/pull/4) · [Phase 7](../phases/07-multiple-streams.md)

[ADR 0018](0018-aac.md) extends the shared queue and per-path reservations to cover audio alongside video.

[ADR 0017](0017-protected-access.md) adds a protected listener mode and checks grants before looking up the path.

This decision extends [ADR 0006](0006-mvp-scope.md) and revises admission in [ADR 0009](0009-connection-limits.md). Each publication keeps the [Phase 6 video contract](0015-h264-compatibility.md).

## Context

Two cameras should be able to share a port. A viewer joining one camera must never receive the other camera's SDP, video or reports. Reusing a name after a publisher leaves must also work when a previous viewer still has bytes waiting to be written.

## Path ownership

- Treat the validated [aggregate path](../relay.md#stream-names) as the stream identity. Interpret the two FFmpeg track suffixes only for `SETUP`. A successful `ANNOUNCE` reserves the name. Each successful `DESCRIBE` binds the viewer to that publisher's connection number, called the generation.
- Keep a [table of active paths](../../server/paths.blood) in the existing [event loop](../../server/relay.blood). Search names only on initial assignment. Subsequent media operations use the connection's slot. Swapping the last entry into a free slot requires updating the connections that used it.
- When the publisher leaves, clear its partial frame, SDP and RTP and RTCP state. Finish queued writes for that generation. A replacement can reuse the name and its budget with a fresh generation. Old viewers receive no new frames. Keep the slot until the last connection leaves.
- Give each path its own frame and batch buffer. If the relay must spread queueing over several passes, start the next pass at the first deferred viewer. A path can accept its next frame once the relay has processed the current frame for each viewer. Queued writes can continue afterward. This limits the work per turn without promising equal bandwidth.

## Memory and admission

Charge each accepted socket's input, send slots and a small control allowance to the process. At this point a client might only be asking for `OPTIONS`. On binding, count its send slots against the selected path as well. Count each shared RTP body once until the last reference is released.

Reserve space for one source at startup. Bound path slots by both connection count and the number of extra sources the remaining process budget could cover. On activation, reserve enough process memory for another source if needed and for one frame of RTP bodies, including packet overhead. Cap the frame reservation at the path's remaining allowance after its source and publisher queue. This prevents new connections from consuming the last frame's worth of process memory. The [budget](../../server/budget.blood) charges additional bytes as a path exceeds its reservation.

Require room on the path for a new member's queue and the largest frame observed so far, with a minimum of one small video packet. The next picture could be larger. Under pressure, release viewers holding old RTP on the same path, then viewers preparing to play there. If allocation still fails, end that publisher. Never select a different path's viewer to make space.

## Alternatives and consequences

Separate processes allow independent restarts and stronger resource isolation, but require a port per stream. Per-path threads would need coordination for connection transfer, shared limits and shutdown. Keeping one event loop preserves the existing socket and shared-packet ownership rules.

An unrestricted shared pool would admit more idle publishers but could leave an active stream unable to assemble its next frame. Reserving the entire stream limit per path would exhaust the default 64 MiB process budget with fewer than two 32 MiB streams after fixed costs. The smaller [frame reservation](../relay.md#connection-lifetime-and-budgets) trades idle capacity for continued delivery.

All paths still share one process. Large buffered requests, old generations draining, CPU contention and host limits can affect other streams. Revisit the policy if the [measured workloads](../benchmarks/phase-7.md) stop fitting, if the tail grows on busy paths, or before introducing new tracks or path-specific access rules.

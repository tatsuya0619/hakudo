# Phase 1. Technical research

[Roadmap](../roadmap.md) · [Project status](../status.md)

## Goal

Decide whether Blood can support the video relay. First try sharing a single receive buffer across several destinations while one destination stops reading.

## Work and decisions

### Runtime and distribution

- **Must** · Record the Blood version tested, how to pin it, the target OS and CPU, and standard library limits. Try TCP, UDP, asynchronous I/O, threads, and process startup and monitoring in small programs. Define when to reconsider Blood, including cases where a required feature cannot be implemented safely.
- **Must** · Identify where external packages or a foreign function interface (FFI) to C libraries are necessary. Separate development tools from runtime dependencies. Test single-binary distribution and the absence of non-OS runtime dependencies independently. Compare static linking, redistribution terms, safety, performance, and maintenance costs.
- **Should** · Check cross-compilation support and the dependencies that TLS or authentication would introduce.

### Processes and concurrency

- **Must** · Trace connection management, receiving data, and sending it to each viewer in the selected MediaMTX version. Record the libraries involved, units of concurrency, copies, allocations, and hypotheses about Go garbage collection.
- **Must** · Compare one process with separate processes per role, worker, or stream. Evaluate work distribution across CPU cores, event loops, thread synchronization, interprocess communication (IPC), shared memory, failure isolation, and partial restarts.
- **Should** · Measure lock contention and context switch costs in a prototype. Defer tests that need a realistic load to Phase 4.

### Buffers and flow control

- **Must** · Trace who owns each packet, how often the relay copies it, and when it shares and releases it. Reproduce slow and stalled viewers. Define send queue limits, drop and disconnect conditions, memory caps per connection and stream, and behavior at exhaustion.
- **Should** · Compare allocation counts and retained memory with and without a buffer pool. Consider uneven load across streams.

### Protocols and operations

- **Must** · Check RTSP versions and methods, the SDP fields to parse, RTP and RTCP, TCP and UDP, and dependencies on video and audio codecs. Document how to handle midstream joins, keyframes, packet loss and ordering, duplicate publishers on one path, and publisher disconnections and reconnections.
- **Must** · Consider authentication and authorization scope, the listen address without authentication, input and connection limits, timeouts, and invalid input handling for the MVP.
- **Should** · Assess the need for IPv4 and IPv6, socket buffers, CLI options, configuration files, environment variables, logs, metrics, health checks, and graceful shutdown.
- **Later** · Record which interfaces would need to support configuration reloads, upgrades without downtime, recording, HLS, WebRTC, SRT, and MediaMTX configuration compatibility. Leave implementation for future phases.

## Deliverables and exit criteria

Make sources, prototypes, commands, observations, and remaining risks traceable from `docs/research/`. Decide whether to use Blood. If adopted, write separate ADRs for the process model, concurrency model, and buffer strategy. Agree on and record dependency and distribution policies.

## Next steps and unresolved issues

Propose relay conditions for a fair comparison and agree on the Phase 2 measurement scope. If a required feature proves infeasible, provide a minimal reproducer. Discuss further research, narrowing scope, switching languages, or stopping.

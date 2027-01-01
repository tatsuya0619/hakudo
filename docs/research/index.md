# Phase 1 research findings

[Project status](../status.md) · [Research plan and completion criteria](../phases/01-research.md) · [Reproduction commands](../development.md)

**We chose Blood 0.0.26 for experiments on a trusted Mac mini.** The prototype kept sending to one viewer when writes to another stalled. Phase 1 verified the prototype. See the [Phase 3 results](../benchmarks/phase-3.md) for tests of the server itself and the [Phase 4 plan](../phases/04-optimization.md) for the performance comparison with MediaMTX.

## Where might Hakudo outperform MediaMTX?

[MediaMTX v1.23.0](mediamtx.md) also shares queued RTP packets across viewers. The [1,000-item test](../benchmarks/phase-1.md) compared copying payloads with adding references in Blood. We cannot use it to estimate the difference in memory use between Hakudo and MediaMTX.

| Condition | Implementation differences | Hypothesis to test |
| --- | --- | --- |
| Many viewers receive the same video | When writing to TCP, MediaMTX copies RTP into a reusable buffer for each viewer. Like the [prototype](blood.md), Hakudo passes the header and payload separately. | Can we reduce the CPU time needed to deliver the same amount of video? Because the send buffer is reusable, fewer copies may have little effect on resident memory (RSS). |
| Some viewers slow down or stop reading | MediaMTX limits queue length, sets a write timeout, and drops new arrivals when the queue fills. Hakudo limits the item count, queued bytes, age of the oldest item, and total memory per stream. It closes connections that cannot stay within those limits. | Compared with a run in which all viewers read at normal speed, how much can we limit increases in p99 relay latency for normal viewers and in server RSS? |

For slow viewer tests, assign viewers to normal and slow groups in advance. Record actual data received, missing packets, disconnects, and reconnects for both groups. Check whether earlier disconnects alone explain any improvement in p99. If tuning the MediaMTX queue length or write timeout removes the difference, attribute the difference to configuration.

Hakudo may be slower if its single loop saturates one core first. Use [Phase 2](../phases/02-benchmark.md) to establish MediaMTX baselines and acceptable changes. In [Phase 4](../phases/04-optimization.md), check whether the difference under matched conditions is reproducible and exceeds run-to-run variation.

## Approved initial design

| Decision | Choice and rationale | When to consider an alternative |
| --- | --- | --- |
| [0001 Scope of Blood use](../decisions/0001-use-blood.md) | The standard features in 0.0.26 worked in a small test. Restrict use to local experiments. | Prefer an existing server if the goal is near-term production use or access by untrusted users. |
| [0002 Process model](../decisions/0002-process-model.md) | A single process can share packets and requires fewer socket and reference transfers. | Split processes for independent restarts, privilege separation, or fault isolation across streams. |
| [0003 Concurrency](../decisions/0003-concurrency-model.md) | One loop owns connection state and services connections ready to send. Writes need no shared lock. | If one core saturates first, split the work by stream or viewer group. |
| [0004 Buffers and delivery](../decisions/0004-buffer-management.md) | Share immutable payloads, track a write offset per connection, and limit item count, bytes, and queue age. | Reconsider copies for simplicity at small scale or fixed slots if allocations dominate. |
| [0005 Dependencies and distribution](../decisions/0005-dependencies.md) | Require no runtime dependencies beyond the OS for plaintext relay on the target Mac. We initially aimed for one executable. [0010](../decisions/0010-oss-distribution.md) adopted that goal as the Mac distribution policy. | If TLS or authentication requires it, favor audited libraries or external termination and revisit the requirements. |

## Evidence and limitations

- The [Blood prototype](blood.md) tested TCP write stalls, slow reads, resumption, UDP, threads, full queues, child processes, and shared memory. It covered neither an RTSP implementation nor large viewer loads.
- The [allocation, copy, and lock measurements](../benchmarks/phase-1.md) identified which allocations sharing and reuse each reduce. Their contribution in an actual relay remains unknown.
- The [MediaMTX implementation study](mediamtx.md) traced connections, input, fan-out, RTCP, and slow viewer handling through its dependencies. A causal link between garbage collection and p99 remains a hypothesis.
- The [RTSP and operational options](rtsp.md) cover SDP, late joins, loss, competing publishers, reconnects, restrictions without authentication, and future extensions. We checked repacketization conditions and decoding results using [input and output on the test machine](relay-observation.md).
- The [version pinning and distribution study](distribution.md) covers macOS dependencies, builds for other targets, FFI, safety, and checks before redistribution. Outstanding work included producing a Linux build, running on a machine without development tools, and confirming which notices redistribution requires.

## Proposed Phase 2 benchmark scope

1. **Normal streaming.** Measure [MediaMTX v1.23.0 alone](../phases/02-benchmark.md) over loopback on the Mac mini. Use 1 publisher, 1 path, 1 H.264 video track, RTSP 1.0 with TCP interleaving, and `-pkt_size 1200` in FFmpeg for the main test. Exclude audio, conversion, and encryption. The short synthetic input in Phase 1 was for functional checks. Fix the bitrate, resolution, frame rate, GOP, duration, and number of repetitions before benchmarking.
2. **Scale and failure cases.** Increase the viewer count in stages, with candidate counts of 1, 10, 100, and 1,000. We cannot guarantee reaching the highest count. Test slow reads, complete stalls, late joins, reconnects, and repacketization at the default packet size in separate runs. Verify decoding with FFplay. At high connection counts, also check receiver capacity.
3. **Evaluation.** On the receiver, also check the publishing session, sequence number wraparound, timestamps, and payloads. Distinguish repacketized data that cannot be matched to input packets, startup exclusions, and steady-state loss. Withhold conclusions about p99 or maximum capacity if we cannot verify the clocks, measurement points, or spare load generator capacity. Record RSS, CPU usage, bytes sent and received, and disconnects.

See the [Phase 2 results](../benchmarks/phase-2.md) and [benchmark conditions](../benchmarks/phase-2-method.md) for the tests we ran in this scope. Keep the initial design separate from the MVP requirements and numerical targets proposed after benchmarking.

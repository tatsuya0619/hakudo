# Phase 7. Multiple streams

[Roadmap](../roadmap.md#next-steps) · [Phase 6](06-h264-compatibility.md) · [Proposed design](../decisions/0016-multiple-streams.md) · [Results](../benchmarks/phase-7.md)

**Goal.** Publish and watch independent H.264 streams through one loopback listener. Keep existing `/live` clients working. A publisher failure, a full viewer queue or a path reaching its budget should leave the other paths running.

## Must

| Work in dependency order | Evidence needed for review |
| --- | --- |
| Separate the stream name from the track target. Bind a connection to one publication. | [Protocol tests](../../server/rtsp_tests.blood) and [state transitions](../../server/control_tests.blood) cover names, duplicate publishers, unknown paths, cross-path requests and Session mismatches. |
| Keep SDP, payload types, RTP, RTCP, partial frames and viewer queues separate. | [TCP tests](../../experiments/phase3/test_relay.py) interleave streams, stop and replace publishers, drain old queues and reuse slots. [Two FFplay viewers](../../experiments/phase3/multistream.py) must simultaneously match different direct decodes. |
| Charge each path and the process. Let other paths progress under pressure. | Stall a viewer, exhaust a path, fill the process budget and test more packet deliveries than fit in one pass. Check that unrelated viewers still receive their packets. Verify reservations and references return to the idle and stopped values. |
| Compare one stream with 1,000 viewers against 100 streams with 10 each. | [Replay](../../experiments/phase7/measure.py) the same video per path under identical limits. Check every packet and the sender schedule. Record CPU, RSS, pooled p99, worst path p99 and headroom. Separate delivery failures from invalid timings. |

## Should

- Review the cost of the new bookkeeping with a paired single-stream comparison against Phase 6. Repeat the earlier join, reconnect and slow reader checks.
- Exercise the optional macOS resync policy while a second path is playing. Verify both Linux builds with the default disconnect policy.
- Document how to add a second path, read the log and choose limits. Keep path names out of server logs.

## Decisions and risks

1. Review [path identity and memory reservations](../decisions/0016-multiple-streams.md) before adding access controls. A path identifies the whole stream. Track selection stays separate so Phase 9 can revisit the one-track limit.
2. Check that stalled clients cannot trigger eviction on another path. A single process still shares CPU time, sockets and the process budget. Revisit admission if the reservations prevent useful workloads. Consider a different scheduler if a path repeatedly falls behind.
3. Review the measurements before drawing a capacity conclusion. The 100-path case also has 100 times the inbound media. A single local generator and a short test cannot establish sustained capacity.

## Exit and handoff

Review the tests, measured limits and single-stream cost together. If delivery fails, fix the issue and rerun the comparison. If the generator or host misses a measurement condition, retain the affected run and repeat a complete series before comparing timings.

LAN access, authentication and operator metrics belong to Phase 8 and require a separate review. Audio, upstream pulls, other codecs, binary publication and changes to network exposure remain outside this phase.

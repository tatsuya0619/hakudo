# Phase 6. H.264 compatibility and diagnostics

[Roadmap](../roadmap.md) · [Project status](../status.md) · [Decision](../decisions/0015-h264-compatibility.md) · [Results](../benchmarks/phase-6.md)

## Goal

Publish one H.264 video track to `/live` with FFmpeg's default B-frame and packet size settings. A viewer joining a running stream should decode the same frames as a viewer connected directly to the source. When publishing fails, the operator should be able to tell what to change.

Keep the [Phase 5 operating model](../decisions/0008-phase-5-scope.md), including a single local publisher, bounded memory and disconnection of slow viewers by default. Preserve the original performance fixture for comparisons.

## Work and decisions

| Priority | Work | Evidence for review |
| --- | --- | --- |
| Must | Separate packet order from presentation time. Keep the existing frame, loss and IDR rules. | Exercise reordered timestamps, sequence and timestamp wrap, fragments, gaps and duplicates. Check RTCP sender times and counts across partial writes. |
| Must | Accept FFmpeg's 1,472-byte RTP packets within explicit limits. | Test both sides of the default and a lower configured limit. Reject an oversized block after the 4-byte header alone. Retain the separate RTCP, frame and queue limits. |
| Must | Carry one dynamic payload type from ANNOUNCE through DESCRIBE and RTP. | Check all 32 values in SDP. Exercise different viewer channels, mismatched packets and a new publisher using a different value over real TCP connections. |
| Must | Explain rejected input without copying publisher data into logs. | Check the public RTSP status and local reason separately. Reject audio and H.265 and allow a fresh publisher immediately. |
| Must | Verify real playback under both publishing profiles. | Compare the ordered checksums of 180 frames per viewer for two midstream viewers against a direct decode on each [CI build](../development.md#verify-playback-without-a-display). |
| Should | Check interoperability and the cost of the forwarding changes. | Vary each FFmpeg option separately. Repeat the recovery and load checks on the Mac mini, then compare the old and new release builds on the same 1,000-viewer input. |

## Order and risks

1. Reproduce each failure against the same build of the previous revision. Capture the maximum RTP size and marker timestamps before the relay so the test cannot pass with an input that misses the problem.
2. Test timing, SDP parsing and the playback harness independently. Integrate the negotiated payload type into the RTP check before running end-to-end tests.
3. Run functional tests before measuring load. Serialize the load tests and compare delivery before interpreting resource use. Keep the [Phase 4 targets](../decisions/0007-performance-targets.md) tied to their original workload.
4. Review the [limits and recovery instructions](../recovery.md). B-frames can increase decoder buffering. A large frame or a long interval between IDRs can still exceed a limit even if each packet fits.

## Exit and handoff

Require all Must checks and investigate any new loss, disconnect or unexplained regression. Record unresolved cases and review them with the owner before moving on. Review [Phase 7](../roadmap.md#next-steps) separately, starting with path ownership, isolation, budgets and the distinction between a stream and its tracks.

**Later** work includes additional paths, off-host access, audio and video clock synchronization, upstream pulls and H.265. This phase adds no transcoder, packet splitting, new transport or distribution step.

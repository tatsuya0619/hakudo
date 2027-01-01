# ADR 0008. Prioritize delivery to normal viewers and test long-term stability

**Adopted for Phase 5 testing on 2026-12-31 JST** · [Phase 4 comparison](../benchmarks/phase-4.md) · [Phase 5 plan](../phases/05-release.md)

## Context

In [Phase 4](../benchmarks/phase-4.md), Hakudo used less memory and CPU and had lower relay latency when delivering 1 video stream to 1,000 viewers reading at normal speed on the same Mac mini. The measurement window was 20 seconds per run. We still need to check resource cleanup over longer periods, viewer turnover, and reproducibility on another Mac.

We also [varied packet spacing within each frame](../benchmarks/phase-4-pacing.md). The longer the publisher took to send one frame, the longer Hakudo took to deliver the first packet. MediaMTX can forward packets as they arrive, which helps applications that process each packet in order starting with the first.

By default, Hakudo disconnects slow viewers early, so they must reconnect. The [prototype that drops unsent frames](../relay.md#experimental-recovery-for-slow-viewers) can keep a connection open even when the viewer can no longer decode new video. When we [delayed the resumption of reads by 0.5 seconds](../benchmarks/phase-4.md#delaying-read-resumption-by-05-seconds), 0/250 viewers who kept their connections and 250/250 who reconnected decoded a new frame before observation ended.

## Options

| Option | Benefits | Costs and when to revisit |
| --- | --- | --- |
| **Prioritize normal streaming and disconnect only viewers who exceed the limits** | Limits and disconnect reasons are explicit. On a new connection, a viewer can start a new Session and receive video starting at the first complete IDR. | Viewers must reconnect. Test the load during simultaneous reconnects and the wait for the first video frame. |
| Drop frames to keep the same connection | The viewer avoids connection setup. The relay can release old unsent frames even while reads are paused. | Old video in the OS send buffer and large jumps in RTP sequence numbers can interfere with playback. Keep this mode experimental until we can verify actual playback. |
| Renumber packets for each viewer | In an [isolated FFmpeg test](../benchmarks/phase-4.md#large-jumps-in-sequence-numbers), the decoder could read even the IDR immediately after a large gap. | This changes the comparison rules in [ADR 0006](0006-mvp-scope.md). We must revisit per-viewer RTP headers, sharing, RTCP reports, consistency at wraparound, and CPU cost. |
| Stop optimizing and use MediaMTX | Existing features suit applications that need higher delivery rates for slow viewers or support for more formats. | MediaMTX used more resources under the normal streaming conditions we tested. Reconsider maintaining a dedicated relay if we cannot reproduce its advantages in the intended environment. |

## Scope of this evaluation

We proposed this scope on 2026-12-30. The next day, the user delegated all of Phase 5, and we adopted the scope before testing. That decision covers the tests only. It grants no approval for specific guarantees, distribution, or publishing the project as open source.

Limit testing to one H.264 video stream relayed over RTSP/TCP to many viewers on a trusted Apple Silicon Mac. Assume viewers can reconnect after a disconnect. Keep the default disconnect policy and [send queue limits](0006-mvp-scope.md#initial-limits-for-testing). We propose restricting `--resync 1` to development comparisons and excluding it from the settings supported in a distribution.

Keep the sharing and memory budgets in [ADR 0004](0004-buffer-management.md) with one exception to the send method. If the queue is empty and a frame spans multiple packets but fits within 64 KiB and 64 packets, combine headers and payloads in one scratch buffer for the write. Avoid copying the entire frame for each connection. Based on the [measurements for each change](../benchmarks/phase-4.md#effect-of-each-change), also keep the initial 2 KiB receive buffer sized for short control requests.

Pause further optimization for normal streaming and focus on long runs and recovery. If we pursue applications that prioritize keeping connections open, revisit the design, including the option to disconnect before a large sequence number jump. Agree on any changes to comparison conditions in advance.

## Phase 5 test conditions

These are test criteria for this development machine. They carry no product guarantees and do not determine the Phase 4 verdict. Start with the same Mac mini, release build settings, and 720p video at 30 fps with a 2-second GOP. As in the main Phase 4 benchmark, the p99 criteria below apply when the publisher sends 1 frame in 1 write. During continuous streaming, advance RTP sequence numbers and timestamps. Viewers send RTCP receiver reports every 20 seconds to renew their 60-second sessions.

| Test | Load and duration | Acceptance criteria |
| --- | --- | --- |
| Continuous operation | 1 publisher and 1,000 normal viewers. Measure 2 hours after a 5-minute warmup and summarize every 5 minutes. | In every interval, require 0 missing, duplicate, or out-of-order packets, unintended disconnects, or send failures for normal viewers. Keep p99 within 1 frame interval (33.33 ms). The increase in median RSS between the first and last 15-minute intervals must stay within 2 MiB. |
| Connection churn | Keep 950 viewers connected. Disconnect and reconnect 50 viewers every 10 seconds, 180 times in 30 minutes. | Apply the same delivery criteria to the 950 continuing viewers. Require 0 failed reconnects and 0 missing packets starting at the first complete input IDR after each `PLAY`. Verify decoding within 3 seconds for 1 representative viewer in each cycle. |
| Slow or stalled viewers | Keep 950 normal viewers. Slow or pause reads for 50 viewers for 16 seconds. Repeat each condition 10 times. Reconnect once, 100 ms after the later of resuming reads and confirming the disconnect. | Apply the same delivery criteria to normal viewers. Require 0 failed reconnects for affected viewers. In each run, 5 viewers decode as they receive data. Within 3 seconds of starting to reconnect, their decoded video must match new input. Also report delivery rates and disconnect counts. |
| Load removal | After each test, close all connections, observe the same server for 60 seconds, and publish again. | Within 5 seconds, active connections, references, payloads, and queued items must all return to 0. Reservations and file descriptor counts must return to their values just after startup while listening. Require 0 instances of stale video or Session data in the new stream. Record RSS over time. |

As in Phase 4, start the input just before wraparound. Verify wraparound of RTP sequence numbers and 90 kHz timestamps starting during warmup. The allowance of 1 frame reflects processing delay at 30 fps. The 3 seconds allow for 1 GOP plus decoder startup. The 2 MiB threshold helps detect growth equivalent to the initial receive buffers for 1,000 viewers. Check RSS alongside trends in connections, file descriptors, reservations, and references before concluding that resources leaked.

Report load generator delays, saturation of the measurement system, and missing records separately. Defer any verdict they affect. When updating the short performance comparison, keep the procedure in [ADR 0007](0007-performance-targets.md).

[Other Phase 5 requirements](../phases/05-release.md) cover overload, restarts, invalid input, publisher shutdown, listening behavior and logs, distribution checks on another Mac, independent reproduction, and license and notice checks. Hold distribution if serious defects or questions about distribution terms remain. Decide on a v0.1.0 release and open source publication separately.

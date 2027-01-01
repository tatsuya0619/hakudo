# Phase 6. H.264 compatibility checks

[Phase plan](../phases/06-h264-compatibility.md) · [Decision](../decisions/0015-h264-compatibility.md) · [Publishing guide](../development.md#publish-and-watch-a-stream)

**With the B-frame and packet size overrides removed, both viewers decoded all 180 expected frames.** Their ordered frame checksums matched a direct decode of that profile. We still set the GOP length, select video only and use RTSP over TCP.

## What changed for a publisher

On 2027-01-02 JST we tested [the previous revision](https://github.com/tatsuya0619/hakudo/commit/5e5f75b6b248b920ee5f2cb4affd4d61a1705b41) and the Phase 6 release build on a single Apple M4 Pro Mac mini with 14 cores and 64 GiB of memory running macOS 27.3.1 arm64. The [development shell](../development.md#set-up-the-development-environment-with-nix) provided Blood 0.0.26, FFmpeg and FFplay 9.0.2, Python 3.14.10 and Go 1.27.4.

We varied the two FFmpeg options separately. Each run used a new server on loopback and one headless FFplay viewer. The publisher sent 240 frames of `testsrc2` at 1280 × 720, 30 fps and 2 Mbit/s, using libx264 with one encoder thread, a closed GOP of 60 and one slice. We started the viewer after FFmpeg reported at least 20 frames, if publishing reached that point. The next IDR started a 180-frame window. Both [repetitions of each case](phase-6/compatibility.csv) gave the same outcome. The CSV lists the four rows below as `original`, `default_bframes`, `default_packet` and `combined`. Empty decode fields mean the viewer could not join.

| FFmpeg options added to the [sample](../../README.md#2-publish-with-ffmpeg) | Largest RTP packet | Backwards timestamp steps | Previous build | Phase 6 |
| --- | ---: | ---: | --- | --- |
| `-bf 0 -pkt_size 1200` | 1,200 B | 0 | 180 frames | 180 matched |
| `-pkt_size 1200` | 1,200 B | 97 | 6 frames | 180 matched |
| `-bf 0` | 1,472 B | 0 | Closed before join | 180 matched |
| Neither | 1,472 B | 97 | Closed before join | 180 matched |

We checked the input independently using [the capture and decode helpers](../../experiments/phase1/rtsp-probe.py). Sequence numbers were consecutive. The table counts backwards steps between RTP marker timestamps across all 240 pictures, allowing for 32-bit wrap. With B-frames and a 1,200-byte limit, the previous server counted 812 packets as late even though FFmpeg exited successfully. The old length check closed both streams using 1,472-byte packets. In Phase 6 all four inputs produced 240 complete pictures and four IDRs with zero missing, duplicate, late, damaged or incomplete input.

## Playback and failure checks

- The [two-viewer test](../../experiments/phase3/playback.py) ran the first and last rows with a separate direct decode for each. The last row had 73 backwards steps within the selected 180 frames. Both viewers matched their reference in both profiles. Run [both CI commands](../development.md#verify-playback-without-a-display) to repeat this check.
- We also ran the [75-second sample](../../README.md#watch-a-test-stream) with a free local port and two headless viewers using `showinfo`. Both decoded the same 2,190 frames after joining. The publisher delivered 2,250 pictures in 13,925 RTP packets. A third client checked the first five sender reports, including the SSRC, packet and payload octet counts and the progression of the 90 kHz clock against elapsed NTP time.
- [SDP tests](../../server/sdp_tests.blood) covered payload types 96–127. [TCP tests](../../experiments/phase3/test_relay.py) used 97, 127 and 96 in successive publications and checked the advertised type, fragmented IDR, per-viewer channels and rejection of a mismatched packet. In a separate replay we changed the default capture to payload type 127 in the SDP and RTP headers and used `h264` and `Packetization-Mode`. FFplay decoded all 180 frames with the same checksums.
- With a silent 48 kHz stereo AAC track added to H.264, the server logged `unsupported_audio`. With video-only libx265 it logged `unsupported_codec`. Both returned RTSP 415 before recording in both repetitions. The previous build logged `rtsp_error` for both. [Control tests](../../server/control_tests.blood) also check that an invalid announcement leaves the path free.
- The [reconnection test](../../experiments/phase3/recovery.py) used the original settings. In three rounds each, planned disconnects, slow reads and stopped reads all recovered on the first new FFplay connection. Each decoded the expected final 120 or 60 frames. This tests a client retry after 100 ms.

### Default packet size and B-frames at 1,000 viewers

We ran a separate delivery check twice. We captured the 240-frame default profile, changed the payload type to 127 in SDP and RTP, then used the [Go RTSP client](../../experiments/phase2/rtsp.go) to connect all 1,000 viewers before replaying the stream at 30 fps. We sent the packets of each picture in a burst. The check compared each received block in order against the capture, allowing only the negotiated SSRC to change.

Each viewer received all 1,524 RTP packets in both runs. All queues emptied. This was a byte comparison. Only the smaller FFplay checks decoded video.

## Load checks

We used the original Phase 2 input for the controlled comparisons. B-frames and a different packet size would change the encoded bytes and packet counts. The tests below measure the relay changes on the same video. They do not measure the cost of encoding B-frames or the delay introduced by a decoder's reorder buffer.

### Reconnects and other viewers

The [client checks](phase-6/clients.csv) used the [Phase 3 procedure](phase-3.md). We ran each condition once. Each server produced the same 60 decoded frames in the initial paced playback check.

| Hakudo condition | Normally reading viewers | RTP packets received / expected by those viewers |
| --- | ---: | ---: |
| All reading normally | 100 | 452,800 / 452,800 |
| One viewer joins midstream | 99 | 448,272 / 448,272 |
| One viewer reconnects | 99 | 448,272 / 448,272 |
| Five viewers read slowly | 95 | 430,160 / 430,160 |
| Five viewers stop reading | 95 | 430,160 / 430,160 |

In each of the last two cases, the five affected viewers received 3,490 of 22,640 packets in total. All five disconnected with `queue_timeout`. The other viewers had zero drops, disconnects, duplicates or reordering. All seven Hakudo trials returned to the initial file descriptor count and released the queued data.

For the viewer joining or reconnecting, Hakudo skipped 166 packets before the next complete IDR. MediaMTX v1.23.0 forwarded those packets. Both delivered all 3,625 packets from that IDR onward. The MediaMTX rows also record one missing packet per original viewer during warm-up, outside the measured window. See the [earlier comparison](phase-3.md#differences-in-test-conditions) for the startup behavior.

### Previous build and Phase 6 at 1,000 viewers

We used the [Phase 4 tuning procedure](phase-4-method.md#reproduce-the-optimization-tests-and-profiles) with both servers at their defaults. Each of five rounds used a fresh process for each build. We reversed the order on alternate rounds. The load generator replayed each frame in a burst over loopback. We excluded the first 4 seconds, measured the next 20 seconds and allowed 2 seconds to drain. RTP p99 starts before the publisher writes a frame and ends at receipt of an individual packet. It excludes encoding and decoding.

The [run records](phase-6/tuning/runs.csv) use `original` for the previous build and `cut` for Phase 6 with its default policy of disconnecting slow viewers. The [viewer records](phase-6/tuning/viewers.csv) cover all 1,000 viewers in each run. We repeated the complete series after observing higher p99 in each of the first five pairs. We kept both series and used the same [binaries, fixture and measurement code](phase-6/tuning/metadata.json).

The table shows the median across trials followed by the minimum and maximum. CPU usage of 100% means one core. Peak RSS is the largest sample in the measured window.

| Series and build | CPU (%) | Peak RSS (MiB) | RTP p99 (ms) |
| --- | ---: | ---: | ---: |
| First, previous | 17.45 (17.16–17.88) | 12.33 (12.31–12.36) | 12.32 (11.72–12.91) |
| First, Phase 6 | 17.18 (16.79–17.97) | 12.33 (12.31–12.34) | 12.92 (12.28–13.19) |
| Repeat, previous | 17.19 (16.92–17.57) | 12.31 (12.31–12.34) | 12.72 (12.33–12.86) |
| Repeat, Phase 6 | 17.60 (17.21–17.92) | 12.33 (12.31–12.34) | 12.44 (11.96–13.14) |

All 20 trials met the [measurement and delivery checks](../../experiments/phase4/results.py). In every trial, the viewers received all 4,528,000 expected packets (5,091,333,000 bytes) before the drain period. There were no duplicates, gaps or disconnects. Maximum send lag was 2.42 ms, maximum sampling gap was 110.65 ms and the highest average host and load generator CPU readings were 15.26% and 88.81%, respectively. Host CPU uses all cores as the denominator.

Median p99 rose 4.87% in the first series and fell 2.19% in the [repeat trials](phase-6/repeat/runs.csv). Phase 6 had higher p99 in seven of the ten pairs. Paired differences ranged from −0.90 to +0.87 ms. Across ten trials per build the median p99 went from 12.54 to 12.60 ms, median CPU from 17.20% to 17.44% and median peak RSS from 12.31 to 12.33 MiB. See the [repeat viewer counts and latencies](phase-6/repeat/viewers.csv) and [repeat setup](phase-6/repeat/metadata.json).

The ranges overlap and the direction of the CPU and p99 changes varied between series. These short tests establish delivery at a fixed rate. They leave small performance changes unresolved. We did not measure maximum capacity, memory growth per viewer or long-term stability here. The comparison does not update the [MediaMTX results](phase-4.md).

In a [separate profile](phase-6/profile.json) of Phase 6 under the same load, the relay spent 405 ms in user mode and 2,839 ms in the kernel over 20 seconds. It made 615,894 Unix system calls. The six-second stack sample included 3,740 samples in `kevent64` and 700 in `writev`. The former includes time waiting for events. These samples show where the server spends time, but cannot explain the p99 differences between trials.

## How to repeat the checks

Run [the development checks](../development.md#required-pr-and-ci-checks), [both headless profiles](../development.md#verify-playback-without-a-display) and [the Mac client checks](../development.md#check-real-clients-and-the-load-generator-on-a-mac-mini). For the single-option cases, use the same [FFmpeg arguments](../../experiments/phase2/interop.py) with `-frames:v 240` and the overrides in the table. Compare each case against its own direct decode from the second IDR. To check rejection, add a second lavfi input `anullsrc=r=48000:cl=stereo` and replace `-an` with `-c:a aac`, or use `libx265` without x264 options for a video-only HEVC offer.

To recompute the 1,000-viewer comparisons from the saved records, run these commands at the repository root.

```sh
python3 -B experiments/phase4/results.py docs/benchmarks/phase-6/tuning
python3 -B experiments/phase4/results.py docs/benchmarks/phase-6/repeat
```

To collect new trials on a Mac, build both revisions with the same [toolchain](../development.md#set-up-the-development-environment-with-nix). Save a separate copy of the previous executable. From the current checkout, follow the [comparison procedure](phase-4-method.md#reproduce-the-optimization-tests-and-profiles) with that executable as `--original` and `server/hakudo` as `--hakudo`. Use a fresh output directory for each series and keep other load tests and builds off the host.

# RTSP pull verification

[Plan](../phases/10-rtsp-pull.md) · [Design](../decisions/0019-rtsp-pull.md) · [Protocol observations](../research/rtsp-pull.md) · [Operator guide](../rtsp-pull.md)

## Initial playback checks

Before the [clock changes](#when-the-source-clock-changes), an FFmpeg publisher sent synthetic H.264 and 48 kHz stereo AAC-LC to an upstream server. Hakudo pulled both tracks over plaintext RTSP on loopback. A second FFmpeg process connected to Hakudo and decoded the stream without a display. For MediaMTX we started an additional FFmpeg viewer connected directly to that same source.

The table shows the video frames and AAC frames each viewer decoded. Video starts at the first complete keyframe. We compared the presentation times of a flash and a tone once per second using the [Phase 9 method](phase-9.md#decoding-and-offsets). These are individual functional checks. They do not measure live latency, physical output timing or throughput.

| Source | Viewer | Seconds checked | Video frames | AAC frames | Marker pairs | Largest absolute offset |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Hakudo | RTSP via Hakudo | 8 | 240 | 373 | 7 | 0.036 ms |
| Hakudo | RTSPS via Hakudo | 8 | 240 | 373 | 7 | 0.050 ms |
| Hakudo | RTSPS via Hakudo | 75 | 2,250 | 3,514 | 74 | 0.056 ms |
| MediaMTX | RTSP via Hakudo | 8 | 240 | 375 | 7 | 25.158 ms |
| MediaMTX | Direct RTSP | 8 | 240 | 419 | 7 | 25.139 ms |

The longer run crossed two 30-second keepalive intervals. Each pull used one connection throughout playback. The relay reported no missing or damaged media and no viewer skips. A viewer on Hakudo waits for a complete IDR before receiving audio. The direct viewer can receive audio earlier. The [evidence test](../../experiments/phase10/test_evidence.py) recomputes the result from [recorded offsets in microseconds](phase-10-pull.json).

## Reproduce

We used the [server at `1c31f94`](https://github.com/tatsuya0619/hakudo/commit/1c31f9404cabea016dc9d75fe1ddab5b8ada6439) on a Mac mini with 14 logical CPUs and macOS 27.3.1 arm64 on 2027-01-02 JST. The [Nix shell](../development.md#set-up-the-development-environment-with-nix) provided Blood 0.0.30, static OpenSSL 3.5.9, FFmpeg 9.0.2, Python 3.14.10 and Go 1.27.4. Use the [playback script](../../experiments/phase10/playback.py) from the current checkout.

```sh
work=$(mktemp -d)
./scripts/check
python3 -B experiments/phase10/playback.py "$work/plain"
python3 -B experiments/phase10/playback.py "$work/tls" --tls
python3 -B experiments/phase10/playback.py "$work/long" --tls --seconds 75
```

The [CI workflow](../../.github/workflows/ci.yml) runs the short protected case on all three platforms. To check a different upstream implementation on an Apple Silicon Mac, set `mtx` to the [Phase 2 MediaMTX executable](phase-2-method.md). The test checks its SHA-256 against [the saved v1.23.0 result](phase-2.json).

```sh
python3 -B experiments/phase10/playback.py "$work/mtx" --mediamtx "$mtx"
```

The MediaMTX run uses `-tune zerolatency -muxdelay 0` on the publisher. Both viewers start near source second 11 and check the eight seconds starting at second 12. The Hakudo source uses the normal Phase 9 encoder. Its viewer starts near second 3 and checks from second 4.

## When the source clock changes

**Both updated modes eliminated decoded audio timestamp reversals in these ten trials.** With the normal publisher settings and MediaMTX replacing the original times, the default sender clock still started out of sync. The optional arrival clock passed all ten trials. When MediaMTX kept the original times, sender reports gave closer agreement. See [how to select a clock per source](../rtsp-pull.md#check-audio-synchronization).

### What changed

The previous relay applied every new pair of RTCP sender reports immediately. In a diagnostic build we subtracted elapsed sender time from the change in the 48 kHz audio clock. An incoming change of +9.046 ms produced an outgoing shift of +9.069 ms relative to video and shortened a decoded audio interval by 9.084 ms. With the publisher defaults those changes were +452.374, +452.350 and −452.354 ms. No packets were missing.

[The updated relay](../decisions/0019-rtsp-pull.md#timing-for-pulled-streams) keeps a stable video reference for each viewer. It applies small relative changes gradually and ignores subsequent jumps over 80 ms. In the first row below the audio timestamp through the previous relay went backwards by 422.438 ms, then by 13.625 ms. FFmpeg logged 21 nonmonotonic DTS warnings. With both new settings the timestamps advanced on every audio frame and FFmpeg logged zero such warnings. Only the arrival estimate passed the initial offset check in that row.

### Same-source comparison

We tested [the previous relay](https://github.com/tatsuya0619/hakudo/commit/acc1b5efe6009ddbee3cd874a8c5aff8be1598cb) and [the updated relay](https://github.com/tatsuya0619/hakudo/commit/1649513e830db7a401831ae602c77e8bc966add3) on the same Mac and toolchain as above. We ran the updated relay twice in parallel, once per clock. One publisher fed MediaMTX v1.23.0 in each trial. Three independent relay processes pulled from that source. Four viewers joined together on loopback, one per relay and one directly on MediaMTX. Each trial used FFmpeg with a null output or FFplay with dummy audio and video. The relays reported no missing, incomplete or damaged media and no viewer skips.

- **Defaults** uses the [Phase 9 encoder](../../experiments/phase9/playback.py) with 640×360 video at 30 fps, a keyframe every two seconds and 48 kHz stereo AAC.
- **Low-delay** adds `-tune zerolatency -muxdelay 0`.
- **Preserved** uses the same encoder as defaults and sets `useAbsoluteTimestamp: true` on the MediaMTX path. MediaMTX can [skip packets until the first mapping](../research/rtsp-pull.md#where-the-two-clocks-come-from). Earlier tests with an early join decoded only 180 of 240 expected video frames in both viewers.

Join is the expected first keyframe in source seconds. Viewers connect about one second earlier. SR is the configured downstream report interval. Numbers are the **largest absolute flash and tone offsets in milliseconds** for passing viewers. The [Phase 9 checks](../../experiments/phase9/sync_markers.py) reject an audio or video frame interval more than 5 ms from its period (`interval`), a marker offset over 80 ms (`offset`) or drift over one video frame. An interval failure stops the check before the offset calculation.

| Input | Viewer | Join (s) | Duration (s) | SR (s) | Previous | Sender | Arrival | Direct |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| defaults | FFmpeg | 4 | 24 | 10 | interval | offset | 43.778 | interval |
| defaults | FFplay | 4 | 24 | 10 | interval | offset | 50.475 | interval |
| low-delay | FFmpeg | 4 | 24 | 10 | 23.680 | 23.664 | 5.088 | 23.617 |
| low-delay | FFplay | 4 | 24 | 10 | interval | 29.392 | 1.049 | interval |
| defaults | FFmpeg | 12 | 24 | 10 | interval | offset | 49.648 | offset |
| preserved | FFmpeg | 12 | 24 | 10 | 0.048 | 0.031 | 48.266 | interval |
| preserved | FFplay | 12 | 24 | 10 | 0.022 | 0.050 | 47.499 | interval |
| defaults | FFmpeg | 4 | 24 | 1 | interval | offset | 50.651 | interval |
| low-delay | FFmpeg | 4 | 24 | 1 | interval | 31.407 | 8.411 | 24.933 |
| defaults | FFmpeg | 4 | 75 | 10 | interval | offset | 46.969 | interval |

In the 75-second trial the arrival viewer decoded 2,250 video frames, 3,514 AAC frames and 74 marker pairs. Median offset changed by 0.005 ms between the two halves. The direct viewers in the two preserved trials failed the first video interval check. The [saved data](phase-10-clocks.json) include the failure messages, audio interval counts in microseconds, and signed offsets for passing cases. The [evidence tests](../../experiments/phase10/test_evidence.py) recompute the maxima and check every recorded audio interval for both new modes.

We also ran eight shorter FFmpeg checks with the arrival clock on the same MediaMTX source. Each viewer decoded 240 pictures and seven marker pairs from second 4. With the default publisher at 48 kHz we delayed starting the pull by 0, 35, 630 or 1,100 ms after the first progress update. The largest offsets were 50.650, 44.225, 30.576 and 55.623 ms respectively. At 44.1 kHz with a 270 ms delay the maximum was 34.567 ms. The remaining three trials enabled one or both low-delay options at 48 kHz with no added delay and stayed within 44 ms.

These are individual loopback observations. With a different source, grouping, arrival jitter or different transmission delays on the two tracks can bias the arrival estimate. It stays fixed across viewers until the upstream reconnects, so independent clocks can drift apart. Keep the default sender clock when the publisher provides reliable times.

### Unequal delivery delays

To isolate the effect of delay, we sent an aligned pair of sender reports with both RTP clocks starting at zero. We sent a video keyframe, then a single 1,024-sample AAC unit at 48 kHz after 21.3 ms plus the indicated delay. A viewer joined 50 ms later. For each setting we read the first outgoing pair with a common NTP time. The table reports the absolute difference between the audio timestamp divided by 48 and the video timestamp divided by 90, in milliseconds. These are clock projections on the wire. This test did not decode media.

| Extra audio delay | Sender | Arrival |
| ---: | ---: | ---: |
| 0 ms | 0.010 ms | 9.999 ms |
| 150 ms | 0.012 ms | 158.332 ms |
| 350 ms | 0.000 ms | 360.279 ms |

The delays are requested waits in a loopback test, so scheduling and socket delivery also affect the result. An accurate source clock can also help on a quiet network. In two separate eight-second trials with Hakudo as the source and an authenticated viewer, the largest decoded offset was 0.033 ms with sender reports and 76.789 ms with the estimate. A keyframe as the first picture leaves the estimator only one video observation.

### Repeat a comparison

In the same Nix shell, use `work` and `mtx` from [the setup](#reproduce). The following command tests just the chosen relay and the direct viewer. The script exits with an error if **any** viewer misses a check, including a direct or previous viewer. Inspect `result.json` in the output directory for each outcome. Even when the marker comparison fails, inspect `audio_interval_us` and `audio_step_counts_us` for decoded audio and `dts_warnings` for FFmpeg.

```sh
python3 -B experiments/phase10/playback.py "$work/arrival" --mediamtx "$mtx" \
  --early-join --publisher-defaults --arrival-clock --seconds 24 --rtcp-ms 10000
```

To run all four viewers on one source, build the earlier executable in a separate directory and use `--compare-with`. The previous executable must support two-field pull rows.

```sh
mkdir "$work/previous"
git archive acc1b5efe6009ddbee3cd874a8c5aff8be1598cb | tar -x -C "$work/previous"
(cd "$work/previous" && ./scripts/build)
python3 -B experiments/phase10/playback.py "$work/four" --mediamtx "$mtx" \
  --early-join --publisher-defaults --compare-with "$work/previous/server/hakudo" \
  --seconds 24 --rtcp-ms 10000
```

Use a new output directory per trial. Add `--viewer ffplay` for the other player. Omit `--early-join` for second 12. Omit `--publisher-defaults` for low delay, or keep it and add `--absolute-timestamps` for preserved times. The short playback script defaults to a 1,000 ms report interval. The relay defaults to 10,000 ms.

## Recovery and regression checks

- The [TCP tests](../../experiments/phase10/) exercise refusal, partial responses, session and channel changes, a missing keepalive reply during active video, an idle publisher answering keepalives, RTCP, teardown and restart. A [replacement source](../../experiments/phase10/test_reconnect.py) changes payload type from 96 to 127 while another path continues. Old viewers disconnect. New viewers receive the new description and a fresh keyframe.
- A protected listener rejected an ungranted client and served an authorized viewer. With the arrival clock and MediaMTX publisher defaults, an authenticated viewer decoded all 720 pictures and 23 pairs over 24 seconds with a largest absolute offset of 45.892 ms. The direct control failed the initial marker check. A local publisher could not take a configured path between attempts. The [manual walkthrough](../rtsp-pull.md#try-it-on-one-machine) also played H.264 with FFplay using dummy devices. FFprobe identified H.264 before and after restarting FFmpeg.
- The [RTSP tests](../../experiments/phase10/test_pull.py) replay a 434-tick adjustment and both directions of a 452 ms jump. Two paths to one source use different clocks through two source generations and retain receiver feedback. [Native tests](../../server/arrival_tests.blood) cover both sample rates, AAC groups and fragments, wrap, backpressure and reordered pictures.
- All 122 native tests passed in the regular build, under each sanitizer and with both guard modes. The 19 pull socket tests passed under AddressSanitizer and UndefinedBehaviorSanitizer. Server shutdown returned connection and media counters and both budget totals to zero.
- We repeated the [existing playback and recovery procedures](../development.md#verify-playback-without-a-display). Seven video-only sessions decoded 180 reference frames each. The three recovery rounds covered nine reconnects. The two Phase 9 playback cases each decoded 420 video frames. Audio loss and replacement checks also passed.
- In the seven [Phase 3 load cases](phase-3.md) for existing push streams, regular viewers received all 2,259,472 expected packets in total. The server returned to its original file descriptor count after each case. This check did not measure the number of simultaneous pulls a host can sustain.

All sources and viewers ran on loopback. Physical cameras, upstream LAN behavior, long-term clock stability and authenticated or encrypted sources remain untested.

# RTSP pull verification

[Plan](../phases/10-rtsp-pull.md) · [Design](../decisions/0019-rtsp-pull.md) · [Protocol observations](../research/rtsp-pull.md) · [Operator guide](../rtsp-pull.md)

## What passed

An FFmpeg publisher sent synthetic H.264 and 48 kHz stereo AAC-LC to an upstream server. Hakudo pulled both tracks over plaintext RTSP on loopback. A second FFmpeg process connected to Hakudo and decoded the stream without a display. For MediaMTX we started an additional FFmpeg viewer connected directly to that same source.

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

We also tested the MediaMTX source with earlier joins and with the two low-delay options removed. These diagnostics can exit with an error. Compare the `direct` entry with the relay result in each `result.json`. Inspect the decoded timestamps in `audio.log` and `video.log` for each viewer.

```sh
python3 -B experiments/phase10/playback.py "$work/early" --mediamtx "$mtx" --early-join --seconds 12
python3 -B experiments/phase10/playback.py "$work/defaults" --mediamtx "$mtx" --publisher-defaults
```

The [Phase 9 checks](../../experiments/phase9/sync_markers.py) reject an interval that differs from the expected frame period by more than 5 ms or a flash and tone offset over 80 ms. With the original publisher settings, both direct and relayed viewers failed timing checks in our trials. With the low-delay settings and an early join, the direct viewer passed while one decoded audio interval through Hakudo was 12.562 ms instead of the expected 21.333 ms. The server reported zero missing or damaged packets.

In a separate local diagnostic build we logged each incoming RTCP sender report and the RTP timestamps projected for both tracks in the same run. Subtracting the elapsed sender time from the change in the 48 kHz audio clock gave **+9.046 ms** between two incoming reports. The outgoing audio clock moved **+9.069 ms** relative to video. The decoded audio interval shortened by **9.084 ms**. Without the two low-delay options the corresponding changes were +452.374, +452.350 and −452.354 ms. No packets were missing. The [RTSP test](../../experiments/phase10/test_pull.py) repeats a 434-tick correction with fixed clock values and checks that the viewer receives it.

Setting `useAbsoluteTimestamp: true` under `paths.live` in a copy of the [MediaMTX test configuration](../../experiments/phase1/rtsp-only.yml) reduced the late join offset to at most 0.036 ms through Hakudo in one run with the original publisher settings. In early joins both viewers decoded only 180 of 240 expected frames. Check the source and the time of the join before relying on this option. Hakudo follows [the latest valid sender clocks](../decisions/0018-aac.md) and does not smooth source corrections.

## Recovery and regression checks

- The [TCP tests](../../experiments/phase10/) exercise refusal, partial responses, session and channel changes, a missing keepalive reply during active video, an idle publisher answering keepalives, RTCP, teardown and restart. A [replacement source](../../experiments/phase10/test_reconnect.py) changes payload type from 96 to 127 while another path continues. Old viewers disconnect. New viewers receive the new description and a fresh keyframe.
- A protected listener rejected an ungranted client and served an authorized viewer. A local publisher could not take a configured path between attempts. The [manual walkthrough](../rtsp-pull.md#try-it-on-one-machine) also played H.264 with FFplay using dummy devices. FFprobe identified H.264 before and after restarting FFmpeg.
- All 113 native tests passed in the regular build, under each sanitizer and with both guard modes. The 18 pull socket tests passed under AddressSanitizer and UndefinedBehaviorSanitizer. Server shutdown returned connection and media counters and both budget totals to zero.
- We repeated the [existing playback and recovery procedures](../development.md#verify-playback-without-a-display). Seven video-only sessions decoded 180 reference frames each. The three recovery rounds covered nine reconnects. The two Phase 9 playback cases each decoded 420 video frames. Audio loss and replacement checks also passed.
- In the seven [Phase 3 load cases](phase-3.md) for existing push streams, regular viewers received all 2,259,472 expected packets in total. The server returned to its original file descriptor count after each case. This check did not measure the number of simultaneous pulls a host can sustain.

All sources and viewers ran on loopback. Physical cameras, upstream LAN behavior, long-term clock stability and authenticated or encrypted sources remain untested.

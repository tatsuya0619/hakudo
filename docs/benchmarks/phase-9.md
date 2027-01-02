# Phase 9 verification

[Plan](../phases/09-audio.md) · [Decision](../decisions/0018-aac.md) · [FFmpeg observations](../research/audio.md) · [Operating limits](../relay.md#aac-audio)

## What the test measures

We measured the presentation timestamps of a white flash and a short tone after decoding in the same FFplay process. This checks the relative timing of the content. It cannot measure when a physical display lights up, when a speaker plays sound or how long a live signal takes to reach the viewer.

We used a Mac mini with an Apple M4 Pro, 14 logical CPUs, 64 GiB of RAM and macOS 27.3.1 arm64 on 2027-01-02 JST. The [Nix environment](../development.md#set-up-the-development-environment-with-nix) supplied Blood 0.0.30, static OpenSSL 3.5.9 and FFmpeg and FFplay 9.0.2. The publisher, relay and player ran on IPv4 loopback. We ran the long checks, builds and load tests separately.

### Build and client checks

The [server at `153cde8`](https://github.com/tatsuya0619/hakudo/commit/153cde850fb505d190de8f3a43f67d531f1d1de4) built a 5,116,947-byte executable on the Mac. SHA-256 was `d420a958170a61e2a11d9f757dc31cf2460185314edeca3c1b8c71cca26118e5`. The only dynamic library listed by `otool -L` was `/usr/lib/libSystem.B.dylib`.

- All 98 native tests passed in the normal build and separately with AddressSanitizer, UndefinedBehaviorSanitizer and both guard modes. The two sanitizer builds also passed the [Phase 9 TCP tests](../../experiments/phase9/test_audio.py). We used the same prebuilt OpenSSL archives. The VM checked 512 generated inputs per protocol, including both track orders in the SDP cases.
- With one queue slot we reproduced a delayed first pair of sender reports and a deferred report using an old timing estimate. Both cases passed after the change. The tests also cover a viewer that stops reading, a 16 KiB audio group, admission one byte below the required budget, and 17 viewers receiving 64 audio fragments apiece between two video fragments.
- In [the mixed subscription test](../../experiments/phase9/test_audio.py), 500 viewers requested both tracks, 250 requested video and 250 requested audio. We checked packets across a join, one fragmented AAC unit and a video delta frame, then checked that all 1,001 connections closed. Four runs passed, including one in the full audio suite. This checks routing at that fan-out. It does not establish sustained throughput.
- On macOS a stalled audio-only viewer with `--resync 1` skipped complete groups while a viewer of both tracks received all 150 groups. The audio-only viewer then received the next group without a new keyframe. Twelve repetitions and the full audio suite passed.
- We ran the [75-second publishing example](../../README.md#publish-with-aac-audio) on a free port with dummy devices. FFprobe identified 640×360 H.264 and stereo 48 kHz AAC-LC. Three FFplay processes subscribed to both tracks, audio alone and video alone. All three reached the end of the publication with no skipped groups or pictures and empty queues. The separate FFprobe connection closed after reading the stream metadata.

## Reproduce

Run these commands from the repository root in the development shell. Each test needs a fresh output directory. The RTSPS test issues temporary credentials and removes them at exit. CI runs the two 16-second playback commands and a short recovery check. To repeat the [macOS CI settings](#ci-viewers), add `--viewer ffmpeg` to both short playback commands. The short results recorded below use FFplay with the default audio clock.

```sh
./scripts/check
work=$(mktemp -d)
python3 -B experiments/phase9/playback.py "$work/audio"
python3 -B experiments/phase9/playback.py "$work/audio-tls" \
  --tls --reverse --rate 44100 --mono --packet-size 300
python3 -B experiments/phase9/recovery.py "$work/loss"
python3 -B experiments/phase9/player_control.py "$work/file"
python3 -B experiments/phase9/playback.py "$work/long" --duration 1800
python3 -B experiments/phase9/playback.py "$work/video-clock" --duration 1800 --sync video
```

### Decoding and offsets

1. [FFmpeg](../../experiments/phase9/playback.py) generates [`avsynctest`](https://ffmpeg.org/ffmpeg-filters.html#avsynctest) at 640×360 and 30 fps, with one event per second. It sends H.264 with a two-second GOP and AAC-LC at the specified sample rate. FFplay connects during the first GOP. The first complete IDR for this viewer is at source second 2.
2. FFplay uses dummy SDL audio and video outputs, software rendering and `-noframedrop`. The [filters](../../experiments/phase9/sync_markers.py) inspect the luma of a 64×32 patch and the end of each silence below −30 dB. They record timestamps on the same timeline. Subtracting each track's first timestamp would discard any initial skew.
3. Require every video frame from the join, a flash every 30 frames and continuous audio frames of 1,024 samples each. A difference of over 5 ms from a frame's expected interval fails the check. Allow one second of variation in total audio coverage for packets that straddle the join or remain buffered at EOF.
4. Exclude the boundary flash at the join because its first audio samples may precede the viewer and FFplay can report `NOPTS` for that IDR. Require each interior flash to match exactly one tone in order. Positive offsets mean the audio timestamp is later. Fail above 80 ms in either direction or if the median offset changes by more than one video frame (33.33 ms) between the first and last 60 pairs. Short trials use two equal windows of up to 60 pairs each.
5. Check the relay's packet and frame counters, the combined count of RTCP reports to the viewer, the queue at close and the budget after shutdown. Use one-second reports in the short checks. The long run uses the default ten-second interval.

The thresholds are project checks for synthetic input. The [negative controls](../../experiments/phase9/test_playback.py) include a 200 ms content shift with otherwise regular frame timestamps, a missing AAC frame, extra or missing onsets, and gradual drift. Timestamp precision does not imply equal accuracy at a physical output.

## Decoded results

The 16-second test expects 13 pairs from seconds 3–15. The 30-minute test expects 1,797 pairs from seconds 3–1,799. The per-minute summary starts with 57 pairs in minute zero. The drift calculation uses the first and last 60 pairs, so its first window also includes seconds 60–62.

| Short run | Video frames | AAC frames | Pairs | Maximum absolute offset | Change in median | RTCP reports to viewer |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [RTSP, 48 kHz stereo](phase-9/smoke-rtsp.json) | 420 | 657 | [13](phase-9/smoke-rtsp-offsets-us.json) | 0.054 ms | +0.0245 ms | 30 |
| [RTSPS, audio first, 44.1 kHz mono, 300-byte packets](phase-9/smoke-rtsps.json) | 420 | 613 | [13](phase-9/smoke-rtsps-offsets-us.json) | 0.026 ms | +0.001 ms | 30 |

The protected run uses a different sample rate, channel count, track order and packet size. We cannot attribute any difference between these rows to TLS alone.

### Thirty-minute runs

Both runs use the same 48 kHz stereo source and RTSP settings. Only the FFplay master clock changes. Each summary contains the decoded counts, relay counters and per-minute offsets. The links in the Pairs columns give the raw offsets in signed integer microseconds grouped by source minute. The [evidence tests](../../experiments/phase9/test_sync_evidence.py) recompute the results for all four runs. We keep half microseconds in the medians of even-sized windows. An independent calculation from the original filter logs caught a one-microsecond rounding discrepancy in one minute of the audio run. We recomputed the summaries from the logs. All individual offsets were unchanged.

| FFplay clock | Video frames | AAC frames | Pairs | Maximum absolute offset | First 60 median | Last 60 median | Change |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [Audio](phase-9/audio-clock.json) | 53,940 | 84,282 | [1,797](phase-9/audio-offsets-us.json) | 0.071 ms | 0.0205 ms | 0.017 ms | −0.0035 ms |
| [Video](phase-9/video-clock.json) | 53,940 | 84,282 | [1,797](phase-9/video-offsets-us.json) | 0.060 ms | 0.0265 ms | 0.023 ms | −0.0035 ms |

In each run Hakudo accepted 54,000 pictures and 84,363 AAC units. It sent the viewer 55,738 video packets, 3,596 audio packets and 360 RTCP reports. There were no RTP sequence gaps, damaged groups, skipped frames or queued packets at close. The peak age of a packet in the viewer's application queue was below 0.5 ms in both runs. This excludes the kernel and player buffers.

## Playback clock control

[FFplay](https://ffmpeg.org/ffplay.html#Main-options) defaults to the audio clock. We recorded its reported A–V clock difference separately from the decoded markers. The process running time includes startup and draining buffered media. The two diagnostics answer different questions.

| Master clock | FFplay clock samples | Absolute clock difference, p95 | Peak | Time from FFmpeg exit to FFplay exit |
| --- | ---: | ---: | ---: | ---: |
| Audio | 54,009 | 39 ms | 369 ms | 48.320 s |
| Video | 53,127 | 46 ms | 333 ms | 1.405 s |

Both peaks occurred within the first three seconds of playback. With the dummy devices, choosing video as master reduced the time spent finishing buffered media. It did not reduce the p95 difference between the player clocks. Neither value is a measure of speaker output. The small decoded marker offsets above do not imply that a live viewer saw and heard every event at the same instant.

### First long run

The first 1,800-second trial **timed out**. FFmpeg finished at 54,000 pictures and Hakudo recorded 84,363 complete AAC units. Neither track had a sequence gap or an incomplete unit. The relay sent 360 RTCP reports to the viewer, skipped no media and had no pending packets at close. Its peak viewer queue age was 285,625 ns. The final counters showed no remaining connections, shared packet bodies, references or queued packets.

After ten seconds of extra time, the dummy player still reported a playback clock of 1,762.80 s and nonempty audio and video queues. The harness terminated it. We excluded that partial decode from the results. The revised harness records the time between FFmpeg exiting and FFplay finishing. It allows up to 6% of the publication length for draining, with a minimum of ten seconds. The frame, continuity and marker checks still apply to the entire observation window.

### Local file control

We used the [same encoder, filters and dummy devices](../../experiments/phase9/player_control.py) to play a 32-second local MP4 without RTSP or Hakudo. We alternated which clock ran first over five pairs. Every player decoded 960 video and 1,500 audio frames. The [ten trials](phase-9/player-control.json) took 33.036 s with the audio clock and 32.216 s with the video clock at the median, measured from launch through exit. Within each pair, the audio run took 0.748–0.899 s longer.

The slowdown can occur in the local player with dummy output alone. These measurements do not isolate a particular SDL component or predict playback speed with a real audio device. We tested both choices separately on the long stream.

### CI viewers

The [first macOS CI run](https://github.com/tatsuya0619/hakudo/actions/runs/53286726433/job/165021763553) timed out during the 16-second RTSP test. In [another run with the video clock](https://github.com/tatsuya0619/hakudo/actions/runs/53288443856/job/165027129291), Hakudo counted all 480 pictures and 738 AAC units. FFplay still had not exited ten seconds after the publisher finished. Its last clock read 15.44 s and the compressed queues both displayed 0 KB. These readings do not establish that all frames decoded. We excluded both attempts. We could not reproduce this short playback timeout on the physical Mac mini.

macOS CI now uses FFmpeg as the viewer for the two audio checks. It keeps the source timeline with `-copyts`, passes frames through the same filters and discards decoded output with `-f null`. This checks live relay delivery and decoding without a playback device. It cannot test FFplay shutdown or measure the difference between playback clocks. Linux CI still uses FFplay. All three platforms use FFplay for video-only checks.

Both viewers must finish within the same deadline and pass the same frame count, audio continuity, offset and drift checks. On these inputs FFmpeg can write zero for the missing timestamp on the joining IDR where FFplay reports `NOPTS`. We still check the first picture and start the interval checks at the first usable timestamp. The [negative controls](../../experiments/phase9/test_playback.py) catch a zero timestamp later in the clip.

We ran [12 short checks](phase-9/decoded.csv) on the Mac mini using both viewers. Each decoded all four sample rate and channel combinations. All 12 checked 420 video frames and 13 interior flash and tone pairs. The largest absolute offset was 0.062 ms. In the CSV an empty packet size means the FFmpeg default. To reproduce a row, set `--viewer` and `--rate`, add `--mono` for one channel, `--reverse` for audio first, `--tls` for RTSPS and `--packet-size 300` where shown.

## Startup and audio packet count

We alternated the default and `--no-mux-delay` variants of the 16-second RTSP test for [five pairs](phase-9/muxdelay.csv). The latter adds `-muxdelay 0` on the FFmpeg sender. Each peak in FFplay's absolute `A-V` reading occurred within 0.06 s of its first numeric clock reading. All ten trials passed the same frame and marker checks.

| FFmpeg setting | Median peak clock difference | Median p95 clock difference | Audio RTP packets per viewer | Decoded AAC frames |
| --- | ---: | ---: | ---: | ---: |
| Default | 330 ms | 41 ms | 28 | 657 |
| `-muxdelay 0` | 110 ms | 40 ms | 659 | 659 |

The lower peak came with many more packets. With the default settings FFmpeg packed many short, quiet AAC frames into each packet. Different sound, packet sizes and encoders can change that balance. This comparison measures the player's clock readings with dummy devices. It does not measure live capture latency or the CPU cost of sending more packets.

## Loss and reconnect

The [recovery test](../../experiments/phase9/recovery.py) captures 18 seconds of synthetic H.264 and stereo AAC. It disables B-frames and sets the mux delay to zero to get a predictable loss site. We omit one audio RTP packet near second 3 and a middle fragment from the IDR at second 6, then replay over TCP. These are deliberate gaps in the publisher's RTP sequence. TCP itself delivers the supplied bytes in order.

In [three trials](phase-9/loss.json), the relay recorded one missing packet per track and no viewer queue skips. Before the video loss, the decoder saw one gap of two AAC frame intervals at the expected position. It decoded video through that gap. The viewer received no pictures from the damaged GOP and no audio in its interior. Both tracks resumed at the 8 s IDR. We checked intact flash and tone pairs at 4, 5 and 9 s, excluding the lost tone and the recovery boundary. A second viewer joined the same publication at 11 s and decoded 180 pictures and 281 audio frames from the next IDR. All five interior pairs matched.

### Replay timing on slow hosts

The [hosted macOS recovery check](https://github.com/tatsuya0619/hakudo/actions/runs/53289885294/job/165031690341) took about 32 seconds and failed the two-viewer check. The original replay waited 10 ms after each picture. Adding a further 50 ms to each wait on the Mac mini reproduced the failure. The 60-frame interval from the damaged keyframe to the next intact one then exceeded the default three-second recovery deadline. The first viewer disconnected with `idr_timeout`. The hosted failure did not log the reason for each disconnect, so we cannot confirm it had the same cause.

The replay now schedules each picture against the start of its segment at 100 pictures per second. Delayed wakeups no longer accumulate. The original three trials above used the older pacing. We repeated the complete test five times with the new schedule and added 0, 50, 100, 50 and 0 ms to each requested wait. All five decoded the expected sequence, including 180 pictures and 281 AAC frames after reconnecting. The [timing test](../../experiments/phase9/test_playback.py) simulates late wakeups without real sleeps. The server deadlines are unchanged.

## Video-only regression checks

We kept the [existing client and load checks](../development.md#check-real-clients-and-the-load-generator-on-a-mac-mini) separate from the new AAC tests. They exercise the H.264 path. They do not establish audio performance at high viewer counts.

All seven FFplay decodes matched the corresponding direct reference for 180 ordered frames. Two viewers joined the original packet profile, two joined the FFmpeg default profile and one joined each stream during simultaneous playback. The seventh used mutual TLS with the default profile.

We checked [nine reconnects](phase-9/recovery.json), three each after a planned departure, slow reads and stopped reads. Each new viewer connected on the first attempt and decoded the expected 120 or 60 frames. We compared the frame checksums from every FFplay log with the direct references.

The [client counts](phase-9/clients.csv) cover seven Hakudo cases and two MediaMTX v1.23.0 cases. We checked the SHA-256 digests of the input and MediaMTX against [Phase 3](phase-3/load.json). Both captures decoded to the same 60-frame reference. These are single checks of delivery behavior. They cannot establish a speed difference.

| Hakudo case | Regular viewers | Packets delivered to regular viewers | Other viewers |
| --- | ---: | ---: | --- |
| Steady | 1 | 4,528 / 4,528 | None |
| Steady | 10 | 45,280 / 45,280 | None |
| Steady | 100 | 452,800 / 452,800 | None |
| Join midstream | 99 | 448,272 / 448,272 | One waited for an IDR |
| Reconnect | 99 | 448,272 / 448,272 | One waited for an IDR |
| Slow reads | 95 | 430,160 / 430,160 | Five queue timeouts |
| Stopped reads | 95 | 430,160 / 430,160 | Five queue timeouts |

The regular viewers had no duplicates, reordering or disconnections. Each Hakudo run returned to six open file descriptors with no active connections, packet references or queued entries. The packet counts for regular viewers matched [Phase 3](phase-3.md).

In both the join and reconnect checks, Hakudo skipped the 166 packets before the first complete IDR. MediaMTX sent them. Both delivered all 3,625 packets starting at that IDR. The five slow readers received 3,490 packets in total and the five stopped readers also received 3,490, including buffered data read after resuming. Those counts differed from Phase 3 (3,563 and 2,638), but both checks again ended with five `queue_timeout` disconnects.

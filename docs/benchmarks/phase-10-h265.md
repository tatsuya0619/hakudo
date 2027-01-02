# H.265 verification

[Plan](../phases/10-h265.md) · [Design](../decisions/0020-h265.md) · [Protocol observations](../research/h265.md) · [Operator guide](../relay.md#video-formats)

On 2027-01-03 JST we tested [the relay at `7f821dc`](https://github.com/tatsuya0619/hakudo/commit/7f821dc36af225f1e354fbd11f78a70c71beb088) on a Mac mini with 14 logical CPUs and macOS 27.3.1 arm64. The [Nix shell](../development.md#set-up-the-development-environment-with-nix) supplied Blood 0.0.30, OpenSSL 3.5.9, FFmpeg and FFplay 9.0.2, x265 4.3, Python 3.14.10 and Go 1.27.4. All media was synthetic and all traffic stayed on loopback. These checks cover delivery and decoding. We have no measurements of camera compatibility, physical output timing, LAN jitter or sustained HEVC capacity.

## Packet forwarding

The [packet probe](../../experiments/phase10/hevc_packets.py) captures FFmpeg's SDP and interleaved packets for 640×360 `testsrc2` at 30 fps with a 60-frame GOP. It publishes those bytes to Hakudo and connects a viewer before sending any media. The [viewer](../../experiments/phase3/wire.py) substitutes the output SSRC in each expected packet and compares every byte. The probe also checks the end of the stream and the source counters.

| Encoder setting | Pictures | RTP packets | IDR | CRA |
| --- | ---: | ---: | ---: | ---: |
| Default open GOP, ultrafast | 180 | 342 | 1 | 2 |
| Closed GOP | 180 | 345 | 3 | 0 |
| Repeated parameter sets, 500 B packets | 180 | 921 | 3 | 0 |
| Two slices, 1,200 B packets | 180 | 509 | 3 | 0 |
| 10-bit, 640 B packets | 120 | 470 | 2 | 0 |
| `temporal-layers=1`, 1,000 B packets | 120 | 335 | 1 | 1 |
| Access unit delimiters | 120 | 296 | 2 | 0 |
| 10-bit with BT.2020 and PQ signaling | 120 | 332 | 2 | 0 |
| Veryfast preset | 120 | 237 | 1 | 1 |
| Medium preset | 120 | 238 | 1 | 1 |

All 4,025 packets across 1,440 pictures matched in each of three runs. Packet counts describe this build. The two-slice case uses one worker pool thread for wavefront parallel processing. With pools disabled, FFmpeg sometimes exited during capture before the probe started Hakudo. The earlier successful capture with that setting had 553 packets and also matched. The [parser tests](../../server/h265_tests.blood) cover temporal sublayers explicitly.

## Open GOP recovery

The [recovery test](../../experiments/phase10/open_gop.py) fixes the B-frame pattern and decodes all 180 frames directly with FFmpeg. It replays the capture through two Hakudo processes. One viewer starts at the beginning. A second joins after 37 pictures. The publisher omits picture 37 (zero-based, three RTP packets) and sends the rest in decoding order. Both viewers can start or resume at the first CRA.

| Viewer | Expected display indices | Decoded frames |
| --- | --- | ---: |
| Direct | 0–179 | 180 |
| Late join | 60–179 | 120 |
| Recovering | 0–36 and 60–179 | 157 |

All three runs matched the complete ordered lists of frame checksums. The test also rejects missing reference and corruption messages. In a control, forwarding all RASL pictures to a recovering decoder produced reference errors even with 157 decoded frames. Dropping them at the first relay instead left only 98 frames at the recovering viewer. The [optional PLAY header](../decisions/0020-h265.md#chained-relays) keeps those packets between Hakudo relays. A third-party source may still create a gap.

## Timing

The [playback check](../../experiments/phase10/playback.py) publishes `avsynctest` at 640×360 and 30 fps, with 48 kHz stereo AAC-LC. Each row uses one live publisher and two separate Hakudo relays pulling over plaintext RTSP. Viewers connect to the relays with mutual TLS. The MediaMTX cases also include a viewer on the source itself. The two upstream settings are independent of the clock chosen on each Hakudo path.

Each viewer decoded 240 pictures over eight seconds. We checked the [timestamps of seven interior flashes and tones](phase-9.md#decoding-and-offsets), with a limit of 80 ms and at most one video frame of drift. The first picture can have a missing timestamp in FFplay or zero in FFmpeg. It counts toward the picture total and stays out of the timing comparison. The table shows the largest absolute offset in each passing run. [Saved measurements](phase-10-h265.json) include AAC frame counts and the [evidence test](../../experiments/phase10/test_evidence.py) recomputes the offsets.

| Source and client | Direct | `clock=sender` | `clock=arrival` |
| --- | ---: | ---: | ---: |
| Hakudo, FFmpeg | — | 0.056 ms | 0.275 ms |
| Hakudo, FFplay | — | 0.021 ms | 9.273 ms |
| MediaMTX, low-delay encoder, FFmpeg | 24.404 ms | 24.418 ms | 8.019 ms |
| MediaMTX, original sender times, FFmpeg | 0.034 ms | 0.033 ms | 14.877 ms |
| MediaMTX, replaced sender times and B-frames, FFmpeg | Failed | Failed | 14.808 ms |

- With Hakudo upstream we joined at second 4. With MediaMTX v1.23.0 we joined at second 12 to allow time for sender reports. The FFmpeg runs used `--rtcp-ms 1000` on the relay. FFplay used the server default of 10,000 ms with dummy output.
- The low-delay encoder uses `-tune zerolatency -muxdelay 0` and no B-frames. The other runs use a fixed pattern of three B-frames. MediaMTX preserves the publisher's timing with [`useAbsoluteTimestamp: true`](../rtsp-pull.md#check-audio-synchronization) in the fourth row.
- In the last row, both direct and sender playback failed the initial tone check. Pairing the seven later markers by position for diagnosis suggested about 414 ms and 449 ms of audio lag respectively. Those pairs are unverified. With the same live source the arrival estimate passed. This estimate can introduce errors under [unequal delivery delays](phase-10-pull.md#unequal-delivery-delays). Keep sender timing for sources with reliable reports.
- In an earlier experiment a fresh viewer received all the RASL packets after the first CRA. FFmpeg decoded 240 pictures but the first two timed pictures were 66.7 ms apart. Filtering the dependent pictures restored normal intervals. Freezing the arrival estimate at the first CRA also produced about 154 ms of apparent offset on a reordered stream. Keeping the original [first IDR or 12-picture rule](../decisions/0019-rtsp-pull.md#optional-arrival-estimate) reduced the largest offset to 9.21 ms on the same input.

In a separate 75-second protected run through two Hakudo processes with `clock=sender` and `--rtcp-ms 10000`, FFmpeg decoded 2,250 video and 3,514 AAC frames. The largest absolute offset over 74 pairs was 0.036 ms. Median offset changed by −0.003 ms between the two halves. The [script](../../experiments/phase10/playback.py) writes the per-run offsets to `offsets-us.json`.

## Regression checks

- The final Mac run passed 137 native tests, five generated properties with 512 cases each in the VM, Go vet and race checks, and 225 Python tests. We also ran the native suite with `--asan`, `--ubsan`, `--guard` and `--guard=underflow`. The 27 Phase 10 Python tests passed against both sanitizer builds.
- We ran `./scripts/check` and [H.264 playback with FFmpeg defaults](phase-6.md) on [the parser split](https://github.com/tatsuya0619/hakudo/commit/7faec23956c0ef633158ee789fcbdd6a1c10bc13) before adding HEVC. Both FFplay viewers matched the 180-frame reference.
- With both codecs enabled, seven H.264 sessions matched the reference and all nine [reconnect checks](phase-3.md) succeeded. H.264 with AAC passed on loopback, with protected playback and through a second relay.
- We shortened the [two README publishers](../../README.md#add-a-second-stream) to 240 frames. FFprobe reported H.264 at 1280×720 and HEVC at 640×360. Both simultaneous FFplay viewers joined midstream. Each sequence of 180 frames matched its own direct reference. [TCP tests](../../experiments/phase10/test_hevc.py) also reuse identical payload types and SSRCs on different paths and replace a pulled H.265 stream with H.264.
- The [seven H.264 load cases](../../experiments/phase3/load.py) used the Phase 2 input with 1, 10 or 100 viewers. Regular viewers received all 2,259,472 expected RTP packets without cuts, duplicates or reordering. Five deliberately slow readers and five stalled readers exceeded the default queue timeout in their respective cases. We ran the cases serially without concurrent builds. We did not compare throughput.
- On this build [startup reservations](../relay.md#how-the-reservations-work) rose by 40 B per path slot. The default plaintext process reserves 67 slots, for an increase of 2,680 B. The connection slot stayed at 536 B. These values describe budget accounting. RSS depends on the workload.

## Reproduce

From the repository root inside [the Nix shell](../development.md#set-up-the-development-environment-with-nix), use the scripts from this checkout with a fresh output directory. CI runs the open GOP check and the short H.265 pull with `--tls` using one sender-clock viewer.

```sh
work=$(mktemp -d)
(ulimit -Sn 2048 && ./scripts/check)
python3 -B experiments/phase10/hevc_packets.py "$work/packets"
python3 -B experiments/phase10/open_gop.py "$work/open-gop"
pull=experiments/phase10/playback.py
python3 -B "$pull" "$work/short" --codec h265 --tls
python3 -B "$pull" "$work/long" --codec h265 --tls --seconds 75 --rtcp-ms 10000
python3 -B "$pull" "$work/clocks" --codec h265 --tls --compare-clocks
python3 -B "$pull" "$work/player" --codec h265 --tls --compare-clocks --viewer ffplay --rtcp-ms 10000
```

For the source comparison, set `mtx` to the [Phase 2 macOS executable](phase-2-method.md). The script checks its digest. The last command intentionally reproduces the problematic timing and can return a failure. Inspect `result.json` and each viewer's `video.log` and `audio.log`. A failure for any viewer fails the command, including the direct comparison.

```sh
python3 -B "$pull" "$work/low" --codec h265 --tls --compare-clocks --mediamtx "$mtx"
python3 -B "$pull" "$work/preserved" --codec h265 --tls --compare-clocks --mediamtx "$mtx" \
  --publisher-defaults --absolute-timestamps
python3 -B "$pull" "$work/replaced" --codec h265 --tls --compare-clocks --mediamtx "$mtx" \
  --publisher-defaults
```

Use the [development guide](../development.md#verify-playback-without-a-display) for H.264 playback. Run `python3 -B experiments/phase3/load.py "$work/load" --mediamtx "$mtx"` separately on a quiet Mac for the delivery checks.

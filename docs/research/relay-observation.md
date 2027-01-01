# MediaMTX input and output for 2 viewers

[Research summary](index.md) · [Code paths](mediamtx.md) · [Input generation and decoding](rtsp.md)

**We propose `-pkt_size 1200` for the comparison input.** With this video, FFmpeg's default packet size triggered repacketization in MediaMTX. With a lower limit, all bytes except the SSRC matched the input apart from 1 packet at startup. This functional test checks whether we can match packets before measuring how long each one takes to pass through the relay.

The provisional value of 1,200 B leaves room below the repacketization threshold. Compared with 1,452 B, it may increase the packet count and number of send calls for the same video. Use 1,452 B to test the boundary and omit the option to check default behavior. Keep results for different conditions separate.

## Observations

We used [MediaMTX v1.23.0](https://github.com/bluenviron/mediamtx/releases/tag/v1.23.0) and FFmpeg and FFplay 9.0.2 on a Mac mini running macOS 27.3.1 arm64. The H.264-only input used `testsrc2` at 160×90 and 10 fps, with 16 frames, a GOP of 8, and no B-frames. For each row, we started a new stream and sent 20 input packets. Lengths include the RTP header and exclude the 4-byte TCP interleaving header.

| FFmpeg option | Maximum input length | Output per viewer | Maximum output length | Output NAL types | Frames decoded by FFplay |
| --- | ---: | ---: | ---: | --- | ---: |
| `-pkt_size 1200` | 1,200 B | 19 packets | 1,200 B | 5 FU-A, 14 non-IDR | 16 |
| `-pkt_size 1452` | 1,452 B | 19 packets | 1,452 B | 5 FU-A, 14 non-IDR | 16 |
| Default | 1,472 B | 21 packets | 1,452 B | 2 STAP-A, 5 FU-A, 14 non-IDR | 16 |

- **First PLAY.** Both viewers received only the track URL in `RTP-Info`. Before the first send, gortsplib [leaves the sequence number and timestamp unset](https://github.com/bluenviron/gortsplib/blob/d738b769d2f6ce01dc80caadc96b2ef19cfefd16/server_stream_format.go#L61-L88) and [adds the track URL](https://github.com/bluenviron/gortsplib/blob/d738b769d2f6ce01dc80caadc96b2ef19cfefd16/server_session.go#L275-L302). [RFC 2326 §12.33](https://datatracker.ietf.org/doc/html/rfc2326#section-12.33) specifies at least 1 parameter after the URL. The observed response should not define the protocol requirements.
- **Stream startup.** After `RECORD`, we held all data until both viewers completed `PLAY`. At 1,200 B and 1,452 B, the output omitted the initial supplemental information (SEI, NAL type 6). Forwarding began with the second packet, the first fragment of the first IDR. This matches the [H.264 timestamp logic](https://github.com/bluenviron/gortsplib/blob/d738b769d2f6ce01dc80caadc96b2ef19cfefd16/pkg/format/h264.go#L128-L187). Until the library [determines the first PTS](https://github.com/bluenviron/gortsplib/blob/d738b769d2f6ce01dc80caadc96b2ef19cfefd16/pkg/rtptime/global_decoder.go#L58-L96), [ToStream returns early](https://github.com/bluenviron/mediamtx/blob/0127b6324b581efb6d3400dcd800b7c94b012a31/internal/protocols/rtsp/to_stream.go#L73-L90). Never exclude the first packet of every input by default.
- **Fan-out.** The connections used channels `0-1` and `2-3`. In each run, both viewers received identical RTP packet sequences. Every output SSRC matched the corresponding viewer's `SETUP` response and differed from the input SSRC. For the first 2 conditions, apart from the SEI above, we checked every byte except the SSRC, including sequence numbers, timestamps, and payloads.
- **Repacketization.** With no size option, the log showed `1472 > 1452`. The first packet was a STAP-A containing multiple NAL units, and the packet count changed. A size of exactly 1,452 B did not trigger repacketization. When we published directly from FFmpeg in a separate test, the same informational message appeared only when we omitted the size option. See the [switching conditions](mediamtx.md).

## Reproduction steps

Run these commands at the repository root on a trusted Mac with a single user. Reserve `127.0.0.1:18554` for this unauthenticated test and keep other services off that address. The package targets darwin_arm64. We checked the SHA-256 against the [GitHub release metadata](https://api.github.com/repos/bluenviron/mediamtx/releases/tags/v1.23.0).

In terminal 1, start the server with the [test configuration](../../experiments/phase1/rtsp-only.yml). Check the log to confirm that it listens for TCP connections only at this address.

```sh
(
  set -eu
  work=$(mktemp -d)
  curl -fsSL https://github.com/bluenviron/mediamtx/releases/download/v1.23.0/mediamtx_v1.23.0_darwin_arm64.tar.gz -o "$work/mtx.tar.gz"
  echo "b1de2d7b13fa7c902c1bbd484f8ac90ff2b53cade58b1b893192aa734914b80a  $work/mtx.tar.gz" | shasum -a 256 -c -
  tar -xzf "$work/mtx.tar.gz" -C "$work" mediamtx
  env -i PATH=/usr/bin:/bin "$work/mediamtx" "$PWD/experiments/phase1/rtsp-only.yml"
)
```

In terminal 2, run one command at a time. Before each new run, check the server log to confirm that the previous stream has ended. When you finish testing, press Ctrl+C in terminal 1 to stop the server.

```sh
python3 experiments/phase1/rtsp-probe.py --mediamtx --pkt-size 1200
python3 experiments/phase1/rtsp-probe.py --mediamtx --pkt-size 1452
python3 experiments/phase1/rtsp-probe.py --mediamtx
```

The [capture code](../../experiments/phase1/rtsp-probe.py) collects the SDP and packet sequence from FFmpeg. The [test client](../../experiments/phase1/mediamtx_probe.py) sends them to MediaMTX. Read through the 16th marker on each of the 2 viewer connections and compare the RTP packets. We replayed the input and one viewer's output separately to FFplay, with the output on channel 0. In every condition, the `showinfo` checksums matched in order for all 16 frames of input and output. The replay excluded output RTCP.

The test covers successful operation with these specific versions and this input. We buffered all data before starting and sent it in one burst. We did not evaluate real-time playback, per-packet timings, steady load, slow viewers, or trailing data after the marker. [Phase 2](../phases/02-benchmark.md) will check the first displayed frame and how to count missing packets for each input.

### Check the repacketization threshold when publishing directly from FFmpeg

Leave the same server running. Use terminal 2 and run no other tests at the same time. The command below omits the size option. After confirming on the server that the stream has ended, repeat with `-pkt_size 1452` immediately before the URL, then with `-pkt_size 1200` in a separate run. This check examines only the input and logs, with no viewers.

```sh
ffmpeg -hide_banner -loglevel error -f lavfi -i testsrc2=size=160x90:rate=10 \
  -frames:v 16 -an -c:v libx264 -threads 1 -g 8 -bf 0 -sc_threshold 0 \
  -f rtsp -rtsp_transport tcp rtsp://127.0.0.1:18554/live
```

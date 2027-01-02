# Pull a stream from another RTSP server

Hakudo can connect to a camera or another server and share its stream with local viewers. One connection to the source serves every viewer on that path. Hakudo starts pulling at startup, even without viewers.

**Use a trusted source on loopback or an isolated private network.** The connection to the source is plaintext RTSP over TCP. Anyone with access to that traffic could read or change it. [Protected access](protected-access.md) secures the connections that clients make to Hakudo. It does not secure the upstream connection. Keep credentials and secret tokens out of URLs.

## Try it on one machine

1. [Build Hakudo](../README.md#try-it-in-one-terminal). In one terminal, start a source server.

   ```sh
   ./server/hakudo --port 9554
   ```

2. In the Nix shell in another terminal, publish test video to that server.

   ```sh
   ffmpeg -hide_banner -re -f lavfi -i testsrc2=size=640x360:rate=30 \
     -an -c:v libx264 -threads 1 -preset veryfast -g 60 -sc_threshold 0 \
     -f rtsp -rtsp_transport tcp rtsp://127.0.0.1:9554/source
   ```

3. In a third terminal at the repository root, create a private test directory. Start the second relay with a different path and port.

   ```sh
   work=$(mktemp -d)
   printf '%s\n' '/front rtsp://127.0.0.1:9554/source' > "$work/pulls.txt"
   ./server/hakudo --port 8554 --pulls "$work/pulls.txt" --health-ms 1000
   ```

4. Wait for `event=pull_live` and increasing `frames` in `event=health`. In a fourth terminal in the Nix shell, watch the local path.

   ```sh
   ffplay -autoexit -rtsp_transport tcp rtsp://127.0.0.1:8554/front
   ```

   For a machine without a display, inspect the stream instead.

   ```sh
   ffprobe -v error -rtsp_transport tcp -show_entries stream=codec_name \
     -of default=nw=1 rtsp://127.0.0.1:8554/front
   ```

   Expect `codec_name=h264`. Stop FFmpeg with Ctrl+C and start it again. After another `pull_live`, reopen the viewer. Stop both servers when done.

To check H.264 or H.265 with AAC through two relays, see the [headless playback tests](development.md#verify-playback-without-a-display).

## Configure your source

Replace the test row with a source you operate. The file can name several streams.

```text
/front rtsp://192.168.10.20:554/Streaming/Channels/101
/garage rtsp://10.0.1.30/live?channel=1&subtype=0 clock=arrival
```

- Give each row a unique [local path](relay.md#stream-names) and a URL separated by whitespace. Omit the trailing slash from the local path. Keep the file outside the repository. Restart Hakudo to change it.
- An optional third field selects the [clock for that path](#check-audio-synchronization). Omit it or use `clock=sender` to follow the source. Use `clock=arrival` only if the source replaces or omits the original timing. Other values and extra fields prevent startup.
- Use a regular UTF-8 file of at most 64 KiB. Include at least one mapping. Blank lines and lines that start with `#` after whitespace are ignored. Each mapping uses ASCII.
- Use `rtsp://`, a numeric IPv4 address, an optional port and a path starting with `/`. The default port is 554. The address must be `127.0.0.1` or in `10.0.0.0/8`, `172.16.0.0/12` or `192.168.0.0/16`. The maximum URL length is 2,048 bytes. Use ordinary path segments and percent-encode spaces. Optional query parameters stay upstream.
- The client rejects user information, fragments, other hosts in track controls and a direct connection to its own listener. It does not follow redirects. Avoid loops involving more than one relay.
- Use [H.264 or H.265](relay.md#video-formats) with optional [AAC-LC](relay.md#aac-audio) over interleaved TCP. See the [source controls](research/rtsp-pull.md) and [H.265 packet checks](research/h265.md). Upstream passwords, RTSPS, UDP, audio-only sources and transcoding are outside this version.
- On H.265 pulls, Hakudo adds the optional [`Hakudo-RASL: forward` header](decisions/0020-h265.md#chained-relays) to `PLAY`. This lets the downstream relay handle pictures that depend on earlier frames. A source that drops these packets can cause an extra wait for a keyframe. If this happens and you control the encoder, try a closed GOP with frequent IDRs.
- On a [protected listener](protected-access.md), grant at least one client `view` access to each local path. The upstream needs no client grant. An authorized push to a reserved path gets `455`, even while the source is offline. Publish other streams on different paths.

## Check audio synchronization

Compare a viewer on Hakudo with a viewer connected directly to the same source. Check the initial offset and watch through at least two [report intervals](relay.md#track-clocks). A stream can start out of sync even without packet loss or later jumps.

- **Audio starts early or late.** Check that both tracks have reliable sender reports. If the source is MediaMTX v1.23.0 and the publisher supplies accurate times, set `useAbsoluteTimestamp: true` under the relevant path, as in the example below. Wait for both mappings and a new keyframe before judging playback. MediaMTX can [skip packets at startup](research/rtsp-pull.md#where-the-two-clocks-come-from) with this setting.
- **You control only the FFmpeg publisher.** For the tested libx264 or libx265 publisher with AAC, try `-tune zerolatency -muxdelay 0` before the RTSP output. With libx265, remove any explicit request for B-frames in this mode. Compare the [H.264](benchmarks/phase-10-pull.md#when-the-source-clock-changes) and [H.265](benchmarks/phase-10-h265.md#timing) results with your existing settings.
- **The source does not provide reliable sender reports.** Try `clock=arrival` on that row only, as for `/garage` above. Restart Hakudo and repeat the comparison. The estimate uses the duration of the first complete AAC group and the arrival of complete video pictures. It works best with steady delivery. Different delays on the two tracks, bursts and independent clock drift can all introduce error.
- **The source clock changes during playback in sender mode.** Hakudo applies small corrections gradually. If the source deliberately changes the relative timing by more than 80 ms, reopen the viewer after the source stabilizes. Reconnecting cannot repair an incorrect source clock. In arrival mode the estimate stays fixed until the upstream connection restarts. Reopening a viewer alone will reuse that estimate.

In the [H.265 loopback check](benchmarks/phase-10-h265.md#timing), an open GOP with B-frames and replaced sender times failed the 80 ms A/V check both directly and through Hakudo. Preserving the source clock passed. When the source replaced those times, the arrival estimate also passed on loopback. Compare both modes on your own network.

Add the setting to the existing MediaMTX path for the publisher. Replace `live` with the source path.

```yaml
paths:
  live:
    source: publisher
    useAbsoluteTimestamp: true
```

## Check a connection

The relay identifies a pull by its position among the mappings, starting at `pull=1`. It logs no source URL. Use `token` on connection events to match `gen` on [health and end events](relay.md#monitor-frame-progress).

| Event or symptom | Meaning and action |
| --- | --- |
| `event=ready` | The listener and reservations are ready. Check each source separately. |
| `event=pull_live` | The upstream accepted `PLAY`. Check `frames`, `idr` and `cra` for actual video. Viewers need a fresh keyframe. |
| `event=pull_retry` | Read `reason` and `delay_ms`. For `pull_status`, check `status` on the preceding `closed` event. A 401 means the source requires credentials. |
| `connect` or `connect_timeout` | Check the configured IP, port, network and source listener. |
| `pull_control` or `pull_transport` | Check the track URLs and support for TCP unicast. |
| `request_timeout`, `keepalive_timeout` or `publisher_timeout` | The reply, session check or media missed its deadline. Check the source and the [time limits](relay.md#connection-lifetime-and-budgets). |
| Viewer gets `404` | The stream is offline or the local path is wrong. An ungranted client on a protected listener gets `403` first. |

The relay retries after 1, 2, 4, 8, 16 and then 30 seconds. A complete video frame resets the delay for the next disconnect. Each new attempt uses a new connection. Viewers on the old stream finish queued data and disconnect. Reopen the local URL after the source returns. Other paths stay active.

Each row reserves one connection and [path memory](relay.md#how-the-reservations-work) until shutdown. Allow enough additional connections and memory for viewers and other publishers. To stop retries, stop the relay and remove the row before restarting.

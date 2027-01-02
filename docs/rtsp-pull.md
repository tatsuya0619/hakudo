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

For a single command that checks H.264 with AAC through two relays, see the [headless playback tests](development.md#verify-playback-without-a-display).

## Configure your source

Replace the test row with a source you operate. The file can name several streams.

```text
/front rtsp://192.168.10.20:554/Streaming/Channels/101
/garage rtsp://10.0.1.30/live?channel=1&subtype=0
```

- Give each row a unique [local path](relay.md#stream-names) and a URL separated by whitespace. Omit the trailing slash from the local path. Keep the file outside the repository. Restart Hakudo to change it.
- Use a regular UTF-8 file of at most 64 KiB. Include at least one mapping. Blank lines and lines that start with `#` after whitespace are ignored. Each mapping uses ASCII.
- Use `rtsp://`, a numeric IPv4 address, an optional port and a path starting with `/`. The default port is 554. The address must be `127.0.0.1` or in `10.0.0.0/8`, `172.16.0.0/12` or `192.168.0.0/16`. The maximum URL length is 2,048 bytes. Use ordinary path segments and percent-encode spaces. Optional query parameters stay upstream.
- The client rejects user information, fragments, other hosts in track controls and a direct connection to its own listener. It does not follow redirects. Avoid loops involving more than one relay.
- Use [H.264 with optional AAC-LC](relay.md#aac-audio) over interleaved TCP. See the [supported session descriptions](research/rtsp-pull.md) for the exact fields. Upstream passwords, RTSPS, UDP, H.265, audio-only sources and transcoding are outside this version.
- On a [protected listener](protected-access.md), grant at least one client `view` access to each local path. The upstream needs no client grant. An authorized push to a reserved path gets `455`, even while the source is offline. Publish other streams on different paths.

## Check a connection

If audio jumps or drifts, compare the same stream directly from its source. Hakudo applies updates to the audio and video clocks it receives. In [MediaMTX tests](benchmarks/phase-10-pull.md#when-the-source-clock-changes), the publisher settings and the time a viewer joined affected synchronization even with no packet loss.

The relay identifies a pull by its position among the mappings, starting at `pull=1`. It logs no source URL. Use `token` on connection events to match `gen` on [health and end events](relay.md#monitor-frame-progress).

| Event or symptom | Meaning and action |
| --- | --- |
| `event=ready` | The listener and reservations are ready. Check each source separately. |
| `event=pull_live` | The upstream accepted `PLAY`. Check `frames` and `idr` for actual video. Viewers need a fresh keyframe. |
| `event=pull_retry` | Read `reason` and `delay_ms`. For `pull_status`, check `status` on the preceding `closed` event. A 401 means the source requires credentials. |
| `connect` or `connect_timeout` | Check the configured IP, port, network and source listener. |
| `pull_control` or `pull_transport` | Check the track URLs and support for TCP unicast. |
| `request_timeout`, `keepalive_timeout` or `publisher_timeout` | The reply, session check or media missed its deadline. Check the source and the [time limits](relay.md#connection-lifetime-and-budgets). |
| Viewer gets `404` | The stream is offline or the local path is wrong. An ungranted client on a protected listener gets `403` first. |

The relay retries after 1, 2, 4, 8, 16 and then 30 seconds. A complete video frame resets the delay for the next disconnect. Each new attempt uses a new connection. Viewers on the old stream finish queued data and disconnect. Reopen the local URL after the source returns. Other paths stay active.

Each row reserves one connection and [path memory](relay.md#how-the-reservations-work) until shutdown. Allow enough additional connections and memory for viewers and other publishers. To stop retries, stop the relay and remove the row before restarting.

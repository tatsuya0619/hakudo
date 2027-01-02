# Recover a stalled stream

[Publish and watch](development.md#publish-and-watch-a-stream) · [Read the logs](relay.md#read-the-logs) · [Connection limits and memory budgets](development.md#set-connection-and-memory-limits)

First check whether the problem affects one viewer, one [path](relay.md#stream-names) or the whole server. If one publisher stops, reconnect that publisher and its viewers. Leave other paths running. Restarting Hakudo interrupts all paths.

## Where to restart

| Symptom | What to check | How to recover |
| --- | --- | --- |
| A protected connection fails before RTSP | Check for `tls_handshake` or `handshake_timeout`. Check the server IP, port, IP SAN, CA, client certificate and system clocks. | Use [the complete TLS options](protected-access.md#start-the-relay) on the relay and both clients. Keep server verification enabled. Replace expired certificates and update the grants before restarting. |
| A client gets 403 | Compare the exact path, role and client certificate fingerprint with the active grants. | Use the correct client identity or update the grants and restart. A refusal says nothing about whether the path has a publisher. |
| A publication reports `state=stalled` | Group [health samples](relay.md#monitor-frame-progress) by `path_id` and `gen`. Check `rtp`, `frames` and `frame_age_ms`. | Check input and connectivity if packet counts stop. If packets continue, check incomplete frames, damage and keyframes. Reconnect the publisher and its viewers if needed. |
| A source logs `pull_retry` | Use the `pull` number, `reason` and [pull diagnostics](rtsp-pull.md#check-a-connection) to identify the failing source. | Restore the source and wait for `pull_live` and fresh frames. Reopen viewers. The relay retries automatically. |
| A publisher gets 455 on `ANNOUNCE` | Is another publisher using that name or does the pull file reserve it? | Choose a different path or stop the old publisher. A configured pull owns the path even while offline. |
| A client gets 503 | Check `closed` for `stream_limit` or `process_limit`. | Free capacity on that path or across the process, respectively. Allow time for old viewers to drain. Review the [budgets](relay.md#connection-lifetime-and-budgets) before restarting. |
| Video plays without sound | Check for `-an` on either client and for `event=audio_health` with increasing `aus`. | Use the [AAC example](../README.md#publish-with-aac-audio). If `aus` stops increasing, check the audio input and `missing` and `damaged` counts. Allow for multiple audio frames in one packet. |
| The publisher gets 415 | Check the [input diagnostics](relay.md#input-diagnostics) in `closed`. | For `unsupported_audio`, choose [AAC-LC](relay.md#aac-audio) or remove audio with `-an`. For `unsupported_codec`, publish [H.264 or H.265](relay.md#video-formats). Retry on a new connection. |
| The publisher disconnects while sending | Check for `rtp_too_large`, `frame_bytes` or `payload_type_mismatch`. | Check the packet limit, peak frame size and agreement between SDP and RTP. Restart the publisher and reconnect viewers. |
| A viewer disconnects during setup or playback with `stream_pressure` | The path needs room for incoming video. Check both [budgets](relay.md#how-the-reservations-work) and old queues still draining on this path. | Free capacity and reconnect the affected viewer. If the publisher also closed with `stream_limit` or `process_limit`, restart that publisher first and reconnect its viewers. |
| Only 1 viewer stopped | Look for `reason=queue_timeout`, `queue_packets`, `queue_bytes`, or `read_error` in `closed`. | Restore the client's ability to read and restart that viewer. Leave the publisher and other viewers running. If the connection keeps dropping, increase the retry interval and review the client's processing speed and the stream bit rate. |
| A client cannot join | Check `refused` for `connection_limit` or `memory_limit`. | Close unused connections and retry. Check connection slots, available file descriptors (FDs), and both the stream and total budgets. Restart the server to change limits. |
| A viewer gets 404 or 454 at startup | Does the path match exactly, including case? Did the publisher complete `RECORD`? Is the viewer reusing a previous Session? | If the stream is active, open a new TCP connection. Repeat DESCRIBE, SETUP, and PLAY in order and wait for the first complete IDR or H.265 CRA picture. If the stream has ended, restart the publisher first. |
| All viewers of a path stopped and the log shows `source_end` | Find the publisher's close reason for the same `gen`. Check `incomplete`, `damaged`, and `missing`. | Check whether the publisher stopped, went silent, or sent unexpected input. Fix and reconnect the publisher first, then restart its viewers. The relay does not retransmit old partial frames. |
| The server won't start or has exited | Check stderr, startup arguments, the listen port, and `ulimit -n`. | Follow the steps below to restore the server, publisher, and viewers in that order. |

For protected sessions, use the [RTSPS viewer command](protected-access.md#watch-and-check-access). For a new plaintext loopback session, use the command below. Replace `8554` with the `port` in `ready` and `/live` with the affected path. By default, the server does not reconnect viewers automatically. The client must restart FFplay or retry.

```sh
ffplay -autoexit -an -rtsp_transport tcp rtsp://127.0.0.1:8554/live
```

## Restart the server

1. Stop all publishers that are still running. Press Ctrl+C in the terminal running the test instance of Hakudo. In `stopped`, check that `active`, `refs`, `bodies`, `queued`, `bytes`, and `stream` are all 0. Forced termination leaves no such log entry.
2. Start the same executable with the original arguments. For protected access, restore all five access options and confirm `transport=rtsps`. For the local defaults, run `./server/hakudo` from the repository root. Wait for `ready` before publishing. To switch ports, pass `--port 0` to select a free port and update both the publishing and viewing URLs.
3. Publish the [local H.264 sample](development.md#publish-and-watch-a-stream) or the [protected sample](protected-access.md#publish) and bring viewers back 1 at a time. Start with a new Session and playback position. If playback fails, compare the input with the sample. It uses FFmpeg's default packet size, no audio and an IDR frame every 2 seconds.
4. After closing every connection, check `idle`. Connection, reference, payload, and queue counts should be 0. The `bytes` and `stream` values should match `ready`. Process RSS may differ. If `log_drops` is nonzero, the log alone cannot account for all events.

## Limits and recovery tests

- Use trusted machines and synthetic video. Restrict the default listener to local use. For off-host experiments follow the [security policy](../SECURITY.md). Hakudo has no recording or stream handoff.
- The relay closes the affected connection for input outside the [size limits](relay.md#connection-lifetime-and-budgets) or [supported requests](relay.md#publishing-and-viewing). Invalid input from the publisher also affects that stream's viewers. The [TCP tests](../experiments/phase3/test_relay.py) show how this differs from a viewer error.
- The [recovery tests](../experiments/phase5/test_lifecycle.py) cover exceeding the connection limit, losing the publisher mid-frame, and restarting on the same port after forced termination. The [results](benchmarks/phase-5.md#failure-impact-and-recovery) also cover the effect on video relayed by a separate process. We cannot guarantee continuity during host-wide resource exhaustion or machine shutdown.
- In [log output](../server/events.blood), `token` is a connection number. Check that stdout and stderr omit the stream name, test Session value, SDP title, User-Agent, and markers in RTP payloads. Logs still contain client ports, timing statistics, byte counts, and close reasons. Share only the relevant records. Review client logs separately for URLs or stream content. See [OWASP's guidance on data to exclude from logs](https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html#data-to-exclude).

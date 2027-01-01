# Phase 2 benchmark method and reproduction steps

[Results and decisions](phase-2.md) · [CSV by trial](phase-2-runs.csv) · [CSV by viewer group](phase-2-viewers.csv) · [Environment and input](phase-2.json)

**Stream the same video and determine when each viewer receives each packet.** Every trial except the direct-send control starts a fresh MediaMTX instance and publisher. The publisher and all viewers run on the same Mac. We measure resource usage separately for the server and load generator.

## Reproduce the results

To check and recompute the saved results, run these commands from the repository root. They use only the Python standard library.

```sh
python3 experiments/phase2/report.py docs/benchmarks
python3 experiments/phase2/report.py docs/benchmarks/phase-2-scale
python3 experiments/phase2/report.py docs/benchmarks/phase-2-paired
```

### Rerun the tests on a Mac

Use a trusted, single-user Mac. Wait for other load tests and heavy builds to finish. The test server listens on a temporary port on `127.0.0.1` without authentication. Other processes on the same Mac can access it.

1. Review the [development environment and tests](../development.md). The full suite opens up to 2,000 TCP sockets in the load generator. Check that `ulimit -n` is at least 2,064. You can also run a subset of conditions.
2. Download [MediaMTX v1.23.0](https://github.com/bluenviron/mediamtx/releases/tag/v1.23.0) for darwin_arm64. Use the [digest verified in Phase 1](../research/relay-observation.md).
3. Start with 1 trial and 1 viewer to check streaming and reporting. The main suite takes about 1 hour. The 2 additional suites and the decoding tests bring the total to about 1 hour and 40 minutes. Each command writes to a new directory.

```sh
(
  set -eu
  work=$(mktemp -d)
  echo "$work"
  curl -fsSL https://github.com/bluenviron/mediamtx/releases/download/v1.23.0/mediamtx_v1.23.0_darwin_arm64.tar.gz -o "$work/mtx.tar.gz"
  echo "b1de2d7b13fa7c902c1bbd484f8ac90ff2b53cade58b1b893192aa734914b80a  $work/mtx.tar.gz" | shasum -a 256 -c -
  tar -xzf "$work/mtx.tar.gz" -C "$work" mediamtx
  python3 -B experiments/phase2/run.py "$work/mediamtx" "$work/smoke" --rounds 1 --cases 1
  python3 -B experiments/phase2/report.py "$work/one" --export "$work/smoke"
  caffeinate -i python3 -B experiments/phase2/run.py "$work/mediamtx" "$work/full"
  python3 -B experiments/phase2/report.py "$work/results" --export "$work/full"
  python3 -B experiments/phase2/interop.py "$work/mediamtx" "$work/live"
  caffeinate -i python3 -B experiments/phase2/scale.py "$work/mediamtx" "$work/scale"
  python3 -B experiments/phase2/report.py "$work/scale-results" --export "$work/scale"
  caffeinate -i python3 -B experiments/phase2/paired.py "$work/mediamtx" "$work/paired"
  python3 -B experiments/phase2/report.py "$work/paired-results" --export "$work/paired"
)
```

`run.py` builds the Go test program. The `full` directory retains the input, configuration, trial logs, resource samples, and raw JSON. `report.py` checks for missing or duplicate trials, verifies sent and received counts, and checks percentile ordering. With `--export`, it also verifies the hashes of the measurement code and of the input stripped of sequence numbers, timestamps, and SSRC. Each of `results`, `scale-results`, and `paired-results` contains 2 CSV files and environment details. The `live` directory holds results from real FFplay tests. If the report directory contains `phase-2-interop.csv`, `report.py` also checks the decoding results and run order. Keep each run in a separate directory. Omit input files and local logs when sharing results.

We used the historical revision `f307ae8` for the main and additional suites. Use the [main run record](phase-2.json) to verify files. The `source_sha256` field covers 11 files for configuration, load generation, input generation, and measurement. The `scale.py` and `paired.py` scripts change only the conditions. See the per-trial CSV for the settings. Separately from load test reporting, we changed how `rtsp-probe.py` reads FFplay logs after the decoding tests exposed split entries. [Phase 3](phase-3.md) added paced decoding, per-viewer summaries, and checks of the wait for an IDR. To run `--export` on a historical run directory, use the source from that run. We exported the Phase 2 main suite and 2 additional suites again at `f307ae8`. All 9 JSON and CSV files matched the saved files byte for byte.

## Input and measurement window

- **Host.** We ran the tests on 2026-12-30 JST on a Mac mini with an Apple M4 Pro (14 logical CPUs, including 10 performance cores), 64 GiB, and macOS 27.3.1 arm64. Load averages before each suite were 2.65 / 3.32 / 3.38 for the main suite, 1.34 / 2.67 / 3.42 for viewer counts, and 1.74 / 2.64 / 2.83 for parallelism. We left CPU affinity and frequency unconstrained.
- **Relay.** We used RTSP 1.0 with plaintext TCP interleaving, 1 publisher, the path `/live`, and 1 H.264 video track without re-encoding. Each trial uses a different port in the [MediaMTX test configuration](../../experiments/phase1/rtsp-only.yml) and explicitly sets the queue capacity and write timeout. The tests use no audio, UDP, TLS, or external network.
- **Video.** The [fixture generator](../../experiments/phase2/fixture.py) uses FFmpeg 9.0.2, `testsrc2`, 1280×720 at 30 fps for 24 seconds, libx264, a target and maximum of 2 Mbit/s, a GOP of 60, no B-frames, and `-pkt_size 1200`. Every trial uses the same SDP and RTP sequence captured once in advance. We do not replay captured RTCP. Viewers skip server RTCP and record its block count and maximum length. They send no receiver reports (RR).
- **Input checks.** The input contains 720 frames and 5,485 RTP packets. The largest frame spans 26 packets totaling 30,694 B of RTP. The SDP is 314 B, and the largest captured RTCP block is 28 B. We relay the first 60 frames in a separate stream, decode both input and output with FFplay, and compare the `showinfo` checksum sequences.
- **Timing.** After setup, we stream for 4 seconds, then evaluate the next 20 seconds of transmissions. This covers 600 frames, 4,528 RTP packets, and 5,091,333 B, or about 2.037 Mbit/s. Viewers keep receiving for up to 2 seconds afterward. We sample resources about every 100 ms only during the 20-second measurement window.
- **Repetitions.** We ran 5 rounds of each suite separately. The suites covered 27 main conditions, 7 additional viewer count conditions, and 8 paired parallelism conditions. Odd rounds follow the [specified order](phase-2.json). Even rounds reverse it. For each trial, we compute p99, amount received, CPU usage, and peak RSS, then report the median and range across 5 trials. Missing packets and disconnects are totals over 5 trials. The CSV files contain per-trial percentiles. We do not retain individual packet timestamps. We draw no conclusions about which setting is better when the gap is comparable to the variation.

## How to read the 27 main conditions

The baseline in the [condition list and launch code](../../experiments/phase2/run.py) sets `writeQueueSize` to 512 entries, `writeTimeout` to 10 seconds, and [`GOMAXPROCS`](https://pkg.go.dev/runtime#GOMAXPROCS) to 14 for both the server and the load generator. `GOMAXPROCS` limits the number of threads that can execute Go code concurrently. It leaves the total number of OS threads and the choice of CPU cores unconstrained.

| CSV case | Total viewers | Change from baseline |
| --- | ---: | --- |
| `1`, `10`, `100`, `250`, `500`, `1000` | As named | All viewers keep reading |
| `100-slow`, `100-stop` | 100 | 5 viewers read slowly or stop reading |
| `100-late`, `100-reconnect` | 100 | 1 viewer joins midstream or reconnects |
| `q64-*`, `t2-*` | 100 | Change only the queue to 64 entries or only the write timeout to 2 seconds. Test normal, slow, and stopped reads for each |
| `direct` | 1,000 | Send directly over TCP to the same receive code, bypassing MediaMTX |
| `load4` | 1,000 | Change only load generator parallelism to 4 |
| `mtx1`, `mtx2`, `mtx4` | 1,000 | Change only server parallelism to 1, 2, or 4 |
| `mtx2-load4` | 1,000 | Set server parallelism to 2 and load generator parallelism to 4 |
| `mtx2-slow`, `mtx2-stop` | 1,000 | Set server parallelism to 2. Have 50 viewers read slowly or stop reading |
| `mtx2-q64-*` | 1,000 | Set server parallelism to 2 and the queue to 64 entries. Test normal, slow, and stopped reads |

### Additional trials with different connection counts

In round 1 of the main suite, lowering server parallelism reduced latency at 1,000 viewers. We prepared a [separate list of conditions](../../experiments/phase2/scale.py) to measure the increase in memory under that setting. Use the `mtx2-q64-normal` settings for normal streams with 1, 10, 100, 250, 500, and 1,000 viewers. Parallelism 1 also used less CPU, so test it with 1,000 viewers and a queue of 64. Keep the selection fixed until all 7 conditions are complete.

Generate a fresh input and check that the [load generator code, input hash, and decoding results](phase-2-scale/phase-2.json) match the main suite. The repeated condition with 1,000 viewers tests whether the result holds at another time. Keep the [additional trials](phase-2-scale/phase-2-runs.csv) and [viewer results](phase-2-scale/phase-2-viewers.csv) separate from the main suite.

### Paired trials with parallelism 1 and 2

In the additional trials with 1,000 viewers and a queue of 64, server parallelism 1 used less CPU than 2, and the p99 ranges overlapped. Comparing against parallelism 2 alone could hide the CPU difference. For the [last 8 conditions](../../experiments/phase2/paired.py), we tested parallelism 1 and 2 back to back with the same viewer count and behavior, reversing the order in even rounds. We tested normal streams with 1 and 1,000 viewers, then slow or stopped reads for 50 out of 1,000 viewers. We kept the queue at 64, the timeout at 10 seconds, and load generator parallelism at 14.

We also saved the [input and environment](phase-2-paired/phase-2.json), [trials](phase-2-paired/phase-2-runs.csv), and [viewer results](phase-2-paired/phase-2-viewers.csv) for this suite separately. Compare values within the same round. Do not combine trials from different times into 1 pair.

### Changes after preliminary tests

Preliminary tests with 1,000 connections showed missing packets. We added intermediate counts of 250 and 500, a direct-send control, and changes in parallelism. Server parallelism 2 looked likely to reduce missing packets, so we also tested slow and stopped reads and queue capacity with that setting. We did not search for an optimum.

In the first trial, we set the receive buffer for slow viewers to 8,192 B. Reporting stopped because it assumed all connections with that setting would have the same value. We recorded the range and retried. On 1 of the 5 slow connections, we observed 269,504 B. A separate small test also showed that the value changed between configuration, completion of `PLAY`, and receipt of video. We excluded the partial results from these 2 sets and reran every condition with the same OS defaults.

### Viewer behavior

The [receive code](../../experiments/phase2/reader.go) assigns viewers to the normal group (`Regular`) or the group subject to the test action (`Affected`) before each trial. We never remove viewers from the normal group afterward because of high latency.

- **Slow and stopped reads.** All viewers keep the OS default TCP receive buffer. The restriction starts when a viewer finishes receiving the last warm-up frame and lasts until 20 seconds into the stream, about 16 seconds in total. Slow viewers wait in proportion to the block length. They spend time processing each block in addition to the delay calculated for 32 KiB/s. Stopped viewers make no reads. Both groups resume normal reads for the final 4 seconds and the drain period. OS and client read-ahead can delay the point at which the server stops writing after a viewer stops reading.
- **Joining midstream and reconnecting.** A reconnecting viewer reads from the start and closes the connection once about 6 seconds into the stream. Both joining and reconnecting viewers start connecting at 7.25 seconds. Count packets sent after the new `PLAY` response. Record scheduled packets during the absence in `Excluded`. Both `FirstUs` and `IDRUs` start when the `PLAY` exchange completes. The former ends on receipt of the first eligible RTP packet sent afterward. The latter ends on receipt of the last packet of the first complete IDR frame that matches the input.
- **Direct send.** The [control](../../experiments/phase2/direct.go) writes the same frame once to each connection in connection order. It skips the RTSP exchange and uses the input SSRC. This tests whether the receive code can handle the same data volume. Delivery order, write size, and CPU contention also change. Subtracting direct-send latency from relayed latency therefore cannot isolate time inside the server.

## Metric definitions

### Latency and amount received

The [publisher](../../experiments/phase2/main.go) schedules each frame relative to the stream start and sends all its packets in 1 write. Sender and receivers use the [monotonic clock](https://pkg.go.dev/time#hdr-Monotonic_Clocks) of the same Go process. Relay latency starts just before the publisher writes a frame and ends just after a viewer finishes reading an interleaved TCP block. It includes scheduling delays at both ends, the OS, read-ahead, and the server. It excludes frame encoding, decoding, and display.

No clock synchronization between machines is necessary, but delays before code runs still count. All packets in a frame share a send timestamp. `SendLag` measures the delay from the scheduled time to the start of the write. `Write` measures the duration of the write. The suffix for both denotes µs. In `direct`, `Write` covers writes to all connections.

The [input and output comparison](../../experiments/phase2/stream.go) treats 1 trial as 1 stream generation. It starts the sequence number at 64,000 and the timestamp at `0xfff00000`. Both the sequence number and the 90 kHz timestamp wrap once during measurement. The check maps sequence numbers back to send order and verifies the SSRC against the [SETUP response for each connection](../../experiments/phase2/rtsp.go). It compares all other bytes, including the marker, timestamp, and payload. Content differences, packets outside the input range, and repacketization fail the check.

The [viewer CSV](phase-2-viewers.csv) has 1 row per combination of `case`, `rep`, and `group`.

| Columns | Meaning |
| --- | --- |
| `Expected`, `Received`, `Missing` | Expected packets equal packets sent × viewers in the group, less packets sent during planned absences. Received packets count unique arrivals by the drain deadline. The difference includes missing packets at the start, at the end, and after a disconnect |
| `WarmMissing`, `AfterEnd` | Missing packets during warm-up and packets that arrived during the drain period after measurement. The latter count toward `Received` |
| `Bytes`, `BeforeResumeBytes`, `LastFourBytes` | RTP bytes including drain, bytes before reads resume, and bytes from resumption to the end of measurement. Counts exclude `$` headers, RTCP, and TCP/IP headers |
| `P50us`, `P95us`, `P99us`, `MaxUs` | Sort latencies of unique eligible packets received by the group in ascending order. Record the value at rank ⌈count × quantile⌉ and the maximum in µs. Missing packets contribute no latency |
| `OverFrame` | Number of packets that took more than 1/30 second to arrive. This does not measure dropped frames during playback |
| `ReadersMissing`, `MaxMissing` | Viewers missing at least 1 packet and the maximum number of packets missed by any 1 viewer |
| `Cuts`, `Duplicate`, `Reordered` | Viewer counts of unexpected EOFs, resets, and similar disconnects, duplicate packets, and out-of-order packets up to the deadline. Planned disconnects are excluded |
| `RcvbufMin`, `RcvbufMax`, `PauseMin`, `PauseMax` | Minimum and maximum `SO_RCVBUF` in bytes within the group after the `PLAY` response and just before reads slow or stop. Reconnecting viewers use the new connection's value. Groups without a read restriction have `Pause` values of 0 |
| `RTCP`, `MaxRTCP` | Count and maximum size in bytes of received RTCP blocks, including warm-up and drain |

Bytes received after reads resume include data that had accumulated earlier. `LastFourBytes` alone cannot establish whether live video resumed. Received Mbit/s is `(BeforeResumeBytes + LastFourBytes) × 8 / ElapsedMs / 1000`. The initial SEI that MediaMTX omitted at stream start counts as missing during warm-up. `reported_drops` counts drops reported in [server warnings](../research/mediamtx.md). It includes warm-up and drain and depends on when the server aggregates warnings. It cannot replace `Missing` for the measurement window.

### Resource usage and trial validity

The [per-trial CSV](phase-2-runs.csv) summarizes [macOS counters](../../experiments/phase2/macos.py) for each `case` and `rep`. The counters correspond to the SDK headers `sys/proc_info.h` and `mach/host_info.h`. Check the format and units again if you change the OS or CPU.

- `cpu` and `load_cpu` are the increases in user and system CPU time combined for the server and load generator, respectively, divided by elapsed time and expressed as percentages. Usage of 100% represents 1 core. On this Mac, 1 tick in `proc_pidinfo` is 125/3 ns. Check the conversion against the measuring process's own `process_time_ns` first. In `host_pct`, 100% represents all 14 cores combined.
- `timeouts` counts occurrences of `i/o timeout` in server logs. In these logs they corresponded to write failures in viewer sessions. Even when the server logs the end of a session, the viewer may not read EOF before the deadline. Check `Cuts` as well. Keep the counts separate to avoid double counting. In mixed trials, the [sequential connection setup](../../experiments/phase2/main.go) puts restricted viewers in the first 5%. We ordered session IDs by playback start in the logs and matched them against the IDs that timed out.
- `idle` is RSS before streaming. `rss` is the median RSS sample during measurement. `peak` and `load_peak` are the largest samples for the server and load generator. All values are in B. Samples cannot show transient peaks between readings or total usage including OS socket memory. The `direct` control has no server, so the corresponding columns are 0.
- `fds` and `load_fds` are the highest sampled file descriptor counts. During measurement, the process limit was 1,048,575 and the OS per-process limit was 245,760. Loopback does not use a physical NIC. We did not evaluate real network bandwidth, packet loss, or maximum connection counts on other machines.
- Stop if the resource measurement window differs from 20 seconds by more than 100 ms, differs from the send window in duration by more than 50 ms, or contains fewer than 150 samples. Start and end notifications over pipes synchronize the two ends. We did not measure the offset between start times directly. Investigate each trial if the send delay exceeds 1 frame interval, mean host CPU usage reaches 80%, a sampling interval exceeds 250 ms, or the load generator saturates. If normal viewers miss packets or disconnect unexpectedly, do not judge performance by p99 for received packets alone.

### Time from joining midstream to the first decoded frame

In the [real-client trials](../../experiments/phase2/interop.py), FFmpeg streams for 8 seconds in real time. FFplay starts after FFmpeg reports at least 20 frames of progress. `first_ms` measures the time from requesting startup to detecting the first `showinfo` checksum in the log. We check the log every 5 ms. The measurement includes process startup, connection setup, the wait for an IDR, decoding, and log detection. We used dummy output, so we did not measure time to display.

Reverse the order of the cases with and without `-pkt_size 1200` each round. Save 5 results per case in a [separate CSV](phase-2-interop.csv). Separately, capture RTSP input with the same FFmpeg and `-pkt_size 1200`. Bypass MediaMTX and decode 180 frames with FFplay starting at IDR number 2. Each trial must have consecutive frame numbers from 0 to 179 and checksums matching the reference sequence. Without the option, repacketization changes RTP packet boundaries, so we do not calculate per-packet p99.

In the final trial of the initial 10, a single log entry split frame number 174 from its checksum. The line-based reader counted only 179 frames. When we rechecked the saved logs with [a parser that uses frame numbers as delimiters](../../experiments/phase1/rtsp-probe.py), all 10 original trials matched the 180 directly decoded frames. We added [regression tests for split, duplicate, and missing entries](../../experiments/phase2/test_interop.py). The CSV contains the 10 trials we reran after the fix.

## Profile CPU usage in separate trials

We ran `1000` and `mtx2-q64-normal` once each outside the main suite and saved the [top CPU call paths](phase-2-profile.txt). To avoid profiler overhead in the results, we excluded latency and resource usage from these 2 trials.

1. Copy `full/01-1000/server.yml` or `full/01-mtx2-q64-normal/server.yml` to another location. Set `rtspAddress` to an unused loopback port. Set `pprof: true` and `pprofAddress: 127.0.0.1:PROFILE_PORT`, replacing PROFILE_PORT with a different unused port.
2. Set the `GOMAXPROCS` environment variable to 14 or 2 for the respective configuration. Start MediaMTX with the copied configuration. In another terminal, change to `full` and run `GOMAXPROCS=14 ./load -addr 127.0.0.1:RTSP_PORT -n 1000` with your RTSP port.
3. When `BEGIN` appears, capture the profile with `curl --noproxy '*' -fsS 'http://127.0.0.1:PROFILE_PORT/debug/pprof/profile?seconds=10' -o cpu.pprof` using the profiling port. After the load test, stop the server and view the profile with `go tool pprof -top -cum -nodecount=20 /path/to/mediamtx cpu.pprof`.

`cum` is sampled CPU time including callees. The same sample appears in multiple rows, so do not add them. This test cannot isolate time waiting in system calls or the cost of buffer copies alone.

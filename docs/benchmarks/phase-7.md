# Phase 7. One stream or 100 streams for 1,000 viewers

[Phase plan](../phases/07-multiple-streams.md) · [Path and memory policy](../decisions/0016-multiple-streams.md) · [Run records](phase-7/runs.csv) · [Environment and hashes](phase-7/metadata.json)

**All 1,000 viewers received the expected stream in every trial.** With 100 publishers the relay used about twice the resident memory of the single-publisher case. The pooled p99 changed less than the slowest path's p99. These short loopback tests compare two fixed workloads. They leave sustained capacity and behavior across a network open.

## What changed with the number of paths

On 2027-01-02 JST, we ran five pairs on a Mac mini with an Apple M4 Pro, 14 CPU cores, 64 GiB of memory and macOS 27.3.1. Each cell shows the median and the range of the five trials. CPU uses 100% for one core. Peak RSS is the largest sample of the relay's resident memory during each measurement window.

| Workload | Relay CPU | Peak RSS | Pooled RTP p99 | Worst path RTP p99 |
| --- | ---: | ---: | ---: | ---: |
| 1 × 1,000 viewers | 17.74% (16.55–18.13) | 12.38 MiB (12.36–12.39) | 12.81 ms (12.27–12.99) | 12.81 ms (12.27–12.99) |
| 100 × 10 viewers | 20.11% (19.84–20.48) | 24.61 MiB (23.70–24.78) | 13.01 ms (12.54–13.10) | 14.11 ms (13.53–14.31) |

- Each 20-second window covered 4,528,000 received RTP packets and 5,091,333,000 bytes in total. All arrived before the drain period. The longest measured packet delay was 16.34 ms. Every viewer also received all warmup packets in order. The server returned to 6 open file descriptors after each run.
- The outgoing workload stayed constant. The 100-path case also required 99 more sockets, 100 times as much inbound media and separate frame assembly and send buffers. These changes make it impossible to attribute the whole difference to path lookup.
- Across pairs, CPU rose by 1.71 to 3.93 percentage points and peak RSS rose by 11.34 to 12.39 MiB. The pooled p99 difference ranged from −0.07 to +0.77 ms. Worst path p99 rose by 1.01 to 1.71 ms. Taking the maximum of 100 distributions also gives more chances for a high value than observing a single path.
- [Application reservations](../relay.md#how-the-reservations-work) peaked at 12.25 MiB for one stream and 107.97 MiB for 100. The largest charge to a single path fell from 6.46 to 0.66 MiB. The process reserves room for a frame on each path even when the actual frames are smaller. RSS measures resident pages separately. Neither figure includes the full cost of kernel socket buffers.

An [earlier series](phase-7/initial/runs.csv) on the [development build](phase-7/initial/metadata.json) also passed all ten trials. Its medians for 1 and 100 streams were 17.25% and 20.43% CPU, 12.39 and 24.75 MiB peak RSS, and 12.57 and 12.86 ms pooled p99. We named the packet deferral threshold, clarified the slot calculation and renamed the generator's timestamp helper during review. We then rebuilt both programs and repeated the full series for the table above. Each series retains its own binary and source hashes.

## Method

We used a Blood 0.0.26 release build and the Nix tools in the [metadata](phase-7/metadata.json). The soft file descriptor limit was 2,048. Both conditions used `--max-connections 1100 --stream-bytes 33554432 --process-bytes 134217728` with all other settings at their defaults except the ephemeral listener port. The 100-stream workload exceeds the default 1,024 connections and 64 MiB process budget.

The [driver](../../experiments/phase7/measure.py) verifies the normalized checksum of the [Phase 2 capture](phase-2-method.md). It contains 720 H.264 frames at 720p30 with a 2 Mbit/s target, one IDR every 60 frames, no B-frames and RTP packets up to 1,200 B. The [Go generator](../../experiments/phase7/main.go) adds a distinct RTP timestamp offset to each path and checks the exact packet order and bytes after allowing for that offset and the negotiated SSRC. A packet from a different path fails the check even when the video payloads match.

Each trial uses a fresh server on `127.0.0.1`. The generator connects all viewers before sending. It replays each picture as a burst on every path, rotating the first sender and keeping a common 30 fps schedule. The first 4 seconds warm up the relay. We measure the next 20 seconds and allow 2 seconds for remaining packets. We alternate the order of the two workloads between pairs and run only one trial at a time.

Delay starts just before the write of a picture to its publisher socket. It ends after the receiving client reads an entire RTP block. It includes loopback and client scheduling. The wait for the sender's turn, decoding and display lie outside it. Pooled p99 uses all measured packet delays in a trial. Worst path p99 is the largest of the individual path p99 values in that trial.

### Measurement checks

The [validator](../../experiments/phase7/results.py) checks delivery and accounting before accepting a timing result. It requires all expected packets and bytes, at least 99.9% of the bytes before drain, the expected connection counts, and reservations within both limits. The generator fails on mismatched data. The driver also checks each publisher's log and the number of viewers in each generation.

All ten trials passed. We took 193 to 195 samples per trial. The longest sampling gap was 110.35 ms against a 250 ms limit. Sender lag against the shared schedule peaked at 3.54 ms against a one-frame limit of 33.33 ms. The largest average CPU readings were 15.28% across the host and 88.94% for the generator with `GOMAXPROCS=14`. We would reject trials at 80% host or 1,400% generator CPU. The sampling window had to stay within 100 ms of 20 seconds and within 50 ms of the generator's window.

### Where the relay spent time

In [separate diagnostic runs](phase-7/profile.json), each with 4,528,000 delivered packets, the 20-second window used 465 ms of user CPU and 2,851 ms of kernel CPU for one stream. With 100 streams those totals were 812 ms and 3,095 ms. Unix system calls rose from 615,983 to 1,028,213. Both runs spent most CPU time in the kernel.

We used the [Phase 4 counter method](../../experiments/phase4/diagnose.py) at the generator's `BEGIN` and `END` markers. Within each window, `sample` collected six seconds of stacks at a 1 ms interval. For 1 and 100 streams, respectively, 699 and 689 samples ended in `writev` on the [send path](../../server/queue.blood). The 100-stream run also recorded 106 samples in `__recvfrom`. The largest counts were in `kevent64`, which includes the [event loop](../../server/relay.blood) waiting. These are stack samples. They cannot assign all kernel time to TCP sends or identify the maximum sustainable load. We excluded profiled runs from the comparison.

## Single-stream cost compared with Phase 6

We compared [the Phase 6 build](https://github.com/tatsuya0619/hakudo/commit/6e75b23784ba952388e9c9360c39465807423efe) and Phase 7 with one publisher and 1,000 regular viewers. These trials use the [Phase 4 generator](../../experiments/phase4/measure.py), the same Phase 2 input, default server limits and five alternating pairs per series. The previous build appears as `original` and the new build as `cut` in the data. Keep this comparison separate from the 1,100-connection setup above.

| Series and build | CPU (%) | Peak RSS (MiB) | RTP p99 (ms) |
| --- | ---: | ---: | ---: |
| Initial, Phase 6 | 17.08 (16.87–17.63) | 12.33 (12.33–12.34) | 12.46 (12.05–13.01) |
| Initial, development build | 17.39 (16.94–17.85) | 12.38 (12.38–12.39) | 12.92 (12.41–13.03) |
| Repeat, Phase 6 | 17.68 (17.16–17.83) | 12.34 (12.31–12.34) | 12.49 (12.28–13.33) |
| Repeat, Phase 7 | 17.42 (16.55–17.47) | 12.39 (12.38–12.39) | 12.48 (12.14–12.79) |

All 20 trials passed delivery and timing checks. Each delivered all 4,528,000 packets before drain. The peak RSS median rose by 48 KiB in both series. Both median CPU and median p99 rose in the initial comparison and fell in the repeat. The ranges for the two builds overlapped in each series. These checks leave small changes in speed unresolved. They do not update the [comparison with MediaMTX](phase-4.md).

Compare the [initial runs](phase-7/initial/tuning/runs.csv), [viewer results](phase-7/initial/tuning/viewers.csv) and [metadata](phase-7/initial/tuning/metadata.json) with the [repeat runs](phase-7/tuning/runs.csv), [viewer results](phase-7/tuning/viewers.csv) and [metadata](phase-7/tuning/metadata.json).

## Playback and failure isolation

[Two simultaneous publishers](../../experiments/phase3/multistream.py) used the original FFmpeg profile on `/live` and the defaults for B-frames and packet size on `/floor/camera-2`. One headless FFplay viewer per path decoded 180 frames. Both ordered sets of frame checksums matched their respective direct decodes. The two reference digests differed. Reversing the reference files caused the check to fail even though FFplay decoded 180 frames.

The [live checksum viewers](../../experiments/phase2/interop.py) use `-noframedrop`. To check this setting, we paused two FFplay 9.0.2 processes after 34 decoded frames while the publisher and relay kept running. A 520 ms pause on the original profile gave 167 frames with default playback and 180 with `-noframedrop`. The relay sent 1,361 RTP packets to each viewer with none pending or skipped. With FFmpeg defaults and a 380 ms pause the counts were 171 and 180. When we repeated both pauses with `-noframedrop` on both viewers, every sequence matched the direct decode. This check measures frame completeness.

We also ran the [two README publishers](../../README.md#add-a-second-stream) on a single ephemeral port, starting the second about six seconds later. FFprobe identified H.264 at 1280 × 720 and 640 × 360 on their respective paths. Each publisher sent 2,250 frames with no reported missing, duplicate, late, damaged or incomplete input. Each headless FFplay viewer joined after startup and decoded 2,190 frames. The second stream continued after the first ended. These counts do not assess display smoothness.

The [TCP tests](../../experiments/phase3/test_relay.py) exercise independent partial frames and reports, duplicate names, new generations, stopping a publisher, stalled reads and tight limits. One case starts a replacement while an old viewer still has packets queued. Another forces one path to exceed its budget and checks that the second path keeps sending video. These are functional checks. The load trials above use regular readers throughout.

In an additional local turnover check, we set the RTCP interval to 60 seconds and kept the default budgets and 1,024 connection slots. We opened 63 paths with one viewer each using the [TCP client](../../experiments/phase3/wire.py) and small synthetic RTP packets. A 64th `ANNOUNCE` returned `503` with `process_limit`. The 63 existing viewers kept receiving their own data.

We then replaced 17 publishers and their viewers on the same names in each of 20 rounds, sending to the remaining paths between removal and replacement. The clients checked the negotiated SSRC, path and generation markers, sequence and payload type. All 403 generations completed without missing, duplicate, late, damaged or incomplete input. After all 807 connections closed, reserved bytes returned from a peak of 67,011,064 B to the initial 3,149,776 B. This checks admission and cleanup with small packets. A different connection count, queue size or buffered workload changes how many publishers fit.

### Earlier client scenarios

We repeated the [Phase 3 procedure](phase-3.md) on the same Mac. The [delivery checks](phase-7/clients.csv) ran once per condition. Both Hakudo and the reference MediaMTX build produced the same 60 decoded frames in the initial playback check.

- With 1, 10 or 100 regular viewers, all packets arrived. With one late join or reconnect, the other 99 viewers received all 448,272 expected packets. Hakudo withheld 166 packets while waiting for a complete IDR. The joining viewer received all 3,625 packets from that IDR onward.
- With 5 slow or stalled clients among 100, each group of 95 regular viewers received all 430,160 expected packets. Hakudo disconnected all 5 affected viewers in each trial after a queue timeout. Those viewers received only 3,490 of 22,640 expected packets per group.
- In [separate recovery checks](phase-7/recovery.json), we relaunched FFplay 100 ms after observing a planned disconnect, slow reads or a stall. All 9 attempts across 3 rounds decoded the expected remaining frames. The first decoded frame arrived 1.89 to 2.94 seconds after observing disconnection with the default FFplay settings. [Repeating with `-noframedrop`](phase-7/recovery-noframedrop.json) gave 9 successful attempts and a range of 1.88 to 2.94 seconds. The test client initiated each retry.

## Reproduce the comparison

At the repository root, recompute the results from the saved CSV and metadata.

```sh
python3 -B experiments/phase7/results.py docs/benchmarks/phase-7
python3 -B experiments/phase7/results.py docs/benchmarks/phase-7/initial
python3 -B experiments/phase4/results.py docs/benchmarks/phase-7/tuning
python3 -B experiments/phase4/results.py docs/benchmarks/phase-7/initial/tuning
```

To collect a new series, build a release executable and [check playback](../development.md#verify-playback-without-a-display) in the Nix development shell on a Mac. The [client regression procedure](../development.md#check-real-clients-and-the-load-generator-on-a-mac-mini) runs separately. Keep other load tests and builds off the machine. Use a fresh directory for each attempt.

```sh
work=$(mktemp -d)
(ulimit -Sn 2048 && python3 -B experiments/phase7/measure.py "$work/paired" --rounds 5)
python3 -B experiments/phase7/results.py "$work/paired"
```

For the single-stream control, build [Phase 6](https://github.com/tatsuya0619/hakudo/commit/6e75b23784ba952388e9c9360c39465807423efe) with the same toolchain. Follow the [Phase 4 procedure](phase-4-method.md#reproduce-the-optimization-tests-and-profiles) using `--suite tuning`, that binary as `--original` and the current build as `--hakudo`.

Use `--rounds 1` in the Phase 7 driver for rehearsal only. Inspect each trial's `result.json` and server log if delivery or timing fails. Keep failed trials with their series. Repeat a complete comparison after fixing a problem.

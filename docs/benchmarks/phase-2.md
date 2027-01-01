# Phase 2 study of how MediaMTX settings affect latency, memory, and CPU with 1,000 viewers

[Method and reproduction steps](phase-2-method.md) · [CSV by trial](phase-2-runs.csv) · [CSV by viewer group](phase-2-viewers.csv) · [Environment and input](phase-2.json)

**Across 5 trials with 1,000 viewers, 61,364 RTP packets went missing with parallelism 14 and a queue of 512 entries. With parallelism 2 and a queue of 64, all 22,640,000 packets arrived.** On this Mac, parallelism 1 used less CPU when everyone kept reading. When 50 viewers stopped reading, parallelism 2 delivered packets sooner to the remaining viewers. We propose keeping both settings for future comparisons, with a queue of 64 and a 10-second timeout.

These measurements predate the [Hakudo implementation](phase-3.md). The [MVP proposal](../decisions/0006-mvp-scope.md) focused on relaying the same video. The [proposed performance targets](../decisions/0007-performance-targets.md) called for a 20% reduction in both peak RSS and the increase per connection while maintaining correct delivery.

## How to read the results

- We tested MediaMTX v1.23.0 on 2026-12-30 JST on a Mac mini with an M4 Pro, 64 GiB of memory, and macOS 27.3.1. We used RTSP 1.0 with TCP interleaving, 1 publisher, 1 path, and 1 H.264 video track at 720p and 30 fps. The stream had an IDR every 2 seconds. FFmpeg used `-pkt_size 1200`.
- After a 4-second warm-up, the publisher sent 4,528 packets over 20 seconds, a total of 5,091,333 B per viewer (2.037 Mbit/s). **Relay latency** starts just before the publisher writes and ends when a viewer finishes reading each RTP packet. It includes time in the server, OS, and load generator. It excludes playback and display latency.
- We ran 135 main trials, including 5 direct-send controls, plus 35 trials at different viewer counts and 40 trials alternating parallelism settings. Each condition shows the median of 5 trials, with the minimum and maximum in parentheses. Missing packets, disconnects, and timeouts are totals over 5 trials. **Missing packets** are those that had not arrived by the end of the 2-second drain period after measurement. They include packets missed because of disconnects, server drops, or late arrival. This count does not measure TCP loss.
- The p50, p95, and p99 values cover only received packets. **Within 1/30 s** is the fraction of all expected packets, including missing ones, that arrived within 1 frame interval at 30 fps (1/30 second). Received Mbit/s covers all viewers through the end of measurement and excludes arrivals during the drain period.

## Scaling from 1 to 1,000 viewers

We set Go parallelism to 14 on both the server and the load generator, with a write queue of 512 entries and a 10-second write timeout. Up to 500 viewers, every trial had 0 missing packets and disconnects. With 1,000 viewers, all 5 trials had missing packets. Each trial affected 31 to 109 viewers. The worst affected viewer missed 1,029 of 4,528 packets.

| Viewers | p50 ms | p95 ms | p99 ms | Missing | Within 1/30 s | Received Mbit/s |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 0.49 | 0.83 | 1.19 (1.03–1.51) | 0 | 100.000% | 2.04 |
| 10 | 0.93 | 1.67 | 2.56 (2.20–3.25) | 0 | 100.000% | 20.37 |
| 100 | 3.69 | 6.55 | 9.86 (9.46–10.62) | 0 | 100.000% | 203.65 |
| 250 | 6.66 | 10.65 | 15.80 (15.58–17.63) | 0 | 100.000% | 509.13 |
| 500 | 8.75 | 12.36 | 24.82 (24.39–24.86) | 0 | 99.935% | 1,018.27 |
| 1,000 | 41.20 | 1,225.15 | 2,460.41 (1,914.03–2,947.43) | 61,364 | 34.433% | 2,014.47 |

With 1,000 viewers, 0.271% of the 22,640,000 packets expected over 5 trials went missing. Of the packets received, 189,910 arrived after measurement ended. Server warnings reported 66,162 drops, including warm-up and drain. The counts differ because they cover different time intervals.

CPU usage of 100% represents 1 core. Steady-state RSS is the median resident set size sampled about every 100 ms. Peak RSS is the largest sample. We divided the change in steady-state RSS relative to 1 viewer by the number of additional viewers. This increase per viewer tells us neither the actual allocation for 1 connection nor the total including OS send and receive buffers.

| Viewers | Server CPU % | Steady-state RSS MiB | Peak RSS MiB | Increase KiB/viewer | Load generator CPU % |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 2.3 (2.2–2.3) | 41.6 (41.1–42.0) | 41.8 (41.5–42.4) | — | 1.7 |
| 10 | 6.2 (5.8–6.3) | 42.8 (42.3–42.9) | 43.5 (43.1–43.9) | 135.1 | 3.0 |
| 100 | 65.3 (55.9–66.0) | 54.9 (54.7–55.0) | 55.9 (55.5–56.3) | 137.2 | 61.8 |
| 250 | 130.1 (128.4–132.0) | 69.0 (68.6–70.1) | 70.5 (70.1–71.4) | 112.4 | 138.9 |
| 500 | 238.8 (233.4–240.6) | 92.8 (91.7–94.7) | 95.8 (95.6–95.9) | 105.1 | 140.3 |
| 1,000 | 403.4 (347.8–410.6) | 145.1 (144.1–146.8) | 148.5 (147.8–151.9) | 106.1 | 269.1 |

## Which settings made a difference at 1,000 viewers?

The first column lists server parallelism, load generator parallelism, and write queue capacity, in that order. Viewers detect disconnects, and the server records write timeouts. The counts overlap, so we keep them separate.

| Settings | p99 ms | Missing | Disconnects / timeouts | Within 1/30 s | Server CPU % | Peak RSS MiB | Load generator CPU % |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 14 / 14 / 512 | 2,460.41 (1,914.03–2,947.43) | 61,364 | 0 / 0 | 34.43% | 403.4 | 148.5 (147.8–151.9) | 269.1 |
| 14 / 4 / 512 | 630.86 (456.75–1,965.84) | 3,507 | 0 / 0 | 59.71% | 446.6 | 146.4 (144.7–148.5) | 114.7 |
| 4 / 14 / 512 | 86.62 (73.69–142.62) | 86,032 | 0 / 19 | 91.79% | 177.9 | 141.1 (140.7–141.7) | 223.3 |
| 1 / 14 / 512 | 39.18 (38.14–41.28) | 0 | 0 / 0 | 98.07% | 63.8 | 140.5 (139.9–140.6) | 53.2 |
| 2 / 14 / 512 | 35.36 (33.83–37.39) | 0 | 0 / 0 | 98.72% | 113.3 | 139.8 (139.6–140.5) | 131.4 |
| 2 / 4 / 512 | 34.26 (32.73–34.53) | 0 | 0 / 0 | 98.93% | 110.8 | 140.1 (139.9–140.4) | 117.6 |
| 2 / 14 / 64 | 35.60 (34.00–38.88) | 0 | 0 / 0 | 98.62% | 113.0 | 125.8 (125.0–126.4) | 131.6 |
| Direct send | 12.28 (11.92–12.46) | 0 | — | 100.00% | — | — | 93.8 |

With a queue of 512, changing only server parallelism from 14 to 2 brought missing packets down to 0. Median p99 fell from 2,460.41 ms to 35.36 ms. Reducing the queue to 64 then lowered median peak RSS from 139.8 MiB to 125.8 MiB. With a queue of 64, latency was 12.22 ms at p50, 22.18 ms at p95, and 35.60 ms at p99. The p99 ranges for queues of 512 and 64 overlapped, so the results do not establish that a smaller queue alone reduces latency.

At parallelism 4, 2 viewers in round 2 and 17 viewers in round 4 missed all 4,528 packets in the measurement window. The server logged 2 and 17 write timeouts, but the viewers detected no disconnects before the deadline. The p99 values for these 2 rounds were 84.18 ms and 73.69 ms. Viewers who did not receive even 1 packet contributed no latency data to p99. Both rounds ran in reverse order. We have not identified the cause.

Direct sending tested whether the same receive code could handle 1,000 viewers. It writes 1 frame at a time without competing with a server. Full delivery requires the viewers to receive 226,400 RTP packets per second, about 2,037 Mbit/s in total. All 5 direct-send trials delivered every packet. With server parallelism 14, changing only load generator parallelism from 14 to 4 also affected the results. Contention on the same Mac prevents us from isolating the capacity of MediaMTX alone.

### Repeating the viewer count tests with tuned settings

After the main trials, we varied the viewer count again with parallelism 2 and a queue of 64. We saved separate [trial records](phase-2-scale/phase-2-runs.csv) and [viewer results](phase-2-scale/phase-2-viewers.csv). Dividing the difference in steady-state RSS between 1 and 1,000 viewers by 999 gave an increase of 84.4 KiB per viewer. At 1,000 viewers, p99 was 35.55 ms, close to the main result of 35.60 ms.

| Viewers | p99 ms | Missing | Server CPU % | Steady-state RSS MiB | Peak RSS MiB | Increase KiB/viewer |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 1.12 (1.05–1.29) | 0 | 2.3 (2.0–2.3) | 40.0 | 40.1 (39.9–40.5) | — |
| 10 | 2.17 (2.04–2.26) | 0 | 5.8 (5.4–6.3) | 41.1 | 41.2 (40.8–41.5) | 126.2 |
| 100 | 11.18 (10.79–11.86) | 0 | 22.1 (21.4–22.8) | 48.8 | 48.9 (48.7–49.2) | 91.5 |
| 250 | 17.43 (16.48–17.80) | 0 | 32.7 (32.4–33.5) | 61.6 | 62.3 (62.2–62.7) | 89.1 |
| 500 | 19.61 (18.94–20.12) | 0 | 60.9 (60.0–62.1) | 81.9 | 83.9 (83.4–84.0) | 86.0 |
| 1,000 | 35.55 (34.53–37.47) | 0 | 109.5 (105.8–112.1) | 122.4 | 125.8 (124.8–128.8) | 84.4 |

In these additional trials with 1,000 viewers, changing only parallelism to 1 gave CPU usage of 54.9% (54.0% to 64.0%), peak RSS of 125.2 MiB (125.0 to 126.3 MiB), and p99 of 33.77 ms (32.61 to 39.40 ms). We recorded 0 missing packets and disconnects. The memory and latency ranges overlapped those for parallelism 2. CPU usage differed substantially.

### Paired trials with parallelism 1 and 2 under the same load

For each condition, we ran 5 pairs of trials, changing only server parallelism and alternating the order. We saved [trial records](phase-2-paired/phase-2-runs.csv) and [viewer results](phase-2-paired/phase-2-viewers.csv) separately. In the slow and stopped cases, we restricted reads for 50 of the 1,000 viewers. Missing packets and disconnects are totals over 5 trials. The delivery rate for restricted viewers is the total number of packets received divided by the total expected across all trials.

| Condition | Parallelism | Normal p99 ms | CPU % | Peak RSS MiB | Normal missing / disconnects | Restricted delivery rate | Restricted disconnects |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 viewer | 1 | 1.24 (1.10–1.36) | 1.9 (1.7–2.1) | 39.6 (39.6–39.9) | 0 / 0 | — | — |
| 1 viewer | 2 | 1.13 (1.10–1.20) | 2.2 (2.1–2.4) | 40.3 (40.2–40.5) | 0 / 0 | — | — |
| 1,000 viewers | 1 | 31.96 (31.09–32.84) | 54.4 (51.5–56.1) | 125.1 (124.5–125.6) | 0 / 0 | — | — |
| 1,000 viewers | 2 | 35.71 (33.25–36.75) | 110.3 (108.4–110.5) | 125.3 (124.6–125.9) | 0 / 0 | — | — |
| 50 slow | 1 | 38.66 (35.42–50.16) | 53.1 (51.2–53.3) | 126.4 (125.7–126.7) | 0 / 0 | 42.58% | 0 |
| 50 slow | 2 | 35.37 (33.85–37.39) | 103.9 (103.7–104.5) | 126.0 (125.5–127.4) | 0 / 0 | 42.66% | 0 |
| 50 stopped | 1 | 53.51 (38.61–60.13) | 52.5 (51.6–53.6) | 125.8 (125.7–126.8) | 0 / 0 | 15.22% | 197 |
| 50 stopped | 2 | 34.73 (33.41–35.30) | 103.5 (103.0–105.0) | 125.1 (124.8–125.5) | 0 / 0 | 13.65% | 217 |

With 1,000 normal viewers, parallelism 1 used 49% to 53% less CPU in all 5 pairs. Its p99 was also lower in these 5 pairs, but the ranges overlapped in the earlier viewer count tests. We do not know whether the same latency gap would persist at other times.

When 50 viewers stopped reading, parallelism 2 gave normal viewers a lower p99 in all 5 pairs. Of the 250 viewer sessions with stopped reads, 197 disconnected at parallelism 1 and 217 at parallelism 2. Both disconnects and the amount received differed. Choosing by normal viewers' p99 alone would miss the impact on viewers who stopped reading.

## When some viewers read slowly

For about 16 seconds, 5 of 100 viewers or 50 of 1,000 viewers read at the equivalent of 32 KiB/s or stopped reading. Server parallelism was 14 for 100 viewers and 2 for 1,000. The write timeout was 10 seconds except in the rows marked "2 s". The denominator for the delivery rate includes all packets expected by restricted viewers, even after disconnection. For slow and stopped viewers, p99 is in seconds. To calculate the delivery rate, we divided the total received across 5 trials, including the drain period, by the total expected.

| Viewers / queue / read mode | Normal p99 ms | Peak RSS MiB | Restricted delivery rate | Restricted p99 s | Restricted missing | Restricted disconnects / all timeouts |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 100 / 512 / slow | 11.45 (9.51–11.78) | 56.6 | 54.01% | 13.93 | 52,063 | 0 / 0 |
| 100 / 512 / stopped | 10.17 (9.70–11.92) | 56.1 | 14.50% | 16.00 | 96,783 | 22 / 22 |
| 100 / 64 / slow | 9.94 (9.86–10.75) | 53.9 | 42.67% | 13.97 | 64,900 | 0 / 0 |
| 100 / 64 / stopped | 9.90 (8.89–11.10) | 54.2 | 14.96% | 16.00 | 96,266 | 20 / 20 |
| 100 / 512, 2 s / slow | 10.08 (8.85–11.54) | 55.8 | 15.92% | 14.00 | 95,183 | 25 / 25 |
| 100 / 512, 2 s / stopped | 10.38 (8.74–10.89) | 55.7 | 10.74% | 16.00 | 101,039 | 25 / 25 |
| 1,000 / 512 / slow | 39.44 (37.32–48.95) | 144.7 | 53.65% | 13.90 | 524,659 | 0 / 0 |
| 1,000 / 512 / stopped | 34.70 (33.60–35.92) | 143.6 | 14.48% | 16.00 | 968,090 | 219 / 219 |
| 1,000 / 64 / slow | 34.97 (33.33–35.49) | 125.9 | 42.38% | 13.93 | 652,234 | 0 / 0 |
| 1,000 / 64 / stopped | 34.68 (31.94–35.78) | 125.1 | 14.97% | 16.00 | 962,493 | 212 / 212 |

Every trial had 0 missing packets and disconnects for normal viewers. We matched the connection setup order to server logs. Every session that exceeded the write timeout in a mixed trial belonged to a restricted viewer. With 50 slow viewers out of 1,000, reducing the queue from 512 to 64 lowered peak RSS from 144.7 MiB to 125.9 MiB. Slow viewers had 0 disconnects in both cases, but their delivery rate fell from 53.65% (53.1% to 55.0% by trial) to 42.38% (42.3% to 42.5%). With 100 viewers and a 2-second write timeout, all 25 slow viewer sessions disconnected across the trials.

Reading buffered video after reads resume does not establish that viewers have caught up to live video. A comparison with a design that disconnects viewers must include reconnection and the wait for the next IDR.

## Joining midstream and reconnecting

Of 100 viewers, 1 joined 7.25 seconds after the stream started. In the reconnect case, the viewer had already joined once and voluntarily disconnected at about 6 seconds. We timed receipt of the first RTP packet and the first complete IDR from completion of the `PLAY` exchange. Excluded packets are those sent before the viewer connected or during the planned absence. The remaining 99 viewers formed the normal group.

| Action | First RTP ms | Complete IDR ms | Excluded | Missing | Unexpected disconnects | Normal p99 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Join midstream | 19.0 (12.5–19.6) | 755.8 (754.9–760.1) | 3,685 | 0 | 0 | 10.36 |
| Reconnect | 19.1 (15.8–20.2) | 755.7 (754.3–760.4) | 1,465 | 0 | 0 | 9.33 |

Packets started arriving after about 19 ms, but a complete IDR took about 756 ms. The viewer joined at 7.25 seconds, and the publisher sent the next IDR at about 8 seconds. These timings cannot predict the average wait in general.

In [tests with FFmpeg and FFplay](phase-2-interop.csv), all 180 frames after joining midstream matched the directly decoded reference in each of 5 trials per setting. The time from requesting FFplay startup to detecting its first decode log was 2,300.51 ms (2,276.38 to 2,312.61 ms) with `-pkt_size 1200` and 2,297.62 ms (2,259.30 to 2,316.28 ms) without it. Both the launch timing and the measurement interval differ from the table above.

Without the option, MediaMTX repacketized 1,472 B RTP packets to fit its 1,452 B limit in all 5 trials. We chose `-pkt_size 1200` to measure latency across matching packets because it avoided repacketization in all 5 trials.

## Measurement limits and next decisions

- In the 135 main trials, average host CPU usage per trial ranged from 2.0% to 59.5%. Load generator CPU usage peaked at 269.8% (100% for 1 core). File descriptor counts peaked at 1,014 for the server and 2,004 for the load generator. We collected 188 to 199 samples per trial, with a maximum interval of 116.83 ms. The durations of the send and resource measurement windows differed by at most 4.03 ms.
- Across all trials, the largest delay relative to the scheduled send start was 29.26 ms. The highest per-trial p99 of that delay was 2.51 ms. The host had spare CPU capacity overall, but we cannot isolate the wait on a specific core or for a single write.

- Across the 75 additional trials, host CPU usage reached 26.1%, the largest delay relative to the scheduled send start was 6.41 ms, and the longest sampling interval was 111.42 ms. Normal viewers recorded 0 missing packets, disconnects, and arrivals during the drain period.
- In [CPU profiles from separate trials](phase-2-profile.txt) with 1,000 viewers, [TCP sends to viewers](../research/mediamtx.md) accounted for 94.65% of cumulative samples at parallelism 14 with a queue of 512, and 90.36% at parallelism 2 with a queue of 64. We ran 1 diagnostic per setting for about 10 seconds. These samples include lower-level writes, so we cannot isolate the benefit of removing copies. In Phase 4 we will also examine batching and the number of writes.
- This short, constant-rate test relayed 1 stream to many viewers. Traffic over a physical NIC, multiple publishers, and long-term stability need separate tests. We could not determine why changing parallelism affected the results or isolate the effect of reducing copies.
- [Phase 3](../phases/03-mvp.md) will prioritize decoding with real clients and releasing resources on errors. In [Phase 4](../phases/04-optimization.md), we will measure both servers with the same procedure and check whether memory savings come at the cost of latency, CPU usage, or service for slow viewers.

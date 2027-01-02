# Moving Hakudo to Blood 0.0.30

[Upgrade procedure](../development.md#update-the-blood-toolchain) · [Memory accounting](../relay.md#how-the-reservations-work) · [Phase 7 method](phase-7.md) · [Distribution notices](../research/distribution.md#blood-0030-notices)

**Both builds delivered every packet to 1,000 viewers in all 20 trials.** The upgraded build had lower peak resident memory in every pair. With 100 paths the median fell by 7.2%. CPU and latency ranges overlapped for both workloads.

## Why the relay changed

`blood rewrite --to 0.0.30` changed only the two `toolchain` fields. It flagged four uses of `std.sys.Poller` because the type is now move-only. Both packages passed `blood --frozen check` without edits to those uses. With only the version pins changed, 13 of 70 native server tests failed on the Mac mini.

Blood 0.0.30 can reserve more than the requested number of bytes. In a release build, `Bytes.with_capacity(1200)` and `Bytes.with_capacity(1472)` both returned a capacity of 1,536. The relay reserves and refunds the requested size. Its capacity checks caught the discrepancy.

The [buffer helper](../../server/budget.blood) now allocates `Bytes.zeroed(size)` and clears its length before use. This kept capacities at 1,200 and 1,472 in the same probe. The relay still checks capacity when allocating input, shared RTP and frame buffers. Future toolchains may change how much space they reserve. The extra initialization also touches memory on the forwarding path.

The [TCP regression test](../../experiments/phase3/test_relay.py) grows the input buffer for a 1,500-byte SDP, then relays a 1,200-byte RTP packet at the configured packet and frame limits. It passed with 0.0.26, failed with the pins alone and passed with the new buffer helper. The server returned to idle after teardown.

## Comparison on the Mac mini

On 2027-01-02 JST we tested release builds from [the Phase 7 merge](https://github.com/tatsuya0619/hakudo/commit/d98cf6857642b226c2346fbd5cbc7c331fab4669) and [the upgrade](https://github.com/tatsuya0619/hakudo/commit/07a9dcdbc3905281484bb95e619122fb7d95ac09). This compares the compiler, standard library and required code change together. Both used Apple Clang 21.0.0 on an M4 Pro with 14 CPU cores, 64 GiB of memory and macOS 27.3.1. The executables measured 620,147 B and 435,811 B respectively. Both linked only to system libraries.

Each cell shows the median and range of five trials. CPU uses 100% for one core. Peak RSS is the relay's highest sampled resident memory in each trial. We measured delay from the sender's write of a picture to the viewer's read of each complete RTP block. Worst path p99 is the largest per-path p99 in a trial.

| Paths × viewers per path | Blood | Relay CPU (%) | Peak RSS (MiB) | Pooled p99 (ms) | Worst path p99 (ms) |
| --- | --- | ---: | ---: | ---: | ---: |
| 1 × 1,000 | 0.0.26 | 17.408 (16.856–18.282) | 12.375 (12.359–12.406) | 12.433 (11.933–12.635) | 12.433 (11.933–12.635) |
| 1 × 1,000 | 0.0.30 | 17.176 (17.076–17.522) | 12.188 (12.172–12.219) | 12.559 (12.133–12.819) | 12.559 (12.133–12.819) |
| 100 × 10 | 0.0.26 | 20.725 (19.679–21.057) | 24.797 (24.594–24.812) | 12.978 (12.285–13.278) | 13.952 (13.422–14.069) |
| 100 × 10 | 0.0.30 | 19.964 (19.728–20.759) | 23.016 (22.734–23.078) | 12.947 (12.629–13.129) | 14.181 (13.638–15.268) |

Each trial delivered 4,528,000 RTP packets and 5,091,333,000 bytes before drain. The server returned to six open file descriptors. The largest packet delay was 17.43 ms. The sender fell at most 9.20 ms behind schedule, below the 33.33 ms interval between pictures. The highest average CPU readings were 14.09% for the host and 90.64% of one core for the generator.

The median peak RSS fell by 1.5% for one path and 7.2% for 100 paths. With 100 paths, the median peak [application reservation](../relay.md#how-the-reservations-work) fell from 113,210,432 to 107,034,592 bytes. The relay can reserve space before the OS needs to keep those pages in memory.

Median pooled p99 rose by 0.13 ms for one path and fell by 0.03 ms for 100. The median of the worst path p99 values rose by 0.23 ms with 100 paths. These short loopback runs leave small changes in CPU and latency unresolved. We did not measure Linux performance or rerun the [MediaMTX comparison](phase-4.md).

### How to repeat the comparison

1. Build with `blood --frozen build --release` in `server` at each revision in its own [development shell](../development.md#set-up-the-development-environment-with-nix). Keep both binaries. Use the upgraded shell and [Phase 7 driver](../../experiments/phase7/measure.py) for both runs. Set the soft file descriptor limit to 2,048.
2. Use `measure.prepare` once with five rounds. Give each version a separate output directory with identical `load`, `input.rtp` and `input.sdp` files. Record the build's Blood version and binary hash for each copy. `measurement_blood` identifies the common driver environment. Check the input, generator and executable hashes before and after the series.
3. Call `measure.trial` for each pair in `measure.order(5)`. In odd rounds run one path first, then 100. For each workload run 0.0.26 before 0.0.30. Reverse both orders in even rounds. Run one trial at a time, with no other builds or load tests. Save the rows for each version in trial order.
4. Use 1,100 connections, 32 MiB per path and 128 MiB for the process. Replay the same 720p30 H.264 video on each path over loopback. Warm up for 4 seconds, measure for 20 and allow 2 more for drain.

Verify the saved [0.0.26 records](blood-0-0-30/before/runs.csv) and [0.0.30 records](blood-0-0-30/after/runs.csv) from the repository root. The metadata for [0.0.26](blood-0-0-30/before/metadata.json) and [0.0.30](blood-0-0-30/after/metadata.json) includes the input and build hashes.

```sh
python3 -B experiments/phase7/results.py docs/benchmarks/blood-0-0-30/before
python3 -B experiments/phase7/results.py docs/benchmarks/blood-0-0-30/after
```

### Separate CPU profiles

In a rehearsal for each build and workload, we read the relay's process counters at the start and end markers and sampled stacks with `sample` for six seconds at 1 ms intervals. System time accounted for most of the relay's CPU time. Most kernel leaf samples were in `kevent64`. The largest group after that was `writev` [before](blood-0-0-30/before/profile.json) and `__sendto` [after](blood-0-0-30/after/profile.json). Sampling includes time waiting for events. These runs do not establish a throughput limit.

## Playback checks

The [macOS run after merging Phase 7](https://github.com/tatsuya0619/hakudo/actions/runs/53234797025) initially decoded 172 of 180 reference frames before Hakudo started. A retry passed with the same code. In a separate local check, pausing the reference FFplay for 400 ms after frame 34 left 170 frames with the default FFmpeg profile. This reproduces the symptom but does not establish why the CI run lost frames.

The [reference viewer](../../experiments/phase1/rtsp-probe.py) now uses `-noframedrop` just like the live viewers. With the same pause, both profiles decoded all 180 frames and matched the uninterrupted checksums. The [single-path](../../experiments/phase3/playback.py) and [two-path](../../experiments/phase3/multistream.py) checks still compare every frame in order. Swapping the two reference sequences made the two-path check fail.

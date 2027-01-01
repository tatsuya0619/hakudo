# Source publication and the v0.1.0 release decision

[Try the source build](../README.md) · [License and distribution policy](decisions/0010-oss-distribution.md) · [Stability tests](benchmarks/phase-5-method.md) · [Recovery](recovery.md)

**Hakudo uses the [MIT license](../LICENSE).** Build it from source. We have not released prebuilt binaries. The [distribution policy](decisions/0010-oss-distribution.md) calls for one executable on macOS. The owner decides separately whether to publish the source and whether to distribute v0.1.0.

[Source builds and playback tests](development.md#required-pr-and-ci-checks) cover Apple Silicon Macs and Ubuntu 24.04 on x86_64 and arm64. Use a trusted, single-user machine. Each process relays one stream. The server does not support LAN access, audio, recording, authentication, or encryption.

## Source import

On 2027-01-02 JST, we created [the first Hakudo commit](https://github.com/tatsuya0619/hakudo/commit/65aa5061897246f28a21dec8995b74b1bb14917f) from a reviewed snapshot. All 263 files matched the source revision in name, content, and executable permissions. We kept the licenses and benchmark data. The [original development history](decisions/0011-hakudo.md#proposed-publication-process) stays private.

- [CI for the initial commit](https://github.com/tatsuya0619/hakudo/actions/runs/53165220301) passed on macOS 26 arm64 and Ubuntu 24.04 on x86_64 and arm64. Both Linux jobs also tested the static musl build. For each build, both FFplay viewers matched a direct decode of all 180 test frames on that runner.
- On an Apple Silicon Mac mini, we cloned the new repository and ran the [required checks](development.md#required-pr-and-ci-checks). We verified the [one-terminal example](../README.md#try-it-in-one-terminal) and ran the [75-second example](../README.md#watch-a-test-stream) with two headless viewers. The relay processed 2,250 frames and returned to idle with no connections.
- The [standalone test](#run-the-relay-locally) started the executable on its own, verified forwarding, and removed it. The executable matched the [post-rename SHA-256](#checks-after-the-hakudo-rename). The import checks did not repeat the [endurance tests](benchmarks/phase-5.md).

## Before publishing the source

The initial checks apply to the first commit. For the exact revision that will become public, complete the following review.

- [ ] Have the owner confirm the [copyright notice](../LICENSE), the rights to each contribution, and [third-party data and sources](../THIRD-PARTY-NOTICES.md). Exclude anything with unresolved terms.
- [ ] Review changes since the import. Verify the author and committer identities, file contents, and permissions. Check the [CI results](https://github.com/tatsuya0619/hakudo/actions/workflows/ci.yml), documentation links, and playback on the selected revision.
- [ ] Review access, installed apps, Pages, and Actions. Check commits, branches, PRs, issues, and workflow logs for personal information and secrets. [Changing visibility](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/managing-repository-settings/setting-repository-visibility) exposes the Actions history and logs.
- [ ] Agree on a [private reporting channel](../SECURITY.md) and who will monitor it.
- [ ] Obtain the owner's approval to publish `tatsuya0619/hakudo` at the selected commit. Merging a PR does not grant that approval.

After publication, enable [private vulnerability reporting on GitHub](https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/configure-vulnerability-reporting/configure-for-a-repository). Check that the reporting form and the instructions in `SECURITY.md` agree.

## Checks after the Hakudo rename

On 2027-01-01 JST we tested a source snapshot without Git history on a Mac mini (M4 Pro, macOS 27.3.1, arm64). The Blood 0.0.26 release build measured 603,555 B. Its SHA-256 was `8ee30cc2ef4854c71d21155f94d6436c3bcc0ee53adaf68a8d4fd285eba04523`. Its only direct link was `/usr/lib/libSystem.B.dylib`.

- Following the [README](../README.md), we sent 75 seconds of test video with FFmpeg 9.0.2. We connected 2 headless FFplay 9.0.2 viewers. Both playback clocks advanced to about 73 seconds. When the stream ended, the server released all 3 connections and returned to idle. We then stopped it with Ctrl+C.
- The [combined test](#run-the-combined-check) deployed the `hakudo` executable alone, relayed video, and removed the installation. Each of the 2 FFplay viewers matched the direct decode for 180 frames. See the [summary and executable details](benchmarks/hakudo-smoke/summary.json).
- The [short comparison with 100 viewers](benchmarks/hakudo-smoke/metadata.json) ran each configuration once. We tested Hakudo's default and connection-preserving modes and MediaMTX v1.23.0 at parallelism 1 and 2. [All 4 conditions](benchmarks/hakudo-smoke/runs.csv) met the measurement criteria and [delivered all 452,800 packets](benchmarks/hakudo-smoke/viewers.csv) during the 20-second measurement.
- We ran the [1,000-viewer stability tests](benchmarks/phase-5-method.md) with `--short`. The steady run lasted 68 seconds, churn lasted 20 seconds, and slow and stalled reads each lasted 30 seconds. After each run, the server released the connections and accepted another stream. All 4 verdicts were inconclusive because these were short runs (`inconclusive short run` in the English output, exit code 2).

Recompute the stored short comparison from the repository root. Look for `regular 1/1` in all 4 conditions.

```sh
python3 -B experiments/phase4/results.py docs/benchmarks/hakudo-smoke
```

These checks establish functionality only. We have yet to run endurance tests with the renamed executable, build and play it on another Mac, or have someone outside the development team reproduce the results.

## Distribution checks on the development machine

The following development machine and MacBook Air records refer to [myaku before the rename](decisions/0011-hakudo.md#historical-test-records). They retain the executable names and hashes used at the time.

We ran the [temporary deployment and removal check](../experiments/phase5/distribution.py) twice with the executable from the [stability test](benchmarks/phase-5.md). Both runs produced matching [results](benchmarks/phase-5/distribution.json). Each run copied just the executable into an empty directory. We tested normal startup separately from startup with dynamic library logging.

| Item | Result |
| --- | --- |
| Executable | 1 file, `myaku`. Mach-O arm64, 603,554 B. SDK 27.3, minimum OS set to 15.0. |
| SHA-256 | `e39320adff7c1420d9f0adce1723d656feb7898fae8faefe609047cdab82ebec` |
| Signature | The ad hoc signature passed `codesign --verify --strict`. This did not verify developer identity or notarization. |
| Runtime dependencies | The only direct link was `/usr/lib/libSystem.B.dylib`. All 81 other files reported by `DYLD_PRINT_LIBRARIES` were under `/usr/lib/`. |
| Startup and relay | The environment contained only `PATH=/usr/bin:/bin`. We used `lsof` to confirm that the TCP listener bound only to `127.0.0.1`. Both viewers received data. When one reset its connection, the other kept receiving data. |
| Shutdown and removal | The server released 3 connections and exited with code 0 on SIGTERM. After registering for `kqueue` notifications, we observed the exit and no fork or exec events. We removed the executable and its directory. |

The test met both [ADR 0005](decisions/0005-dependencies.md) requirements within its scope. The server ran as a single executable with no extra runtime dependencies. The test did not cover activity before process monitoring began, startup without development tools, or the first launch after downloading a distribution.

### Rebuild from source

On 2026-12-31 JST we used `git archive` to extract the older revision `57b168e`, which added [generated tests](../server/roundtrip_tests.blood), into a separate directory. We verified the [official tar archive hash](research/distribution.md#environment-for-reproduction) and used `blood` and `std-store/` from that archive together. We cleared the environment. We then set isolated `HOME`, `TMPDIR`, and `BLOOD_CACHE_DIR` values, restricted `PATH` to the tool directory and `/usr/bin:/bin`, and set `BLOOD_THREADS=2` and `BLOOD_JOBS=1`.

In `server`, `blood --frozen build --release` produced a byte-for-byte match with the development build according to `cmp`. The only files added to the server after the endurance run were [tests](../server/roundtrip_tests.blood). The SHA-256 also matched the executable used in that run. We have not checked reproducibility across SDKs or with a signed distribution.

### Reproduction from the instructions alone

On the same development machine, a separate agent without access to the work history extracted a fresh copy of the older revision `e8780e7` containing the [instructions](#instructions-for-first-time-testers). It used the installed development and playback tools and a verified copy of MediaMTX.

- The build and deployment records matched. Both [FFplay viewers](benchmarks/phase-5/smoke/playback.json) matched the direct decode for 180 frames each.
- In [all 4 short comparison conditions](benchmarks/phase-5/smoke/runs.csv), all 452,800 packets arrived in the [20 seconds after warm-up](benchmarks/phase-5/smoke/viewers.csv). During warm-up, the MediaMTX configurations each missed 100 deliveries and myaku missed 0. Recomputing from disk gave the same summaries as the initial export.
- The comparison example overwrote the path to a local MediaMTX executable even when set in advance. We moved that assignment into the download step so users with an existing copy can skip it. We also made `TMPDIR` select the parent of the working directory.

### Combined test on the development machine

After the instructions-only check, we ran the [combined script](../experiments/phase5/try_mac.py) on the development machine. It built in a temporary directory whose name contained spaces. The executable and deployment results matched the earlier records.

In the [first short comparison](benchmarks/phase-5/try-mac/initial/summary.json), the publisher feeding default myaku had a [maximum send lag](benchmarks/phase-5/try-mac/initial/runs.csv) of 79.97 ms. All packets arrived, but the run missed the measurement criteria and exited with code 1. The cause remains unknown. We added lag and CPU values to the summary and repeated the build and tests with the same criteria. The [second attempt](benchmarks/phase-5/try-mac/repeat/summary.json) met the criteria in all 4 conditions and exited with code 0. We used both attempts to check the procedure and excluded them from the [comparison by viewer count](benchmarks/phase-5-comparison.md).

## Playback on a MacBook Air

**Startup, forwarding, playback, and shutdown passed.** The test ran on 2026-12-31 JST on a MacBook Air (Mac16,12, Apple M4, arm64, macOS 27.3.1 build 26C91). It used the existing build and the default OS protections.

The following conditions and results come from the device report `myaku-34cfeb8-macbook.txt`.

- We copied `myaku-mac-34cfeb8.zip`, a test ZIP for revision `34cfeb8`, from iCloud Drive to a local temporary directory. Before extraction, we verified SHA-256 `3cadd7859541c469c901569d41b4e25222dcc0acfde1a73c2ba33125d8233dd8`.
- After extraction, all 6 files matched `SHA256SUMS`. The executable passed `codesign --verify`. Its SHA-256 matched the [development machine record](#distribution-checks-on-the-development-machine).
- FFmpeg, FFprobe, and FFplay were all version 9.0.2. FFmpeg encoded `testsrc2` with `libx264` and published 1 video stream to `/live` on `127.0.0.1` over RTSP/TCP.

Codex ran the included `demo.sh` in 3 ways. All exited with code 0.

| Command | Result |
| --- | --- |
| `sh demo.sh --check` | FFprobe identified H.264 at 1280×720 and 30 fps. FFmpeg decoded 90 frames after the relay. |
| `sh demo.sh` | FFmpeg and 1 FFplay viewer connected to myaku over TCP and exited automatically after about 31 seconds. |
| `sh demo.sh` with diagnostic logging | FFmpeg encoded 900 frames. FFplay logs showed Metal rendering. The demo exited automatically. |

After normal and diagnostic playback, the demo left no processes, TCP ports in use, or script working directory. The developer then reran `sh demo.sh` and watched the test video in FFplay.

FFplay logged `fd=2` (2 dropped frames) during the diagnostic run. The cause is unknown. This count alone cannot establish whether the relay lost packets.

The diagnostic log included `Failed to parse interval end specification ''` at playback startup and `End of file` when the stream ended. During normal playback, macOS logged an AppIntents registration error. We saw no effect on playback or automatic exit.

The ZIP test did not record the FD limit or whether development tools were installed. It did not verify removal of the distributed files.

## MacBook Air source build and short comparison

We ran [additional tests on the same MacBook Air](benchmarks/phase-5-macbook.md) on 2027-01-01 JST. Two builds with empty caches matched each other. Compared with the Mac mini build, 51 bytes differed in the linker version, UUID, and signature. Executable code and data matched.

We verified startup, forwarding, shutdown, and removal with 1 executable, plus decoding with 2 FFplay viewers. All 4 conditions of the short 100-viewer comparison with MediaMTX passed on the first attempt. We still need tests by someone outside the team and on a machine without development tools.

## Instructions for first-time testers

On Linux, check playback with both the [default build](development.md#verify-playback-without-a-display) and the [static build](development.md#build-a-static-linux-executable). Before distributing a static build, check [notices for musl and other included components](../THIRD-PARTY-NOTICES.md#distributing-executables) and the rebuild procedure for updates. The standalone deployment and short comparison below target Apple Silicon Macs.

Extract the selected commit into a fresh working directory. Run the commands from the repository root. Among the [required tools](development.md#tools-and-test-environments), the build needs Command Line Tools and [Blood 0.0.26](development.md#install-blood-manually). Video checks use FFmpeg with `libx264` and FFplay. The short comparison also uses Go and MediaMTX.

Check `python3 --version` for **Python 3.10 or later**. If `/usr/bin/python3` on your Mac is 3.9, replace `python3` with the path to a supported interpreter. The combined test uses the same interpreter for child scripts. Starting Hakudo requires no Python installation.

In the shell where you set up Blood using the [development guide](development.md#install-blood-manually), run `blood --version`. Check the FD limit with `ulimit -n`. You need at least 164 for the short comparison, 1,064 for the 1,000-viewer tests, and 1,090 for all [required checks](development.md#required-pr-and-ci-checks). Use Python 3.11 or later for the full suite.

### Run the combined check

The [test script](../experiments/phase5/try_mac.py) copies the source into a temporary directory and builds it there. It leaves your `server/hakudo` untouched. It checks standalone deployment, forwarding on a free port, shutdown, and removal. Then it verifies 180 decoded frames each for 2 headless FFplay viewers.

```sh
python3 -B experiments/phase5/try_mac.py
```

If you also have Go and a [verified MediaMTX executable](#compare-with-mediamtx), use the following command to include the 100-viewer comparison in the same run. Set `mtx` to the executable path. The script never downloads MediaMTX.

```sh
python3 -B experiments/phase5/try_mac.py --mediamtx "$mtx"
```

When the script finishes, check `summary.json` in the working directory it printed at startup. A `comparison` value of `null` means the script skipped the comparison. If you requested the short comparison, the script checks that `delivery` and `quality` are both `true` for all 4 conditions. It exits with a nonzero status if any check fails. If the script stops early, use the records written so far to identify the failed step.

- `delivery` checks normal viewers for missed deliveries, duplicates, reordering, drops, disconnections, and the amount received within the measurement window. See `comparison/viewers.csv` for the breakdown.
- `quality` checks the [measurement conditions](benchmarks/phase-4-method.md#evaluate-delivery-quality-and-load), including send lag, CPU use, and sampling intervals. Even if every packet arrives, a maximum send lag (`send_lag_max_us`) of 1 frame period or more (about 33,333 µs) makes the comparison inconclusive. Keep the failed run, avoid other workloads, and repeat all 4 conditions.

The script removes the temporary installation. Its working directory still contains the build, test video, and logs with ports and connection details. Extract only the [fields to record](#what-to-record) before sharing results. Keep the full directory private. To check individual steps, use the following sections.

### Run the relay locally

[Publish and watch manually](development.md#publish-and-watch-a-stream) or temporarily deploy the executable on its own with the commands below. The test chooses a free port. Keep using the same shell so later commands can read `work`.

```sh
work=$(mktemp -d "${TMPDIR:-/tmp}/hakudo.XXXXXXXX")
echo "$work"
(
  set -eu
  unset BLOOD_TOOLCHAIN BLOOD_STD_STORE BLOOD_CPU BLOOD_CC MACOSX_DEPLOYMENT_TARGET
  blood --version
  (cd server && BLOOD_THREADS=2 blood --frozen build --release)
  shasum -a 256 server/hakudo
  python3 -B experiments/phase5/distribution.py "$work/install" --binary "$PWD/server/hakudo"
  python3 -B experiments/phase3/playback.py "$work/playback"
)
```

- In `install/result.json`, check that `installed_files` is `["hakudo"]` and `uninstalled` is `true`. In both runs, `listener` should be `127.0.0.1` and `sigterm_exit_code` should be 0. These checks inspect OS libraries, signatures, and processes. Run them where `otool`, `codesign`, and `lsof` are available and you can observe your own test processes.
- In `playback/result.json`, check that `frames_each` is 180. Two viewers join the same FFmpeg stream midway through playback. The test compares each viewer's 180 decoded frames in FFplay with the direct decode.
- The server starts without these inspection tools or FFmpeg. Provide separate publishing and viewing clients. After a manual installation, finish streaming and viewing, stop the server with Ctrl+C, then remove the executable you installed. Keep test records separately if needed.

### Compare with MediaMTX

Stop other streams, load tests, and builds first. Use a terminal with access to macOS process information.

Follow the download and extraction steps in [Get and verify MediaMTX v1.23.0](benchmarks/phase-2-method.md#rerun-the-tests-on-a-mac). If you already have a verified executable, skip the entire block and set `mtx=/absolute/path/to/mediamtx`.

```sh
mtx_dir=$(mktemp -d "${TMPDIR:-/tmp}/hakudo-mtx.XXXXXXXX")
mtx="$mtx_dir/mediamtx"
(
  set -eu
  test -d "$mtx_dir"
  curl -fsSL https://github.com/bluenviron/mediamtx/releases/download/v1.23.0/mediamtx_v1.23.0_darwin_arm64.tar.gz -o "$mtx_dir/mtx.tar.gz"
  echo "b1de2d7b13fa7c902c1bbd484f8ac90ff2b53cade58b1b893192aa734914b80a  $mtx_dir/mtx.tar.gz" | shasum -a 256 -c -
  tar -xzf "$mtx_dir/mtx.tar.gz" -C "$mtx_dir" mediamtx
)
```

After extraction, pass `--mediamtx "$mtx"` to the [combined check](#run-the-combined-check). Run the next block only if you [built the executable separately](#run-the-relay-locally). Use the same `work` value to check the comparison server's SHA-256, run the short measurement, and recompute the summary.

```sh
(
  set -eu
  echo "6bb0fd294f2b7b22a820771ab9c92918fdcc7bd8341b7adcc84fa613f211ca28  $mtx" | shasum -a 256 -c -
  python3 -Bu experiments/phase4/measure.py "$work/smoke" --suite smoke --mediamtx "$mtx"
  python3 -B experiments/phase4/results.py "$work/comparison" --export "$work/smoke"
  python3 -B experiments/phase4/results.py "$work/comparison"
)
```

The short comparison sends video to 100 normal viewers in 4 configurations, once each. MediaMTX runs at parallelism 1 and 2. Hakudo uses its default policy and its experimental policy that keeps connections open. Check for `regular 1/1` in every condition and verify that reading the `comparison` records gives the same summary. If you see `regular 0/1`, inspect delivery counts, send lag, CPU use, and sampling intervals. Include failed trials in your report.

Use the [Phase 4 main comparison](benchmarks/phase-4-method.md#rerun-the-tests-on-a-mac) to compare viewer counts and the [full Phase 5 tests](benchmarks/phase-5-method.md) for long-term stability. The short comparison cannot establish which server performs better with 1,000 viewers.

### What to record

Track verification on another Mac separately from verification by someone outside the team. One tester can cover both.

| Item | Details to record |
| --- | --- |
| Tester and environment | Whether the tester contributed to development, date, Mac model, OS, CPU, FD limit, and tool versions |
| Source of the build | Commit, binary SHA-256, and whether the tester built locally or obtained a distribution |
| Short comparison reproducibility | Load generator SHA-256 (`loader_sha256`) in `comparison/metadata.json` and whether `go version -m` shows Git information in `smoke/load` |
| Outcome | Last step completed and number of viewers that played video. Record deployment, listener, relay, shutdown, removal, the 4 short comparison conditions, main comparison, and endurance tests separately. |
| Problems | First failed step, expected and actual results, missing instructions, and location of the records with sensitive information removed |

## Decisions before distribution

1. **Confirm platform support.** Once the package and channel are known, test everything from download through removal on a separate Apple Silicon Mac without development tools. Mach-O `minos 15.0` is a build setting. Running on macOS 15 and on Intel Macs remains unverified. Distribution of Linux binaries is undecided.
2. **Choose a version and identifier.** The [package](../server/package.blood) version is `0.1.0`. For now, identify a build by its commit and executable SHA-256. For the first release, we propose matching the `v0.1.0` tag to the package version following [SemVer guidance for 0.y.z](https://semver.org/). If startup arguments or relay behavior change incompatibly, include the changes and migration steps.
3. **Review licenses and notices.** Follow the [review of embedded code](research/distribution.md#notices-checked-in-phase-5) to trace the standard library, runtime, and data. Determine the notices required for the exact distribution build and compare the bundled texts with upstream.
4. **Choose a distribution channel.** The test ZIP passed between the developer's Macs. Downloads face [Gatekeeper checks](https://support.apple.com/guide/security/gatekeeper-and-runtime-protection-sec5599b66df/web). The current ad hoc signature check cannot establish that an externally distributed copy will start. Decide on the channel, including [Developer ID and notarization](https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution), and any costs separately. Verify the result with normal OS protections in place.

### Proposed Mac ZIP contents

| File | Contents |
| --- | --- |
| `hakudo` | The only executable. Check that it can start and relay on its own. |
| `README.txt` | Offline instructions for supported environments, limitations, startup, FFmpeg and FFplay checks, shutdown, and removal. |
| `LICENSE`, `THIRD-PARTY-NOTICES.md` | Hakudo's MIT license and notices for third-party works in the distribution. |
| `notices/blood-0.0.26/` | For builds with this version of Blood, the original `LICENSE`, `THIRD-PARTY-NOTICES.md`, and `UNICODE-LICENSE.txt`. |

Exclude the Blood toolchain, FFmpeg, FFplay, MediaMTX, Go, and Python. Record SHA-256 hashes for both the executable and the ZIP. Publish the ZIP checksum outside the archive.

On 2027-01-01 JST we built a trial ZIP with this layout on the Mac mini using the executable from before the rename. After extraction, all 7 files matched the originals and only `myaku` had execute permission. The extracted executable passed the [standalone deployment check](../experiments/phase5/distribution.py) with results matching the [Phase 5 record](benchmarks/phase-5/distribution.json). This local trial did not test first launch after download or notarization.

## Proposed release procedure

- Pin the commit. Run `./scripts/check` and the distribution, playback, comparison, and stability tests. Repeat affected checks if the executable, toolchain, or conditions change. Hold the release if critical issues, reproducibility failures, or questions about redistribution remain.
- Document the target OS and CPU, installation, removal, recovery, limitations, changes, and verification results. For a binary distribution, finalize the file list, sizes, and SHA-256 hashes after signing and other processing. Verify the actual package on another Mac.
- The owner decides whether to release. Once approved, tag the selected commit and distribute within the approved scope. Publishing the source alone does not authorize a release.
- If a critical problem emerges after distribution, stop distribution. Record the affected version, hash, impact, and workaround. Stop using the first release if no verified earlier version is available. Verify the fix as a separate version.

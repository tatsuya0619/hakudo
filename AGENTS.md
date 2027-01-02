# Working on Hakudo

## Level 3 delegation by default

Level 3 describes how the user and the agent divide work on this project. The user chooses the phase. The agent breaks it into tasks, investigates, implements, verifies, documents the results, and answers questions within that scope.

- Choose the sequence, file layout, local implementation details, and tests within the agreed scope.
- Consult the user on changes to goals, scope, or implementation language, designs that are hard to reverse, licensing, and other major decisions. Present options, evidence, and a recommendation. Continue independent work while waiting.
- Report the outcome, verification results, remaining risks, and recommended next steps. Wait for the user's review and agreement before starting the next phase.
- Publishing a repository, incurring charges, and destructive operations each require separate approval.

## Pull requests and review

- Create a working branch, verify the change, commit, push, and open a PR. Explain the purpose, changes, verification results, and points for review in English.
- The user reviews and merges. Address feedback on the same branch, repeat the checks, and report the results.
- Scheduled benchmarks do not merge automatically. Only new result files generated and verified by an agreed procedure could qualify in the future. Changes to measurement code, conditions, criteria, or existing results still require normal review.

## Before you start

1. Check the [current status](docs/status.md) and [roadmap](docs/roadmap.md) for the phase and its exit criteria.
2. Read the [project goals](docs/vision.md), relevant research, and design decisions.
3. Check the Git working tree and preserve existing changes.

## Development commands

See the [development guide](docs/development.md) for setup and commands. The [relay guide](docs/relay.md) covers the supported scope and responsibility for releasing resources. Test on `127.0.0.1` on a trusted, single-user Apple Silicon Mac or Ubuntu 24.04 machine (x86_64 or arm64). Keep the Phase 1 prototype in `experiments/phase1`.

- From the repository root, run `nix develop --no-update-lock-file -c ./scripts/check` in the [same environment as CI](docs/development.md#set-up-the-development-environment-with-nix). If the tools are already in place, run `./scripts/check`. This runs the Blood, Go, and Python tests, builds the release executable, and checks real TCP connections, linked libraries, and historical results.
- For the [CI playback test](docs/development.md#verify-playback-without-a-display), run `python3 -B experiments/phase3/playback.py "$(mktemp -d)/playback"` in the development shell after building. Run it again with a fresh output directory and `--ffmpeg-defaults` to cover B-frames and the default RTP packet size. Check both paths at once with `python3 -B experiments/phase3/multistream.py "$(mktemp -d)/multiple"`.
- In that shell, build and start the relay with `./scripts/build && ./server/hakudo`. Each platform has one executable with static OpenSSL. Ubuntu uses [static musl](docs/development.md#build-a-static-linux-executable). Use `./scripts/build --blood check`, `./scripts/build --blood lint` and `BLOOD_THREADS=2 BLOOD_NO_VERDICT_CACHE=1 ./scripts/build --blood test --engine native --timeout 20` for individual checks.
- For [protected access](docs/protected-access.md), run `python3 -B experiments/phase8/playback.py "$(mktemp -d)/protected"` after building. Use temporary identities and loopback for automated tests. Keep credentials, grants and private paths out of test records.
- To [check H.264 with AAC](docs/benchmarks/phase-9.md), run `python3 -B experiments/phase9/playback.py "$(mktemp -d)/audio"`. Repeat in a fresh directory with `--tls --reverse --rate 44100 --mono --packet-size 300`.
- To [check RTSP pull](docs/benchmarks/phase-10-pull.md), run `python3 -B experiments/phase10/playback.py "$(mktemp -d)/pull" --tls`. Use synthetic sources on loopback and keep upstream URLs out of test records.
- To [check H.265](docs/benchmarks/phase-10-h265.md), run `python3 -B experiments/phase10/open_gop.py "$(mktemp -d)/open-gop"` for join and recovery and `python3 -B experiments/phase10/playback.py "$(mktemp -d)/hevc" --tls --codec h265` for protected viewing with AAC.
- After changing forwarding or measurement conditions, also run the [real client and load generator checks](docs/development.md#check-real-clients-and-the-load-generator-on-a-mac-mini) and compare them with the [Phase 3 results](docs/benchmarks/phase-3.md).

Recompute the main Phase 2 results with `python3 experiments/phase2/report.py docs/benchmarks` from the root. For the additional runs, use `docs/benchmarks/phase-2-scale` or `docs/benchmarks/phase-2-paired` as the argument. Test the tools in `experiments/phase2` with `go test -race ./...` and `python3 -B -m unittest`. Follow the [measurement procedure](docs/benchmarks/phase-2-method.md) for load tests.

Recompute the main Phase 4 results with `python3 -B experiments/phase4/results.py docs/benchmarks/phase-4/main` from the root. Measure how much data slow or stalled viewers receive separately from the decoding test that checks whether video returns. See the [comparison procedure](docs/benchmarks/phase-4-method.md) and [performance targets](docs/decisions/0007-performance-targets.md).

Reassess the saved Phase 5 stability results with `python3 -B experiments/phase5/criteria.py`. See [how to repeat the tests](docs/benchmarks/phase-5-method.md) and the [distribution checklist](docs/release.md). Use short runs for functional checks only. Exclude them from the endurance verdict.

Check the [Phase 7 workload](docs/benchmarks/phase-7.md) with `python3 -B experiments/phase7/results.py docs/benchmarks/phase-7`. Review path ownership, retained data from previous publishers and both budgets when changing admission or forwarding.

## Starting a phase

Open the phase plan from the [roadmap](docs/roadmap.md) and compare it with the preceding phase's results. Check the following points proactively and in order.

1. Define the goals, research and implementation scope, and exclusions. Group tasks under Must, Should, and Later.
2. List open decisions, the evidence each needs, and when to decide.
3. Identify technical risks, failure modes, and measurement limits. Choose what to test first.
4. Order the work by dependency. Identify parallel tasks and assign responsibility for shared files.
5. Give each Must item a deliverable and a verification method. Check the exit criteria, prerequisites for the next phase, and options for unresolved items.
6. Compare the plan with the goals, existing architecture decision records (ADRs), and adjacent phase plans. Look for gaps, contradictions, and unsupported assumptions.
7. Brief the user on the sequence, exit criteria, risks, and decisions that need input. For major decisions, include alternatives and the reasons for your recommendation.

After presenting the plan, continue within the agreed scope. Record agreed changes in the phase plan and keep [progress and open items](docs/status.md) up to date.

## Parallel work and handoff

- By default, give each independent implementation task a short-lived thread, Git worktree, branch, and PR. Assign responsibilities first. Sequence changes that touch the same files or shared interfaces.
- Delegate independent research questions to parallel subagents for read-only work. The parent verifies the evidence, integrates the findings, and records progress and design decisions. Researchers need no separate PRs.
- After merge, check that someone can resume from the repository or PR without the conversation history. Include the rationale, verification results, and open issues. Then archive the work thread.
- Run performance measurements on a machine free of other load tests and heavy builds. Even when developing alternatives in parallel, measure them one at a time under the same conditions.

## Using pstack

- Start with `poteto-mode` for changes across files, externally called function signatures, design decisions, unexplained bugs, or performance problems. Let pstack select the workflow and skills.
- When the task is clear, you can invoke a skill directly. Use `swarm` for parallel research, `architect` for design, and `arena` to compare alternatives. Check measurement validity with `benchmark-checklist` before reporting performance.
- Handle simple questions and small single-file edits with clear verification steps directly. The phase scope and merge permissions still apply when using pstack. Monitor a PR continuously only on request.

## Verification and records

- Reply to the user in the language they use. Write repository documentation, code comments, tool messages, commit messages, and pull requests in English. Use lowercase kebab-case for filenames under `docs`.
- Specify the Blood version and check language features with small examples. Record sources and test conditions in `docs/research/`.
- For major design decisions, write an ADR in `docs/decisions/` with the context, options, rationale, and consequences. Distinguish proposals from approved decisions. When a decision changes, link the earlier record to its successor.
- Give the conditions and results for each performance claim. Record methods and results in `docs/benchmarks/`. Distinguish hypotheses from measurements.
- Run the relevant builds and tests for code changes. Check links and consistency for documentation changes. Report anything you could not verify.
- Update [status](docs/status.md) when progress or next steps change. Reflect agreed plan changes in the [roadmap](docs/roadmap.md).

# ADR 0011. Rename the project to Hakudo and preserve benchmark records

**Rename approved on 2027-01-01 JST.** Source publication and binary distribution require [separate decisions](../release.md).

## Context

Another Blood project uses the same name. Rename the project before its first public release so users can distinguish the two when searching or installing.

## Decision

The product name is Hakudo, Japanese for "heartbeat." Use `hakudo` for the Blood package, namespace, and executable, and `hakudo.main` for the entry point. The [Phase 4 comparison tool](../../experiments/phase4/measure.py) uses `--hakudo` to select the server binary. Keep the listener, stream path, startup arguments, and memory budgets unchanged. Since we renamed the project before release, we will provide no command under the old name.

## Historical test records

- In records for Phases 1 through 5, `myaku` refers to the server before the rename. Preserve the name, hashes, input conditions, and results as measured. Old commit IDs identify the revisions used for testing. Those commits belong to the original development history and cannot be checked out in this repository. [Recomputing summaries from saved results](../benchmarks/phase-4-method.md#recompute-the-saved-results) requires no Git history.
- Changing old filenames or hashes would break the link to the version we measured. In new `binary_sha256` output, the Phase 4 comparison tool uses `hakudo` as the key for the server. For [packet pacing tests](../benchmarks/phase-4-pacing.md), use main benchmark results from the same version.
- The rename changes the hashes of the executable and benchmark code. [Post-rename checks](../release.md#checks-after-the-hakudo-rename) verify operation and video relay. Keep these checks separate from the long runs and results on other Macs that predate the rename.

## Proposed publication process

Publishing the existing development history would also expose past author information and reviews. We recommend importing only reviewed files into a new private repository and checking them again there. Keep the original history private. Retain copyright notices and data provenance in the public copy. Creating the destination repository and making it public each require the owner's approval.

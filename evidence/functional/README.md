# Audited digital evidence snapshot

These are exact-byte archival copies of the reports audited in
[functional acceptance](../../docs/review/FUNCTIONAL_ACCEPTANCE.md).
`archive_manifest.json` maps original build paths to archived paths and hashes.
Copying reports is not a new execution. Original commands, tool versions, source
hashes and scope remain in each report; absolute paths identify the original
Windows runner. Reproduction creates fresh reports under `build/`.

The full successful withheld workload is under `heldout-complete/`, including
its loaded image and raw external-pin trace. `heldout/report.json` deliberately
remains the earlier **FAIL: simulation timeout**. Identical instruction words
passed all 777 cases with a longer simulator wall-time limit. Neither firmware
nor hardware was changed to obtain that pass.

The `reviewer-mutations/first-run.json` copy preserves the experiments before
line-ending normalization; the later report records the refreshed run. All
three reviewer-selected mutant instances were detected by the existing tests.

Reports establish the documented digital test/proof scopes only. They do not
establish routing, power connectivity, DRC, LVS, analog behavior or silicon
performance. The GitHub assurance workflow also retains raw proof and mutation
logs in its downloadable artifacts.

# Physical-audit preflight and demonstration review

Reviewed implementation at source head `447e098`, before final routed artifacts were available. This is a static review of the audit machinery and claims, not acceptance of a physical implementation.

## Findings requiring correction before audit acceptance

**PHYREV-001 — HIGH: a failed OpenROAD pipeline can appear successful.** The read-only audit step pipes `docker ...` into `tee`, but its initial workflow did not specify `shell: bash` or enable `pipefail`. GitHub's unspecified Linux shell uses `bash -e`; the pipeline can therefore return the successful logger's status after OpenROAD exits with failure. The script's `SystemExit(1)` alone does not protect the job. Set explicit Bash with pipeline failure propagation, and independently require the produced JSON to report all 12 chains accepted. Missing JSON must fail as well. This blocks trusting a green audit job until fixed. [GitHub's shell behavior](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax) documents this distinction.

**PHYREV-002 — MEDIUM: geometry conversion uses DEF units.** The initial script divides OpenDB bounding-box coordinates by `getDefUnits()`. Use `getDbUnitsPerMicron()` or the database conversion API for coordinates, and record both unit values. DEF serialization units and database geometry units are distinct; equality must not be assumed. This affects reported placement distances, not RTL or routing. [OpenDB's block API](https://openroad.readthedocs.io/en/latest/doxygen_output/html/classodb_1_1dbBlock.html) distinguishes these methods.

**Additional audit hardening:** explicitly reject a stage pair driven by the same flip-flop, and report every intervening gate's connected input nets. The current traversal allows combinational reset masking and checks that all traced fanout paths end at the expected second-stage D pin. Listing side inputs makes the reset-mask interpretation independently reviewable. A topology pass is not a proof of clock relationship, reset recovery/removal, routed settling time or metastability MTBF. Those require their own evidence.

The root/physical owners were notified immediately. The implementation recheck below closes these source-review findings; actual final-ODB execution and R6 acceptance remain pending.

## Implementation recheck

**PHYREV-001: CLOSED for the inspected workflow.** The job now explicitly selects Bash for all run steps. The OpenROAD/logging step additionally begins with `set -euo pipefail`, then parses `report.json` and requires `topology_ok is True`, the expected chain count of 12, and 12 recorded chains. A failed process, missing JSON or incomplete/negative report therefore cannot be accepted merely because `tee` succeeds. The owner reports that an injected exit 17 propagated through the pipeline without continuation. The reviewer's attempted local repetition was blocked by Git Bash failing to create a Windows signal pipe before executing the test; it is not counted as an independent runtime pass. Closure is based on the inspected failure propagation and postcondition checks, with pinned-container execution still required.

**PHYREV-002: CLOSED for the inspected script.** Bounding-box conversion now uses `block.getDbUnitsPerMicron()`. The JSON separately records `database_units_per_micron` and `def_units`, so an unequal pair is visible and does not silently scale distances incorrectly.

The additional hardening is present: source and destination cannot resolve to the same FF, and each intervening combinational cell records its other input pin/net pairs. Reset masking can now be reviewed from the report rather than inferred from a gate name. These changes do not impose an arbitrary distance threshold or MTBF claim and do not modify the routed design.

## Scope and API assessment

The audit reads an existing final ODB and does not modify placement or routing. It expects eight protocol-input pairs, three host-input pairs and one reset pair. Named-net lookup failure, non-FF drivers, exposed first-stage ports, unexpected endpoints and excessive-depth/loop paths are intended failures, not reasons to relax the expected-chain list. Legitimate reset logic between stages should be reported and reviewed; pretending the path is direct would overstate the evidence.

The physical specialist inspected the pinned LibreLane container definition: OpenROAD and its Python environment are in the configured PATH, without a required entrypoint initialization step. The database-reader, terminal-direction and placement calls still require an actual pinned-runtime smoke test; static parsing alone cannot validate SWIG API compatibility. Preserve the image digest and OpenROAD version used.

The workflow records the selected GDS run and jobs, ODB hash, audit source hash and audit commit. Its initial requirement was a **completed** GDS job, not necessarily a successful one. That permits diagnostic inspection of an ODB from a failed build; a successful topology audit must never be substituted for that source run's GDS/DRC/LVS conclusions. Review the retained source-job conclusions explicitly.

The existing SRAM power audit runs after post-route STA in the inspected pinned Classic flow, after detailed routing, fill and extraction. It checks exactly two macros, correct net assignment for VDD!, VDDARRAY! and VSS!, and both supply grids without terminal-skipping/floorplanning flags. The physical specialist traced the pinned OpenROAD connectivity failure through `logger_->error` to a thrown exception. No silent Boolean-return acceptance was found. Actual execution logs, macro-model consistency, DRC/LVS and the final GDS remain required; this script is not an IR-drop, current-density or silicon-reliability calculation.

The six FIFO-width warnings and intentionally unused anchor-age bits were not treated as physical failures merely because lint emitted warnings. Any actual tool error or failed required checker remains a failure.

## Existing-build applicability

The reviewer compared all 13 GDS-critical inputs against `rtl-freeze-1`, allowing only CRLF/LF normalization: six RTL files, project metadata, physical configuration, PDN configuration, plugin, stripe script, SRAM power audit and GDS workflow. All matched. Follow-on firmware, documentation, plots and read-only audits alone do not require rerouting that unchanged physical source. Preserve this source mapping when associating its results with a newer documentation commit.

## Demonstration and figures

No blocking claim or figure defect was found in `docs/DEMONSTRATION.md`, `tools/plot_evidence.py` or the inspected PNGs. Both figures plot archived records from the accepted successful trace, whose SHA-256 matches the functional acceptance artifact. The manifest's script hash also matches the inspected plotting code.

- Case 319 is request 0x3C, transformed response 0x99, launch phase 11 ns, observed start delay 62.56 clocks. The figure marks the allowed 20–128-clock window and shows the recorded pulse/response data.
- Case 517 is the 11 ns stuck-high case. Its fresh fault occurs 466.56 clocks after the input edge, before the 512-clock deadline. The plot selects a fault after that request edge, avoiding the prior sticky-fault interval, and verifies that OE remains zero throughout the depicted failure observation.

The 777-case result, 20 meaningful instructions versus 256 padded image words, separate engine-only continuous-service scope, and simulation limitations are accurately stated. The figures illustrate individual cases and do not replace the full corpus. No silicon, analog, fixed reaction-latency or universal protocol-rate claim is made.

# Review of bounded SRAM power-audit correction

Decision: **accepted for diagnostic replay, pending actual runtime results.** No blocking static implementation defect was found. This is not a power-grid pass or permission to treat the earlier failed GDS run as successful.

The reviewer inspected `.github/workflows/power_audit_replay.yaml`, `physical/replay_power_audit.tcl`, and the three `audit_power`, `audit_power_core` and `audit_obstruction_windows` Tcl files. The correction is justified only by the independently checked regions in [the failure diagnosis](SRAM_POWER_FAILURE_REVIEW.md) and its unchanged geometry certificate.

## Bounds and preserved behavior

The code checks exact GDS and LEF SHA-256 values, macro name/dimensions, database units of 1,000 per micron, and the expected rectangle representation. Its 17 unique local windows match the review certificate. Expansion is only one database unit (0.001 µm), inside the separately verified 0.21 µm empty margin.

Only intersecting Metal4 master-obstruction rectangles are replaced, in the audit process's memory. Pin shapes, nets, routed wires, placement, source GDS and source LEF are not edited by the base audit. The step has no output ODB and does not write its modified in-memory database. Unexpected master/view/unit/obstruction conditions remain errors. The changed-rectangle count must be exactly 17.

The reviewer executed the **actual Tcl `pl_rect_minus` procedure**, using Tcl 8.6.15, against all 105 Metal4 obstruction rectangles in the pinned source LEF. Exactly 17 original rectangles changed, producing 34 retained pieces. Their total removed area was 292.56048 µm². Each retained piece stays clear of every approved window; the pieces are disjoint, and area outside the approved windows is conserved. The window constants were independently parsed and compared to the 17 unique certificate regions. This validates the subtraction routine and constants; it does not replace the actual OpenDB runtime check.

The core audit still requires exactly two macro instances, all three supply-terminal assignments on each, and complete `check_power_grid` calls for VPWR and VGND. It uses neither floorplanning mode nor terminal skipping and does not catch a power-check failure. It emits a pass marker only after both supplies return successfully.

## Replay and negative controls

The replay selects the precise failed audit's `state_in.json` database path, checks that it stays inside the downloaded source artifact, and records original source run, audit commit, script hashes and ODB hash. Each mode launches a new OpenROAD process, avoiding reuse of cached solver state.

- **Base:** run the bounded model correction and require a zero process exit plus the explicit both-supplies pass marker.
- **Real short:** place a small actual VGND metal rectangle inside an actual VPWR stripe in the corrected empty window. This must still fail with PSM-0069 and a short report naming VGND. It specifically tests that removing an abstract OBS does not hide other-net metal.
- **Disconnected macro:** move one macro off the supply grid while leaving its terminal net bindings intact. This must fail with PSM-0069 and an unconnected/disconnected diagnostic. It checks physical connectivity beyond the pin-name assertions.

The workflow explicitly uses Bash/pipefail, retains Docker and logger statuses separately, and refuses logger failure. Negative controls require the expected functional PSM diagnostics; a compilation/API/infrastructure error alone cannot count as detection. The original ODB hash is compared again after all probes. The unchanged original checkpoint then undergoes the separate 12-chain synchronizer audit.

Actual API calls for creating/destroying obstruction boxes and injecting probe geometry must still execute successfully in the pinned runtime. The previously passed synthetic synchronizer smoke validates its own database/Python calls, not every Tcl API in this new replay. Any replay failure remains to be investigated rather than weakening these predicates.

## Physical rebuild implications

`RUN_POST_GRT_DESIGN_REPAIR` and `RUN_POST_GRT_RESIZER_TIMING` are real, default-disabled optimization steps in the pinned LibreLane Classic flow. Enabling them can change cells and routing. The 25 ns clock target and electrical limits were not relaxed in the inspected configuration change. A fresh physical run is required to evaluate whether these steps resolve the reported slew, capacitance and fanout violations; the old implementation's timing/geometry cannot be relabeled as the repaired result.

Proceed to full GDS only after the independent static review and the actual base/negative replay pass. R6 still requires the repaired source-bound run, all electrical/timing results, final power audit, KLayout DRC, LVS, gate-level results and synchronizer review. Preserve the initial failed reports and the diagnostic replay separately from final acceptance evidence.

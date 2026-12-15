# Review of bounded SRAM power-audit correction

Initial decision: **accepted for diagnostic replay, pending actual runtime results.** The initial static review did not find a blocking defect. Runtime subsequently exposed an OpenDB API misuse; the initial implementation is **not accepted for production flow**. This is not a power-grid pass or permission to treat the earlier failed GDS run as successful.

## Runtime finding PHYREV-003 — closed for the original checkpoint

Diagnostic replay `48045849920` reported 17 original obstruction rectangles
replaced by 34 pieces, but then reproduced the same 34 PSM instance-short markers.
The base mode failed; negative controls did not execute. The reviewer independently
confirmed the physical specialist's diagnosis in pinned OpenROAD commit
`c4d317e4fa2398b9880920a1411c20258a2175a9`:
[dbBox.cpp](https://github.com/The-OpenROAD-Project/OpenROAD/blob/c4d317e4fa2398b9880920a1411c20258a2175a9/src/odb/src/db/dbBox.cpp#L1055)
implements `dbBox::destroy` as a no-op for `dbBoxOwner::MASTER`. The original
rectangles therefore remain. The PSM obstruction union contains them regardless
of the newly added pieces. Its per-master obstruction cache is local to the short
check, not an explanation requiring a broader geometry exception.

The Tcl rectangle subtraction and independent GDS empty-region certificate remain
valid. Their arithmetic success did not prove that the database mutation occurred.
The runtime failure must remain archived; the prior static acceptance cannot be
represented as proof of a working correction. Owner: physical implementation.

A temporary, audit-only LEF/master copy with the same certified subtraction
boundaries had the following acceptance criteria.

- Original GDS/LEF fingerprints and the complete copied non-OBS content match.
  Only master identity and the certified Metal4 OBS subtraction may differ.
- Runtime checks verify the clone's actual obstruction geometry, absence of the
  original overlapping rectangles and preservation outside the approved windows.
- Every pin's name, direction, signal type and complete geometry match the original;
  every instance terminal retains its net, transform, placement and bounding box.
- Both macro swaps return success, using fresh enumeration after the swap. No
  unsupported-object failure, missing pin or protection flag is silently bypassed.
- Original route geometry and source files remain unchanged. No modified ODB/GDS
  becomes an implementation artifact. The cloned state serves only connectivity
  diagnostics, not timing or routing qualification.
- The actual runtime base and both negative controls pass their existing acceptance
  conditions. Correction counts alone are insufficient.

Independent source inspection of
[dbInst.cpp](https://github.com/The-OpenROAD-Project/OpenROAD/blob/c4d317e4fa2398b9880920a1411c20258a2175a9/src/odb/src/db/dbInst.cpp#L1135)
shows `swapMaster` checks terminal names/counts, not geometric equivalence. It
retains instance-terminal objects while remapping master-terminal indices,
recomputes the instance box, clears preferred pin-access metadata, and invalidates
existing terminal iterators. It can fail for hierarchy or protected instances.
Therefore these invariants need explicit checks; the API name is not evidence
that they hold. No replacement implementation or runtime pass is approved by
this investigation alone.

### Replacement source review

The source review approved the clone implementation for diagnostic replay. It
left PHYREV-003 open until actual OpenDB execution and the two negative controls.
The implementation computes an expected all-layer obstruction list from
the original database, compares the loaded clone against that list, compares
complete pin port groups/shapes/types, checks successful swaps and all instance
terminal net mappings, and compares full before/after DEF serialization after
normalizing exactly two component master names. These temporary DEF identity
files are deleted after a successful comparison; they are never production
implementation outputs. Original GDS/LEF hashes are checked again afterward.

The reviewer executed the actual Tcl LEF-rewrite section with Tcl 8.6.15 on the
pinned source LEF. Independent Python rectangle subtraction agreed with every
resulting OBS rectangle on every layer: 1,601 original rectangles became 1,618,
with exactly 17 originals changed. Every non-OBS source line was identical after
normalizing the two master identifiers and removing two added provenance-comment
lines. This check covers source transformation, not `read_lef`, `swapMaster` or
PSM execution. The source Tcl SHA256 was
`831427d02a0af5e77897e11cec163148ab1229e0d7a5ce749ed7dbbe415ee458`;
the generated audit LEF SHA256 was
`22c199c4405c205434c0bfbcdf23a6b54eede6e4d63f76d38335acb55090c156`.

The following sections preserve the initial subtraction/replay review. Its
geometry bounds and acceptance predicates remain applicable, while the original
in-place `dbBox::destroy` implementation is superseded by the clone approach.

### Independent replay closure, 2026-12-16

Replay `49663841457` closes PHYREV-003 on the routed checkpoint from run
`48033322639`. I checked the archived Tcl digests against the Git blobs at replay
commit `51cf5629d14dc7468be2ac766de237920b4cd293` and integrated-flow commit
`3e5de5490ab4511d91e5e3317165b45a7bd46562`. The scripts match byte for byte.
OpenROAD 26Q4 ran in the LibreLane image with digest
`sha256:84a34324e875d3ded7d0009a0e60b81fc50cf1bfa471b37aee256f47fac530aa`.
The input ODB SHA-256 before and after the probes was
`bac58587089403408073b2e24e0f8b50781c5b4605c937ef174bc0bea7569b19`.
[Replay evidence](../../evidence/checkpoint/README.md)

The base audit exited 0. After copying the two original clock classifications
to the temporary clone, all 189 master pin records matched. The two macro swaps
preserved terminal bindings and transforms, and the full DEF matched after
normalizing the two temporary master names. The clone matched the bounded
obstruction subtraction. OpenROAD found every shape connected on VPWR and VGND.
The same audit exited 1 on the injected 0.2 µm × 0.2 µm VPWR-to-VGND Metal4 short
and exited 1 on the displaced macro. It reported the short at the injection
coordinates and identified the displaced macro's open VDD and VDDARRAY terminals.
The synchronizer diagnostic found all 12 expected chains in the original ODB.
[Base log](../../evidence/checkpoint/49663841457/base/audit.log)
[Short log](../../evidence/checkpoint/49663841457/short/audit.log)
[Disconnection log](../../evidence/checkpoint/49663841457/disconnect/audit.log)

The stock `OpenROAD.IRDropReport` repeated the same 34 obstruction overlap
diagnostics in run `49601805534`. The corrected audit takes that optional report's
slot after post-route STA and emits no implementation views. This qualifies
supply connectivity. A numerical voltage-drop estimate still requires a
characterized load and power source model. Production macro views and the
official precheck deck remain intact. Fresh timing, electrical, LVS, KLayout
precheck and gate-level acceptance remain open on the new layout.
[Integrated build](https://github.com/harkiret01/protocol-lab-asic/actions/runs/49664578829)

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

The pinned runtime exercised the replacement master and injected probe geometry
as recorded in the independent closure above. Apply the same audit to the output
of the fresh physical build to qualify its supply connectivity.

## Physical rebuild implications

`RUN_POST_GRT_DESIGN_REPAIR` and `RUN_POST_GRT_RESIZER_TIMING` are real, default-disabled optimization steps in the pinned LibreLane Classic flow. Enabling them can change cells and routing. The 25 ns clock target and electrical limits were not relaxed in the inspected configuration change. A fresh physical run is required to evaluate whether these steps resolve the reported slew, capacitance and fanout violations; the old implementation's timing/geometry cannot be relabeled as the repaired result.

The independent review and actual replay cleared the repaired configuration for
the full GDS run. R6 still requires source-bound electrical and timing results,
the final power audit, KLayout DRC, LVS, gate simulation and synchronizer review
on the fresh route.

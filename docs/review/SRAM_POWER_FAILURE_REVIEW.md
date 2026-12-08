# Independent diagnosis of the SRAM power-audit failure

Candidate GDS run: `48033322639`. Outcome remains failed; no physical gate is closed by this diagnosis.

**Finding:** the 34 reported VPWR-to-SRAM-instance “shorts” are conservative LEF-obstruction intersections, not overlaps with actual Metal4 conductor in the pinned SRAM GDS. The reviewer independently checked every reported region against the flattened macro geometry. This conclusion applies to these 34 reports; it is not a clean whole-chip power-grid result.

## What failed

`57-project-auditsrampower/project-auditsrampower.log` records correct net assignments for VDD!, VDDARRAY! and VSS! on both macros. `check_power_grid` then emits 34 PSM-0043 instance-shape reports on VPWR and raises PSM-0069. The audit's first supply failure aborts its Tcl loop, so **VGND was not checked by that run**. Correct terminal names alone never established physical connectivity.

The checker read the exact stage-54 database whose SHA-256 is `bac58587089403408073b2e24e0f8b50781c5b4605c937ef174bc0bea7569b19`. The independently downloaded stage-53 post-fill ODB has identical bytes. Its DEF can therefore be used to confirm placement without guessing that nearby stages are equivalent.

## Exact checker semantics

In pinned OpenROAD commit `c4d317e4fa2398b9880920a1411c20258a2175a9`, `IRSolver::getMasterObstructions` unions the LEF master obstructions, clips them to the macro boundary, and subtracts pin geometry expanded by one database unit. `findShorts` intersects the remaining obstruction polygons with the power grid and creates `IRShortInst`. That report type describes its source as an **instance**, as seen in the failed log. It does not load the macro GDS to distinguish a conservative obstruction from actual metal.

Separate code paths report other-net and terminal shorts; those are not what these 34 records describe. The reviewer inspected the pinned [solver source](https://github.com/The-OpenROAD-Project/OpenROAD/blob/c4d317e4fa2398b9880920a1411c20258a2175a9/src/psm/src/ir_solver.cpp) and [short-report classes](https://github.com/The-OpenROAD-Project/OpenROAD/blob/c4d317e4fa2398b9880920a1411c20258a2175a9/src/psm/src/ir_short.cpp). Their local source hashes are retained in the adjacent JSON.

## Independent geometry checks

The actual macro GDS hash matches the pinned PDK view: `e77a4d177e02541fe6c58351008455f9a05a715b504f8e318599f3d41bf5f959`. The reviewer used gdstk 1.0.2 to flatten the 135-cell hierarchy and inspect its 3,943 Metal4 drawing polygons. Metal4 is GDS layer/datatype 50/0 in the [IHP layer table](https://ihp-open-pdk-docs.readthedocs.io/en/latest/layout_rules/02_layer_table.html). The macro contains only Metal4 drawing and pin-annotation datatypes, with no additional Metal4 paths or mask/filler datatype hidden from this check.

The post-fill DEF confirms both SRAM instances are FS, with bounding-box origins (3.36, 3.78) µm and (452.96, 3.78) µm. Macro height is 118.78 µm. Thus the inverse placement transform is `local_x = global_x - origin_x` and `local_y = 122.56 - global_y`.

All 34 reported global rectangles at y = 77.355–83.475 µm map to the same macro-local band, y = 39.085–45.205 µm. That band appears explicitly in the supplied Metal4 LEF OBS. For the first report, local x = 4.26–7.07 µm. Actual VDD metal ends at local y = 38.825 µm and actual VDDARRAY metal begins at y = 45.465 µm; both intended supply terminals map to VPWR. The LEF's conservative horizontal obstruction spans the empty gap between them.

For **each of the 34 reported rectangles**, the reviewer measured:

- Zero intersection area with actual Metal4 drawing polygons.
- Zero intersection area after expanding the rectangle by 0.21 µm in all directions.
- Zero overlap with Via3 drawing geometry.
- A detected 1 µm² intersection when a synthetic Metal4 square was introduced into the comparison geometry as a positive control. This did not modify the source GDS or design.

The actual DEF contains the corresponding full-height VPWR stripe; for example, the first is Metal4 width 2.81 µm at x = 9.025 µm, extending through the macro. Therefore the calculation explains the checker/grid intersection at the real placed location, not a hypothetical placement. `SRAM_POWER_FAILURE_GEOMETRY.json` retains all 34 local/global regions, measured areas, precision and input hashes.

## Required remedy and remaining acceptance

The evidence supports a **narrow correction of the audit's abstract obstruction model**, provided the implementation is separately reviewed. It does not support disabling `check_power_grid`, removing all SRAM obstructions, or ignoring all PSM-0043 messages.

An acceptable implementation should bind itself to the inspected macro GDS/LEF hashes, verify that every region it proposes to remove is actually empty with the stated margin, and change only those abstract OBS regions in a separate audit copy. It must preserve all pin, route, supply and actual GDS geometry and record the original ODB hash. Run the corrected connectivity analysis in a fresh solver/database context so cached failure state cannot contaminate the result. Any unmatched region, different macro, unexpected short type or missing terminal must remain fatal.

Both VPWR and VGND must then pass their full connectivity checks. An injected real short and an injected disconnection should still fail, demonstrating that the correction does not turn the audit into unconditional acceptance. The unchanged final GDS still needs the required KLayout DRC and LVS, and any independent electrical/timing violations remain separate blockers.

No production geometry, checker code or review gate was modified by this independent diagnosis. The failed run and original reports must remain preserved even if a later audit-model correction and rerun pass.

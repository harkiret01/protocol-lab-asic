# SRAM physical checks and inherited exceptions

All physical results for this SRAM candidate are pending until a source-bound
official run completes. The earlier flip-flop GDS run cannot close these gates.

| Setting | Why this candidate inherits it | Required replacement evidence |
|---|---|---|
| `ERROR_ON_PDN_VIOLATIONS=0` | `GeneratePDN` checks the macro before `Project.ExtendPowerStripes` adds its connections. Its stored warning count is therefore an intermediate result. | `Project.AuditSramPower` runs after `OpenROAD.STAPostPNR`, using the routed ODB. It requires two actual SRAMs and correct net assignment for all three supply terminals, then runs fatal OpenROAD `check_power_grid` on VPWR and VGND. Neither `-floorplanning` nor `-dont_require_terminals` is used. Preserve its log and connectivity reports. |
| `RUN_MAGIC_DRC=0` | The upstream IHP SRAM example identifies Magic-deck errors inside the supplied macro. No macro GDS is modified. | The separate pinned Tiny Tapeout `precheck` job must run and pass its full KLayout DRC on the submitted GDS. A successful `gds` job alone does not pass this gate. Preserve the actual DRC report and GDS hash. |
| `ERROR_ON_ILLEGAL_OVERLAPS=0` | The LEF abstract marks macro Metal4 obstruction where the actual-GDS supply extension is permitted. The abstract-overlap checker is insufficient to distinguish this case. | Real GDS KLayout DRC must pass, and `Netgen.LVS` / `Checker.LVS` must remain enabled and pass. Review any remaining extraction warnings. |

`odb_stripes.py` and `pdn_cfg.tcl` retain upstream behavior. The plugin adds a
separate final audit; it does not turn its failure into a warning or rewrite
the intermediate metric to zero. No sign-off pass is inferred from a configuration
setting. A failed final audit must be repaired or explicitly investigated with
independent physical evidence; silently disabling it is not a remedy.

Failure semantics were checked against the exact OpenROAD release selected by
LibreLane 3.1.0.dev8: its `nix/openroad.nix` selects 26Q4, resolving to
`c4d317e4fa2398b9880920a1411c20258a2175a9`. `pdnsim.tcl` calls the SWIG
`check_connectivity_cmd`; `PDNSim::checkConnectivity` calls
`logger_->error(PSM,69)` on a disconnected grid. `Logger::error` is declared
`noreturn` and throws `std::runtime_error`, so the Tcl call fails and the
unhandled failure stops this audit. The boolean return cannot silently turn
a disconnected grid into success under this pin. The actual CI tool version
must still be compared with the declared release.

The first routed candidate did exercise this fatal path: run `48033322639`
stopped at 34 VPWR overlaps with the macro's conservative LEF obstructions.
Independent comparison with the exact macro GDS found no Metal4 drawing in any
reported region or its 0.21 micrometer expansion, and no Via3 area in the
reported regions.
See `docs/review/SRAM_POWER_FAILURE_GEOMETRY.json` and the source-bound failure
record in `physical/diagnosis_48033322639.md`.

The revised audit makes a bounded correction to its process-local copy of the
master obstructions. It requires the exact reviewed GDS and LEF hashes, macro
identity/dimensions and database units, then subtracts only 17 unique proven-empty
regions, expanded by 0.001 micrometer. Rectangle subtraction was independently
checked against a polygon boolean engine with zero difference area. It changes
no pin, signal route, supply conductor, placement, source LEF or source GDS.
The audit step exports no ODB, so routing and final GDS retain the original
abstract and physical views. Both complete `check_power_grid` commands remain
fatal and retain all terminal and net-to-net checks.

Before trusting this correction, the `power-audit-replay` workflow must pass on
the exact failed-run audit input. It runs the corrected check on both supplies,
then requires solver failures in fresh process-local copies with (1) real VGND
metal shorted to VPWR inside a corrected region and (2) a real SRAM moved off its
supply stripes with the terminal/net assignments intact. It preserves the
specific error classes, original ODB hash before/after and tool image digest.
This replay remains diagnostic evidence; the subsequent physical candidate
also enables post-global-route design and timing repair for measured slew and
capacitance violations, and still requires full GDS DRC/LVS and timing closure.

The audit checks connectivity, not voltage drop, current density or silicon
reliability. Such claims require characterized loading and a valid power-source
model. Macro output timing still requires all relevant corners and constraints;
report setup and hold separately. Inspect unconstrained paths and test the
same routed artifact with the actual macro functional model in gate-level CI.

The audit occupies the stock `OpenROAD.IRDropReport` slot after post-route STA.
The stock report applies the same fatal overlap check using the untreated
obstruction model. Run `49601805534` reached that step and reproduced all 34
false overlaps. Substituting the connectivity audit avoids repeating that model
error. The flow produces a checked supply-connectivity result. Quantitative
voltage drop remains unqualified. The independent GDS precheck, LVS and timing
checks still use the original implementation views.

The repair experiment uses Andrew's 200 µm wire-length setting after global
placement and again after global routing. Both settings request buffer
insertion. The clock period and sign-off electrical limits keep their original
values. Run `49601805534` had positive worst setup and hold slack but still
reported 74 slew and eight capacitance violations with a zero post-route wire
length setting. The new route must establish the impact of buffering.

Record the actual library pairing for each timing scenario. The supplied SRAM
fast view is characterized at 1.32 V, -55 C, whereas the standard-cell fast
scenario is named `nom_fast_1p32V_m40C`. The official SRAM example pairs these
available views through its `*_fast_*` mapping, as this candidate does. That
configured mixed-library scenario must not be described as a uniform -40 C
characterization or as proof over an arbitrary temperature range. Keep both
library names and the resolved corner list in the acceptance record; do not
rename or interpolate the supplied characterization to hide this difference.

References: the [pinned official SRAM example](https://github.com/TinyTapeout/ttihp-cmos5l-sram-example/tree/15ac9bc8560384d1ca7b24e5df0b7b82357d98db),
[OpenROAD power-grid command documentation](https://openroad.readthedocs.io/en/latest/main/openroad/psm/README.html),
and [LibreLane 3.1.0.dev8 classic flow](https://github.com/librelane/librelane/blob/3.1.0.dev8/librelane/flows/classic.py).

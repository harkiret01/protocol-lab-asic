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

The audit checks connectivity, not voltage drop, current density or silicon
reliability. Such claims require characterized loading and a valid power-source
model. Macro output timing still requires all relevant corners and constraints;
report setup and hold separately. Inspect unconstrained paths and test the
same routed artifact with the actual macro functional model in gate-level CI.

References: the [pinned official SRAM example](https://github.com/TinyTapeout/ttihp-cmos5l-sram-example/tree/15ac9bc8560384d1ca7b24e5df0b7b82357d98db),
[OpenROAD power-grid command documentation](https://openroad.readthedocs.io/en/latest/main/openroad/psm/README.html),
and [LibreLane 3.1.0.dev8 classic flow](https://github.com/librelane/librelane/blob/3.1.0.dev8/librelane/flows/classic.py).

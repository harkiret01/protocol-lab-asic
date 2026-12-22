# Physical sign-off checks

The checker uses the post-route STA summary tables, the final `route__drc_errors`
metric consumed by Checker.TRDRC, and the last OpenROAD.CheckAntennas step's
ANT-0002 net count. Earlier antenna checks and per-iteration DRC counts can
differ from the final results. The three supplied backups contain no
Netgen.LVS report or metrics, so the LVS check emits MISSING.
Run `python3 physical/check_signoff.py /path/to/runs/wokwi` with the downloaded
`power-connectivity.json` placed directly in that run directory when available.

LibreLane [3.1.0.dev8 pins OpenROAD 26Q4](https://github.com/librelane/librelane/blob/3.1.0.dev8/nix/openroad.nix#L43-L49),
which resolves to OpenROAD `c4d317e4fa2398b9880920a1411c20258a2175a9`.
The [PSM Tcl binding](https://github.com/The-OpenROAD-Project/OpenROAD/blob/c4d317e4fa2398b9880920a1411c20258a2175a9/src/psm/src/pdnsim.tcl#L4-L32)
exposes `check_power_grid -net ... -error_file ...`.
[PDNSim::checkConnectivity](https://github.com/The-OpenROAD-Project/OpenROAD/blob/c4d317e4fa2398b9880920a1411c20258a2175a9/src/psm/src/pdnsim.cpp#L117-L141)
writes the error file before emitting PSM-0040 or throwing PSM-0069.
The solver checks [terminals, opens and shorts](https://github.com/The-OpenROAD-Project/OpenROAD/blob/c4d317e4fa2398b9880920a1411c20258a2175a9/src/psm/src/ir_solver.cpp#L132-L161).
Use the default terminal requirement and enable
[disconnected-node logging](https://github.com/The-OpenROAD-Project/OpenROAD/blob/c4d317e4fa2398b9880920a1411c20258a2175a9/src/psm/src/ir_solver.cpp#L277-L309)
to expose an open even if PSM finds no corresponding shape to print.
The per-net [OpenDB marker count](https://github.com/The-OpenROAD-Project/OpenROAD/blob/c4d317e4fa2398b9880920a1411c20258a2175a9/src/odb/src/db/dbMarkerCategory.cpp#L360-L369)
includes child categories, so the verdict rejects a count that disagrees with
the parsed log. It also rejects PSM-0044, which reports [an incomplete short scan](https://github.com/The-OpenROAD-Project/OpenROAD/blob/c4d317e4fa2398b9880920a1411c20258a2175a9/src/psm/src/ir_solver.cpp#L515-L541).

The allowed marker matches the exact [PSM-0043 format](https://github.com/The-OpenROAD-Project/OpenROAD/blob/c4d317e4fa2398b9880920a1411c20258a2175a9/src/psm/src/ir_short.cpp#L20-L34)
and the [instance-obstruction description](https://github.com/The-OpenROAD-Project/OpenROAD/blob/c4d317e4fa2398b9880920a1411c20258a2175a9/src/psm/src/ir_short.cpp#L87-L97).
The exception applies only to either named SRAM on Metal4 within die y
77.355–83.475 µm. A caught PSM-0069 alone is insufficient because a net
with no grid nodes can return the same failure.

Run `python3 physical/tests/power_connectivity/test_verdict.py` to exercise the
verdict CLI. The 34 VPWR short warnings and terminal error in the fixture are
from run `49630313817`, source `1427356`, LibreLane rc1, step
`59-openroad-irdropreport/openroad-irdropreport.log`. The fixture harness supplies
the explicit count and a synthetic VGND result. Its controls add disconnections
and shorts beyond the exception and simulate missing or incomplete evidence.
Neither the fixture nor a failed-run checkpoint establishes connectivity for a
finished GDS.

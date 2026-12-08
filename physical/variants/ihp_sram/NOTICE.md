The PDN plugin, ODB stripe extension and PDN Tcl configuration originate
from TinyTapeout/ttihp-cmos5l-sram-example at
15ac9bc8560384d1ca7b24e5df0b7b82357d98db, licensed Apache-2.0.
Upstream: https://github.com/TinyTapeout/ttihp-cmos5l-sram-example

The stripe algorithm credits Ken Pettit and
https://github.com/kdp1965/ihp-um-janestreet-prism.
The Tcl configuration credits LibreLane Contributors (2025) and Efabless
Corporation (2020–2022). Source notices are preserved in each file.
The accompanying LICENSE.upstream is the upstream Apache-2.0 license.

Our configuration changes the SRAM model to 256×32, places two instances,
sets the PL_USE_IHP_SRAM synthesis define and uses current PDN variable names.
No PDK LEF, GDS, Liberty or simulation model is edited or replaced.
Our plugin additionally registers Project.AuditSramPower, which independently
checks routed power-pin net assignment and OpenROAD power-grid connectivity.
The ODB stripe algorithm and PDN Tcl configuration are otherwise unmodified.

# SPDX-License-Identifier: Apache-2.0
# Independent check after placement, CTS, routing, fill and parasitic extraction.
# Uses the final OpenDB, not the earlier pdngen warning count.
source $::env(SCRIPTS_DIR)/openroad/common/io.tcl
read_current_odb
source [file join [file dirname [info script]] audit_power_core.tcl]
lassign [pl_macro_view_paths $::env(MACROS)] gds lef
pl_run_sram_power_audit $gds $lef $::env(STEP_DIR)

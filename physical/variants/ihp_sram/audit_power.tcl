# SPDX-License-Identifier: Apache-2.0
# Independent check after placement, CTS, routing, fill and parasitic extraction.
# Uses the final OpenDB, not the earlier pdngen warning count.
source $::env(SCRIPTS_DIR)/openroad/common/io.tcl
read_current_odb

puts "%OL_CREATE_REPORT sram_power_connections.rpt"
set block [ord::get_db_block]
set count 0
foreach inst [$block getInsts] {
    set master [$inst getMaster]
    if {[$master getName] != "RM_IHPSG13_1P_256x32_c2_bm_bist"} {continue}
    incr count
    foreach {pin expected} {VDD! VPWR VDDARRAY! VPWR VSS! VGND} {
        set terminal [$inst findITerm $pin]
        if {$terminal == "NULL"} {error "Missing SRAM power pin: [$inst getName]/$pin"}
        set net [$terminal getNet]
        if {$net == "NULL"} {error "Unconnected SRAM power pin: [$inst getName]/$pin"}
        if {[$net getName] != $expected} {
            error "Wrong SRAM supply net: [$inst getName]/$pin is [$net getName], expected $expected"
        }
        puts "[$inst getName]/$pin -> [$net getName]"
    }
}
if {$count != 2} {error "Expected two SRAM instances, found $count"}
puts "%OL_END_REPORT"

foreach net {VPWR VGND} {
    # Do not use -floorplanning or -dont_require_terminals at this final stage.
    # Errors remain fatal regardless of ERROR_ON_PDN_VIOLATIONS.
    check_power_grid -net $net -error_file $::env(STEP_DIR)/$net-connectivity.rpt
}
puts "SRAM_FINAL_POWER_AUDIT_PASS macros=$count nets=VPWR,VGND"

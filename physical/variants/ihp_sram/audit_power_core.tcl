source [file join [file dirname [info script]] audit_obstruction_windows.tcl]

proc pl_macro_view_paths {macro_dict} {
    set macro_view [dict get $macro_dict RM_IHPSG13_1P_256x32_c2_bm_bist]
    set gds [dict get $macro_view gds]
    set lef [dict get $macro_view lef]
    if {[llength $gds] != 1 || [llength $lef] != 1} {error "Expected one exact GDS/LEF view"}
    return [list [lindex $gds 0] [lindex $lef 0]]
}

proc pl_run_sram_power_audit {gds lef report_dir} {
    puts "%OL_CREATE_REPORT sram_power_connections.rpt"
    set block [ord::get_db_block]
    set count 0
    set macro "NULL"
    foreach inst [$block getInsts] {
        set master [$inst getMaster]
        if {[$master getName] ne "RM_IHPSG13_1P_256x32_c2_bm_bist"} {continue}
        set macro $master
        incr count
        foreach {pin expected} {VDD! VPWR VDDARRAY! VPWR VSS! VGND} {
            set terminal [$inst findITerm $pin]
            if {$terminal eq "NULL"} {error "Missing SRAM power pin: [$inst getName]/$pin"}
            set net [$terminal getNet]
            if {$net eq "NULL"} {error "Unconnected SRAM power pin: [$inst getName]/$pin"}
            if {[$net getName] ne $expected} {
                error "Wrong SRAM supply net: [$inst getName]/$pin is [$net getName], expected $expected"
            }
            puts "[$inst getName]/$pin -> [$net getName]"
        }
    }
    if {$count != 2} {error "Expected two SRAM instances, found $count"}
    puts "%OL_END_REPORT"
    puts "%OL_CREATE_REPORT sram_obstruction_correction.rpt"
    pl_correct_empty_sram_obstructions $macro $gds $lef $report_dir
    puts "%OL_END_REPORT"
    foreach net {VPWR VGND} {
        # No floorplanning mode, no terminal skipping, no caught failures.
        check_power_grid -net $net -error_file [file join $report_dir $net-connectivity.rpt]
    }
    puts "SRAM_FINAL_POWER_AUDIT_PASS macros=$count nets=VPWR,VGND"
}

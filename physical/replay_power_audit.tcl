# Standalone diagnostic replay only; never writes an ODB or changes source views.
read_db $::env(PL_POWER_ODB)
source [file join [file dirname [info script]] variants ihp_sram audit_power_core.tcl]
set handle [open $::env(PL_ORIGINAL_ENV) r]
set original_env [read $handle]
close $handle
set found 0
foreach line [split $original_env "\n"] {
    if {[string match {set ::env(MACROS) *} $line]} {
        eval $line
        incr found
    }
}
if {$found != 1} {error "Expected exact original LibreLane MACROS serialization"}
lassign [pl_macro_view_paths $::env(MACROS)] original_gds original_lef
if {[file tail $original_gds] ne "RM_IHPSG13_1P_256x32_c2_bm_bist.gds" ||
    [file tail $original_lef] ne "RM_IHPSG13_1P_256x32_c2_bm_bist.lef"} {
    error "Original serialized macro paths did not resolve correctly"
}
puts "PRODUCTION_MACROS_SERIALIZATION_PASS gds=$original_gds lef=$original_lef"
set block [ord::get_db_block]
set mode $::env(PL_POWER_PROBE)
if {$mode eq "short"} {
    set power [$block findNet VPWR]
    set ground [$block findNet VGND]
    set cx -1
    foreach inst [$block getInsts] {
        if {[[$inst getMaster] getName] eq "RM_IHPSG13_1P_256x32_c2_bm_bist"} {
            if {[$inst getOrient] ne "MX"} {error "Unreviewed probe orientation"}
            set bbox [$inst getBBox]
            set cx [expr {[$bbox xMin]+5665}]
            set cy [expr {[$bbox yMin]+76635}]
            break
        }
    }
    if {$cx < 0} {error "No SRAM found for short negative control"}
    set stripe "NULL"
    foreach wire [$power getSWires] {
        foreach box [$wire getWires] {
            if {[$box isVia]} {continue}
            set layer [$box getTechLayer]
            if {$layer ne "NULL" && [$layer getName] eq "Metal4" &&
                [$box xMin] < $cx-100 && [$box xMax] > $cx+100 &&
                [$box yMin] < $cy-100 && [$box yMax] > $cy+100} {
                set stripe $box
                break
            }
        }
        if {$stripe ne "NULL"} {break}
    }
    if {$stripe eq "NULL"} {error "No real supply stripe found for negative control"}
    set swire [odb::dbSWire_create $ground ROUTED]
    odb::dbSBox_create $swire [$stripe getTechLayer] [expr {$cx-100}] [expr {$cy-100}] [expr {$cx+100}] [expr {$cy+100}] STRIPE
    puts "POWER_NEGATIVE_CONTROL injected_real_VPWR_VGND_metal_short_inside_corrected_OBS_window x=$cx y=$cy"
} elseif {$mode eq "disconnect"} {
    set moved 0
    foreach inst [$block getInsts] {
        if {[[$inst getMaster] getName] eq "RM_IHPSG13_1P_256x32_c2_bm_bist"} {
            # The original macro is FIXED. Temporarily unlock just the
            # diagnostic instance, then restore its original placement status.
            set status [$inst getPlacementStatus]
            $inst setPlacementStatus PLACED
            $inst setLocation 10000000 10000000
            $inst setPlacementStatus $status
            set moved_bbox [$inst getBBox]
            if {[$moved_bbox xMin] != 10000000 || [$moved_bbox yMin] != 10000000 ||
                [$inst getPlacementStatus] ne $status} {
                error "Disconnected macro probe did not move the macro as intended"
            }
            set moved 1
            break
        }
    }
    if {!$moved} {error "No SRAM found for unpowered-macro negative control"}
    puts "POWER_NEGATIVE_CONTROL moved_macro_off_all_actual_supply_stripes"
} elseif {$mode ne "base"} {
    error "Unknown power diagnostic mode: $mode"
}
file mkdir $::env(PL_POWER_OUTPUT)
pl_run_sram_power_audit $::env(PL_SRAM_GDS) $::env(PL_SRAM_LEF) $::env(PL_POWER_OUTPUT)

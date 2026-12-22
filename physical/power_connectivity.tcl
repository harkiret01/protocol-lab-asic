# Run with LibreLane 3.1.0.dev8 OpenROAD. The ODB is opened read-only.
set output $::env(PL_POWER_OUTPUT)
file mkdir $output
read_db $::env(PL_POWER_ODB)
set block [ord::get_db_block]
# Report disconnected nodes even when PSM cannot map them back to a shape.
set_debug_level PSM reportnodes 1

foreach net {VPWR VGND} {
    set log [file join $output $net.log]
    set markers [file join $output $net-markers.rpt]
    utl::redirectFileBegin $log
    set status [catch {check_power_grid -net $net -error_file $markers} message]
    utl::redirectFileEnd

    set handle [open $log a]
    if {$status == 0 || ($status == 1 && $message eq "PSM-0069")} {
        # IRSolver::check replaces the old category for this net. A missing
        # category has zero markers, including when the grid has no nodes.
        set count 0
        set psm [$block findMarkerCategory PSM]
        if {$psm ne "NULL"} {
            set category [$psm findMarkerCategory $net]
            if {$category ne "NULL"} {
                set count [$category getMarkerCount]
            }
        }
        puts $handle "PSM marker count for ${net}: $count"
        # PSM prints coordinates to 0.001 um. Finer DB units could conceal
        # a marker protruding beyond the reviewed interval after rounding.
        if {$count > 0 && [$block getDbUnitsPerMicron] != 1000} {
            puts $handle "Power connectivity Tcl error: unreviewed DB units for marker geometry"
        }
        # A failing check with no markers can mean the net had no grid nodes.
        if {$status != 0 && $count == 0} {
            puts $handle "Power connectivity Tcl error: $message with no markers"
        }
    } else {
        puts $handle "Power connectivity Tcl error: $message"
    }
    close $handle
}

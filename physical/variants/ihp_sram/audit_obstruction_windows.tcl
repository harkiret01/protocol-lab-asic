# Audit-only correction for proven-empty regions in a specific SRAM abstract.
# No pin, net, route, GDS or production LEF is modified. The audit step has
# outputs=[] and does not export its in-memory database.
# Geometry evidence: docs/review/SRAM_POWER_FAILURE_GEOMETRY.json.
# Every original region and a 0.21um expansion contains zero M4 drawing area.
# This correction expands by only 0.001um to avoid coincident OBS boundaries.

proc pl_sha256 {path} {
    if {![file isfile $path]} {error "Missing pinned SRAM view: $path"}
    return [lindex [exec sha256sum -- $path] 0]
}

proc pl_rect_minus {rect cut} {
    lassign $rect x0 y0 x1 y1
    lassign $cut a0 b0 a1 b1
    set ix0 [expr {max($x0,$a0)}]
    set iy0 [expr {max($y0,$b0)}]
    set ix1 [expr {min($x1,$a1)}]
    set iy1 [expr {min($y1,$b1)}]
    if {$ix0 >= $ix1 || $iy0 >= $iy1} {return [list $rect]}
    set out {}
    if {$x0 < $ix0} {lappend out [list $x0 $y0 $ix0 $y1]}
    if {$ix1 < $x1} {lappend out [list $ix1 $y0 $x1 $y1]}
    if {$y0 < $iy0} {lappend out [list $ix0 $y0 $ix1 $iy0]}
    if {$iy1 < $y1} {lappend out [list $ix0 $iy1 $ix1 $y1]}
    return $out
}

proc pl_correct_empty_sram_obstructions {master gds lef} {
    set expected_gds e77a4d177e02541fe6c58351008455f9a05a715b504f8e318599f3d41bf5f959
    set expected_lef 2f1e886f5c363d743da550c5d255b9f31dd62569dda1405a64e2c90b2278127f
    if {[pl_sha256 $gds] ne $expected_gds || [pl_sha256 $lef] ne $expected_lef} {
        error "SRAM views differ from the independently reviewed empty-region geometry"
    }
    set block [ord::get_db_block]
    set dbu [$block getDbUnitsPerMicron]
    if {$dbu != 1000} {error "Unreviewed database unit scale for SRAM OBS correction: $dbu"}
    if {[$master getName] ne "RM_IHPSG13_1P_256x32_c2_bm_bist" ||
        [$master getWidth] != 416640 || [$master getHeight] != 118780} {
        error "SRAM master identity/geometry does not match the reviewed macro"
    }
    if {[llength [$master getPolygonObstructions]] != 0} {
        error "Unexpected polygon obstruction representation in reviewed SRAM"
    }
    set windows {}
    foreach {x0 x1} {
        4260 7070 26740 29550 49220 52030 71700 74510
        94180 96990 116660 119470 139140 141950 161620 164430
        240970 243780 252210 255020 274690 277500 297170 299980
        319650 322460 342130 344940 364610 367420 387090 389900
        409570 412380
    } {
        lappend windows [list [expr {$x0-1}] 39084 [expr {$x1+1}] 45206]
    }
    set changed 0
    set pieces_created 0
    foreach box [$master getObstructions false] {
        if {[$box isVia]} {continue}
        set layer [$box getTechLayer]
        if {$layer eq "NULL" || [$layer getName] ne "Metal4"} {continue}
        set original [list [$box xMin] [$box yMin] [$box xMax] [$box yMax]]
        set pieces [list $original]
        foreach window $windows {
            set next {}
            foreach piece $pieces {lappend next {*}[pl_rect_minus $piece $window]}
            set pieces $next
        }
        if {$pieces eq [list $original]} {continue}
        odb::dbBox_destroy $box
        incr changed
        foreach piece $pieces {
            set created [odb::dbBox_create $master $layer {*}$piece]
            if {$created eq "NULL"} {error "Failed to preserve a remaining SRAM obstruction rectangle"}
            incr pieces_created
        }
    }
    if {$changed != 17} {error "Expected 17 reviewed SRAM obstruction rectangles, changed $changed"}
    puts "SRAM_OBS_AUDIT_COPY_CORRECTION master=[$master getName] windows=17 original_rectangles=$changed preserved_pieces=$pieces_created"
    puts "SRAM_OBS_PINNED_VIEWS gds_sha256=$expected_gds lef_sha256=$expected_lef"
}

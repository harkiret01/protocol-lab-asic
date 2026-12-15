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

proc pl_box_record {box} {
    if {[$box isVia]} {error "Unexpected via representation in reviewed SRAM abstract"}
    return [list [[$box getTechLayer] getName] [$box xMin] [$box yMin] [$box xMax] [$box yMax] [$box getMinSpacing] [$box getDesignRuleWidth] [$box getLayerMask]]
}

proc pl_master_pins {master} {
    set result {}
    foreach terminal [$master getMTerms] {
        set ports {}
        foreach port [$terminal getMPins] {
            if {[llength [$port getPolygonGeometry]]} {error "Unexpected SRAM pin polygon representation"}
            set shapes {}
            foreach box [$port getGeometry false] {lappend shapes [pl_box_record $box]}
            lappend ports [lsort $shapes]
        }
        lappend result [list [$terminal getName] [$terminal getIoType] [$terminal getSigType] [lsort $ports]]
    }
    return [lsort $result]
}

proc pl_instance_identity {inst} {
    set box [$inst getBBox]
    set pins {}
    foreach terminal [$inst getITerms] {
        set net [$terminal getNet]
        set net_name "NULL"
        if {$net ne "NULL"} {set net_name [$net getName]}
        lappend pins [list [[$terminal getMTerm] getName] $net_name]
    }
    return [list [$inst getName] [$inst getOrient] [$inst getPlacementStatus] [$box xMin] [$box yMin] [$box xMax] [$box yMax] [lsort $pins]]
}

proc pl_correct_empty_sram_obstructions {master gds lef report_dir} {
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
    # dbBox::destroy is intentionally a no-op for MASTER-owned boxes in this
    # OpenDB revision. Use the supported LEF-reader/swapMaster path instead.
    # Build an independent expected geometry directly from the original ODB.
    set expected_obs {}
    set expected_pins [pl_master_pins $master]
    set changed 0
    foreach box [$master getObstructions false] {
        set record [pl_box_record $box]
        if {[lindex $record 0] ne "Metal4"} {lappend expected_obs $record; continue}
        set original [lrange $record 1 4]
        set pieces [list $original]
        foreach window $windows {
            set next {}
            foreach piece $pieces {lappend next {*}[pl_rect_minus $piece $window]}
            set pieces $next
        }
        if {$pieces ne [list $original]} {incr changed}
        foreach piece $pieces {lappend expected_obs [list Metal4 {*}$piece {*}[lrange $record 5 end]]}
    }
    if {$changed != 17} {error "Expected 17 reviewed SRAM obstruction rectangles, changed $changed"}

    file mkdir $report_dir
    set before_def [file join $report_dir audit_identity_before.def]
    set after_def [file join $report_dir audit_identity_after.def]
    if {[file exists $before_def] || [file exists $after_def]} {error "Audit identity scratch paths already exist"}
    write_def -version 5.8 $before_def

    # Preserve every source line except the isolated master name and the 17
    # reviewed Metal4 OBS rectangle records. This temporary LEF is audit evidence,
    # not a replacement for the source view used by placement/routing/streamout.
    set macro_name [$master getName]
    set clone_name ${macro_name}__PL_POWER_AUDIT_ONLY
    set handle [open $lef r]
    set source_text [read $handle]
    close $handle
    set lines [list "# Protocol Lab audit-only derived LEF: renamed master and subtracted 17 independently verified empty OBS windows." "# Original IHP LEF SHA256: $expected_lef. Never use this diagnostic view for placement, routing or GDS streamout."]
    set in_obs 0
    set layer ""
    set source_changes 0
    set names_changed 0
    foreach line [split $source_text "\n"] {
        set trimmed [string trim $line]
        if {$trimmed eq "MACRO $macro_name"} {set line "MACRO $clone_name"; incr names_changed}
        if {$trimmed eq "END $macro_name"} {set line "END $clone_name"; incr names_changed}
        if {$trimmed eq "OBS"} {set in_obs 1}
        if {$in_obs && $trimmed eq "END"} {set in_obs 0}
        if {$in_obs && [regexp {^LAYER\s+(\S+)} $trimmed -> next_layer]} {set layer $next_layer}
        if {$in_obs && $layer eq "Metal4" && [regexp {^RECT\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+;} $trimmed -> x0 y0 x1 y1]} {
            set original {}
            foreach coordinate [list $x0 $y0 $x1 $y1] {lappend original [expr {int(round(1000*$coordinate))}]}
            set pieces [list $original]
            foreach window $windows {
                set next {}
                foreach piece $pieces {lappend next {*}[pl_rect_minus $piece $window]}
                set pieces $next
            }
            if {$pieces ne [list $original]} {
                incr source_changes
                foreach piece $pieces {
                    set coords {}
                    foreach coordinate $piece {lappend coords [format %.3f [expr {$coordinate/1000.0}]]}
                    lappend lines "      RECT [join $coords { }] ;"
                }
                continue
            }
        }
        lappend lines $line
    }
    if {$names_changed != 2 || $source_changes != 17} {error "Unexpected original LEF structure for bounded audit clone"}
    file mkdir $report_dir
    set audit_lef [file join $report_dir ${clone_name}.lef]
    set handle [open $audit_lef w]
    fconfigure $handle -translation lf
    puts -nonewline $handle [join $lines "\n"]
    close $handle
    read_lef -library $audit_lef
    set clone [[ord::get_db] findMaster $clone_name]
    if {$clone eq "NULL"} {error "Audit-only SRAM master was not loaded"}
    foreach method {getWidth getHeight getType} {
        if {[$clone $method] ne [$master $method]} {error "Audit clone changed SRAM $method"}
    }
    # The library marks these two pins SIGNAL in LEF. The routed database
    # classifies them using the timing library. Preserve that classification on
    # the temporary master before comparing every pin property.
    foreach name {A_CLK A_BIST_CLK} {
        set original_terminal [$master findMTerm $name]
        set clone_terminal [$clone findMTerm $name]
        if {$original_terminal eq "NULL" || $clone_terminal eq "NULL"} {
            error "Missing SRAM clock terminal: $name"
        }
        set original_type [$original_terminal getSigType]
        if {$original_type ni {SIGNAL CLOCK} || [$clone_terminal getSigType] ne "SIGNAL"} {
            error "Unexpected SRAM clock classification for $name"
        }
        if {$original_type eq "CLOCK"} {
            $clone_terminal setSigType CLOCK
        }
        puts "SRAM_AUDIT_CLONE_CLOCK pin=$name original=$original_type restored=[$clone_terminal getSigType]"
    }
    set actual_pins [pl_master_pins $clone]
    if {[llength [$clone getPolygonObstructions]]} {error "Unexpected audit clone polygon obstructions"}
    set actual_obs {}
    foreach box [$clone getObstructions false] {lappend actual_obs [pl_box_record $box]}
    foreach {filename records} [list expected_pins.tcllist $expected_pins actual_pins.tcllist $actual_pins expected_obstructions.tcllist [lsort $expected_obs] actual_obstructions.tcllist [lsort $actual_obs]] {
        set handle [open [file join $report_dir $filename] w]
        fconfigure $handle -translation lf
        foreach record $records {puts $handle $record}
        close $handle
    }
    set pins_equal [expr {$actual_pins eq $expected_pins}]
    set obs_equal [expr {[lsort $actual_obs] eq [lsort $expected_obs]}]
    puts "SRAM_AUDIT_CLONE_COMPARISON pins_equal=$pins_equal obstructions_equal=$obs_equal original_pin_count=[llength $expected_pins] clone_pin_count=[llength $actual_pins]"
    if {!$pins_equal} {
        set shown 0
        foreach expected $expected_pins actual $actual_pins {
            if {$expected ne $actual && $shown < 5} {
                puts "SRAM_PIN_DIFFERENCE expected=[string range $expected 0 500]"
                puts "SRAM_PIN_DIFFERENCE actual=[string range $actual 0 500]"
                incr shown
            }
        }
    }
    if {!$pins_equal || !$obs_equal} {error "Audit clone pin/obstruction identity failed; full expected/actual records preserved"}

    set swapped 0
    foreach inst [$block getInsts] {
        if {[$inst getMaster] ne $master} {continue}
        set before [pl_instance_identity $inst]
        if {![$inst swapMaster $clone]} {error "Audit-only SRAM master swap failed"}
        if {[pl_instance_identity $inst] ne $before} {error "Audit-only swap changed instance transform or terminal/net assignments"}
        incr swapped
    }
    if {$swapped != 2} {error "Expected two instances of the exact original SRAM master, swapped $swapped"}
    # Check the entire serialized design, including all signal/supply routing,
    # after normalizing only the two deliberately changed component master names.
    write_def -version 5.8 $after_def
    set handle [open $before_def r]
    set before_text [read $handle]
    close $handle
    set handle [open $after_def r]
    set after_text [read $handle]
    close $handle
    if {[regexp -all -- $clone_name $after_text] != 2} {error "Unexpected audit master references in design serialization"}
    if {$before_text ne [string map [list $clone_name $macro_name] $after_text]} {
        error "Audit clone changed physical design beyond the two permitted component master names"
    }
    puts "SRAM_AUDIT_ROUTE_IDENTITY_PASS before_def_sha256=[pl_sha256 $before_def] after_def_sha256=[pl_sha256 $after_def] normalized_design=identical"
    # These files were created by this invocation only; neither is a source view.
    file delete $before_def $after_def
    if {[pl_sha256 $gds] ne $expected_gds || [pl_sha256 $lef] ne $expected_lef} {error "Original macro views changed during diagnostic correction"}
    puts "SRAM_OBS_AUDIT_COPY_CORRECTION master=$macro_name windows=17 original_rectangles=$changed cloned_instances=$swapped"
    puts "SRAM_AUDIT_MODEL_IDENTITY_PASS pins=identical all_unmodified_obstructions=identical transforms=identical iterm_nets=identical source_views=unchanged"
    puts "SRAM_AUDIT_ONLY_LEF sha256=[pl_sha256 $audit_lef] path=$audit_lef"
    puts "SRAM_OBS_PINNED_VIEWS gds_sha256=$expected_gds lef_sha256=$expected_lef"
}

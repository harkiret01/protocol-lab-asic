"""Exercise the audit against synthetic OpenDB data in the pinned real tool.

This checks Python/API compatibility and the audit's failure behavior. These
invented cells and nets provide no evidence about the project's physical layout.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import runpy

import odb
from openroad import Design, Tech


OUT = Path("evidence/physical-tools-smoke")
OUT.mkdir(parents=True, exist_ok=True)
TECH_LEF = OUT / "synthetic.lef"
TECH_LEF.write_text("""VERSION 5.8 ;
BUSBITCHARS "[]" ;
DIVIDERCHAR "/" ;
UNITS
  DATABASE MICRONS 1000 ;
END UNITS
MANUFACTURINGGRID 0.001 ;
LAYER M1
  TYPE ROUTING ;
  DIRECTION HORIZONTAL ;
  PITCH 1.0 ;
  WIDTH 0.2 ;
  SPACING 0.2 ;
END M1
END LIBRARY
""")
CHAINS = [(f"pin_meta[{i}]", f"pin_sync[{i}]") for i in range(8)]
CHAINS += [(f"host.meta[{i}]", f"host.sync[{i}]") for i in range(3)]
CHAINS += [("reset_sync[0]", "reset_sync[1]")]


def make_database(case):
    # A bare dbTech has zero DB units. Read a real LEF to initialize units,
    # just as the production database was initialized by its technology LEF.
    ord_tech = Tech()
    ord_tech.readLef(str(TECH_LEF))
    design = Design(ord_tech)
    db = design.getDb()
    tech = db.getTech()
    lib = odb.dbLib.create(db, "synthetic", tech, "/")
    chip = odb.dbChip.create(db, tech)
    block = odb.dbBlock_create(chip, "synthetic_audit_test")
    dbu = block.getDbUnitsPerMicron()
    assert dbu > 0
    block.setDefUnits(2000 if dbu != 2000 else 1000)
    assert block.getDefUnits() != dbu

    def master(name, inputs, outputs):
        result = odb.dbMaster_create(lib, name)
        result.setWidth(dbu)
        result.setHeight(dbu)
        result.setType("CORE")
        for pin in inputs:
            odb.dbMTerm.create(result, pin, "INPUT")
        for pin in outputs:
            odb.dbMTerm.create(result, pin, "OUTPUT")
        result.setFrozen()
        return result

    flop = master("sg13cmos5l_dfrbp_synthetic", ["D"], ["Q", "QN"])
    gate = master("synthetic_and2", ["A", "B"], ["Y"])
    reset_net = odb.dbNet.create(block, "gate_reset")
    for i, (first, second) in enumerate(CHAINS):
        if case == "aliases":
            second = {"host.sync[0]":"host.mosi", "host.sync[1]":"host.sclk", "host.sync[2]":"host.cs"}.get(second, second)
        src = odb.dbInst.create(block, flop, f"meta_{i}")
        dst = odb.dbInst.create(block, flop, f"sync_{i}")
        src.setLocation(0, 2 * i * dbu)
        dst.setLocation(20 * dbu, 2 * i * dbu)
        src.setPlacementStatus("PLACED")
        dst.setPlacementStatus("PLACED")
        n1 = odb.dbNet.create(block, first)
        n2 = odb.dbNet.create(block, second)
        src.findITerm("Q").connect(n1)
        if case == "same_stage" and i == 0:
            src.findITerm("QN").connect(n2)
        else:
            dst.findITerm("Q").connect(n2)
        if i == 0:
            masking = odb.dbInst.create(block, gate, "reset_mask")
            masking.setLocation(10 * dbu, 0)
            masking.setPlacementStatus("PLACED")
            after = odb.dbNet.create(block, "masked_meta")
            masking.findITerm("A").connect(n1)
            masking.findITerm("B").connect(reset_net)
            masking.findITerm("Y").connect(after)
            dst.findITerm("D").connect(after)
        else:
            dst.findITerm("D").connect(n1)
        if case == "unrelated_fanout" and i == 1:
            extra = odb.dbInst.create(block, flop, "unrelated_consumer")
            extra.findITerm("D").connect(n1)
    path = OUT / f"{case}.odb"
    odb.write_db(db, str(path))
    return path, dbu


results = []
for case, expected in [("valid", True), ("aliases", True), ("unrelated_fanout", False), ("same_stage", False)]:
    database, dbu = make_database(case)
    report_path = OUT / f"{case}.json"
    os.environ["PL_SYNC_ODB"] = str(database)
    os.environ["PL_SYNC_OUTPUT"] = str(report_path)
    status = 0
    try:
        runpy.run_path("physical/inspect_synchronizers.py", run_name="__main__")
    except SystemExit as error:
        status = error.code
    report = json.loads(report_path.read_text())
    assert report["topology_ok"] is expected, (case, report)
    assert status == (0 if expected else 1), (case, status)
    assert report["database_units_per_micron"] == dbu
    assert report["def_units"] != dbu
    assert len(report["chains"]) == 12
    if expected:
        first = report["chains"][0]
        assert first["manhattan_center_distance_um"] == 20.0
        assert first["direct_connection"] is False
        assert first["fanout_paths"][0]["path"][0]["other_input_nets"] == [{"pin": "B", "net": "gate_reset"}]
        assert all(chain["direct_connection"] for chain in report["chains"][1:])
    if case == "same_stage":
        assert "same flip-flop" in report["chains"][0]["error"]
    if case == "aliases":
        assert [chain["stage2_resolved_net"] for chain in report["chains"][8:11]] == ["host.mosi", "host.sclk", "host.cs"]
    results.append({"case": case, "expected_topology_ok": expected, "exit_code": status, "passed": True})

summary = {
    "scope": "Synthetic API and audit failure tests only; no project physical acceptance evidence",
    "passed": True,
    "cases": results,
}
(OUT / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
print("OPENROAD_AUDIT_API_SMOKE_PASS")

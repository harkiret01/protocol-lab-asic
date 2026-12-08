"""Read-only final-ODB synchronizer topology/placement audit.

Run inside the pinned OpenROAD environment:
  PL_SYNC_ODB=/path/final.odb PL_SYNC_OUTPUT=/path/sync.json \
    openroad -python -exit physical/inspect_synchronizers.py

The JSON is geometry/connectivity evidence, not an analog MTBF calculation.
Any combinational reset masking between stages is reported, not hidden.
"""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import re
import odb

source=Path(os.environ["PL_SYNC_ODB"]).resolve()
output=Path(os.environ["PL_SYNC_OUTPUT"]).resolve()
db=odb.dbDatabase.create()
odb.read_db(db,str(source))
block=db.getChip().getBlock()
dbu=block.getDbUnitsPerMicron()
def_units=block.getDefUnits()

def canonical(name):
    return name.replace("\\","").replace(" ","")

nets={canonical(net.getName()):net for net in block.getNets()}

def direction(term):
    return str(term.getMTerm().getIoType())

def driver(net):
    result=[t for t in net.getITerms() if direction(t)=="OUTPUT"]
    if len(result)!=1:
        raise ValueError(f"{net.getName()}: expected one driver, got {len(result)}")
    return result[0]

def terminal(term):
    inst=term.getInst()
    return {"instance":inst.getName(),"pin":term.getMTerm().getName(),"cell":inst.getMaster().getName()}

def center(inst):
    box=inst.getBBox()
    return [(box.xMin()+box.xMax())/(2*dbu),(box.yMin()+box.yMax())/(2*dbu)]

def is_ff(inst):
    # IHP characterized flip-flop family; delay cells (dly) are not flops.
    return re.match(r"sg13(?:cmos5l|g2)_df",inst.getMaster().getName()) is not None

def walk(net,path,seen):
    name=net.getName()
    if name in seen or len(path)>20:
        return [{"error":"loop or excessive combinational depth","net":name,"path":path}]
    seen=seen|{name}
    result=[]
    for bterm in net.getBTerms():
        result.append({"error":"synchronizer intermediate exposed at port","port":bterm.getName(),"path":path})
    loads=[t for t in net.getITerms() if direction(t)=="INPUT"]
    if not loads:result.append({"error":"no receiving cell","net":name,"path":path})
    for term in loads:
        inst=term.getInst()
        item=terminal(term)
        if is_ff(inst):
            result.append({"endpoint":item,"path":path})
            continue
        item["other_input_nets"]=[{"pin":other.getMTerm().getName(),"net":other.getNet().getName() if other.getNet() is not None else None}
                                  for other in inst.getITerms() if direction(other)=="INPUT" and other.getMTerm().getName()!=term.getMTerm().getName()]
        outputs=[t for t in inst.getITerms() if direction(t)=="OUTPUT" and t.getNet() is not None]
        if not outputs:
            result.append({"error":"non-flop endpoint with no output","endpoint":item,"path":path})
        for out in outputs:
            result.extend(walk(out.getNet(),path+[item],seen))
    return result

chains=[(f"pin_meta[{bit}]",f"pin_sync[{bit}]") for bit in range(8)]
chains += [(f"host.meta[{bit}]",f"host.sync[{bit}]") for bit in range(3)]
chains += [("reset_sync[0]","reset_sync[1]")]
# pl_host.v explicitly defines these wire aliases. Synthesis/DEF chooses the
# scalar names for the second-stage outputs; this is not a topology fallback.
second_stage_aliases={"host.sync[0]":"host.mosi", "host.sync[1]":"host.sclk", "host.sync[2]":"host.cs"}
reports=[]
for first,second in chains:
    report={"stage1_net":first,"stage2_net":second}
    try:
        src=driver(nets[first])
        candidate_names=[second]+([second_stage_aliases[second]] if second in second_stage_aliases else [])
        available=[(name,driver(nets[name])) for name in candidate_names if name in nets]
        if not available:raise KeyError(second)
        resolved,dst=available[0]
        if any(terminal(term)!=terminal(dst) for _,term in available):
            raise ValueError("second-stage net and its documented RTL alias disagree")
        report["stage2_resolved_net"]=resolved
        if not is_ff(src.getInst()) or not is_ff(dst.getInst()):
            raise ValueError("a named stage is not driven by an IHP flip-flop")
        if src.getInst().getName()==dst.getInst().getName():
            raise ValueError("stage1 and stage2 resolve to the same flip-flop")
        paths=walk(nets[first],[],set())
        expected=dst.getInst().getName()
        topology_ok=bool(paths) and all("error" not in p and p["endpoint"]["instance"]==expected and p["endpoint"]["pin"]=="D" for p in paths)
        a,b=center(src.getInst()),center(dst.getInst())
        report.update({"stage1":terminal(src),"stage2":terminal(dst),"stage1_center_um":a,"stage2_center_um":b,
                       "manhattan_center_distance_um":abs(a[0]-b[0])+abs(a[1]-b[1]),
                       "fanout_paths":paths,"topology_ok":topology_ok,
                       "direct_connection":topology_ok and all(not p["path"] for p in paths)})
    except (KeyError,ValueError) as error:
        report.update({"topology_ok":False,"error":str(error)})
    reports.append(report)

result={"schema_version":1,"odb_sha256":hashlib.sha256(source.read_bytes()).hexdigest(),
        "audit_script_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "database_units_per_micron":dbu,"def_units":def_units,
        "scope":"final ODB connectivity and cell-center distance only; not routing delay, settling-time guarantee or analog MTBF",
        "expected_chains":12,"chains":reports,"topology_ok":all(r["topology_ok"] for r in reports)}
output.parent.mkdir(parents=True,exist_ok=True)
output.write_text(json.dumps(result,indent=2)+"\n")
print(f"SYNCHRONIZER_TOPOLOGY_CHECK topology_ok={result['topology_ok']} report={output}")
if not result["topology_ok"]:raise SystemExit(1)

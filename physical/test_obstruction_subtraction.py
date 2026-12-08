"""Check the Tcl rectangle subtraction against an independent GDS boolean engine.

Requires gdstk 1.0.2 and Python's Tcl interface. This verifies only the audited
abstraction operation, not physical acceptance or OpenDB API compatibility.
"""
import argparse
import hashlib
import json
from pathlib import Path
import tkinter

import gdstk

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--lef", type=Path, required=True)
parser.add_argument("--output", type=Path, required=True)
args = parser.parse_args()
certificate_path = ROOT / "docs/review/SRAM_POWER_FAILURE_GEOMETRY.json"
certificate = json.loads(certificate_path.read_text())
assert hashlib.sha256(args.lef.read_bytes()).hexdigest() == certificate["macro_lef_sha256"]
script = ROOT / "physical/variants/ihp_sram/audit_obstruction_windows.tcl"
tcl = tkinter.Tcl()
tcl.call("source", str(script))
windows = sorted({tuple(round(v*1000) for v in r["local_box_um"]) for r in certificate["reported_regions"]})
windows = [(a-1,b-1,c+1,d+1) for a,b,c,d in windows]
assert len(windows) == 17

rectangles = []
inside = False
layer = None
for line in args.lef.read_text().splitlines():
    fields = line.split()
    if fields == ["OBS"]:
        inside = True
    elif inside and fields == ["END"]:
        inside = False
    elif inside and fields and fields[0] == "LAYER":
        layer = fields[1]
    elif inside and layer == "Metal4" and fields and fields[0] == "RECT":
        rectangles.append(tuple(round(float(v)*1000) for v in fields[1:5]))
assert rectangles

def rectangle(values):
    a,b,c,d = values
    return gdstk.rectangle((a,b),(c,d))

changed = 0
result = []
for rect in rectangles:
    pieces = (rect,)
    for cut in windows:
        pieces = tuple(piece for old in pieces for piece in tcl.call("pl_rect_minus", old, cut))
    if pieces != (rect,):
        changed += 1
    result.extend(rectangle(piece) for piece in pieces)
expected = gdstk.boolean([rectangle(r) for r in rectangles], [rectangle(w) for w in windows], "not", precision=1)
xor = gdstk.boolean(result, expected, "xor", precision=1)
xor_area = sum(p.area() for p in xor)
assert xor_area == 0, xor_area
assert changed == 17, changed
report = {"passed": True, "scope": "Tcl subtraction equals independent polygon subtraction; not a physical acceptance result",
          "changed_original_obstructions": changed, "windows": len(windows), "xor_area_nm2": xor_area,
          "gdstk_version": gdstk.__version__, "tcl_version": tcl.eval("info patchlevel"),
          "script_sha256": hashlib.sha256(script.read_bytes()).hexdigest(),
          "certificate_sha256": hashlib.sha256(certificate_path.read_bytes()).hexdigest(),
          "macro_lef_sha256": hashlib.sha256(args.lef.read_bytes()).hexdigest()}
args.output.parent.mkdir(parents=True, exist_ok=True)
args.output.write_text(json.dumps(report, indent=2)+"\n")
print("OBS_SUBTRACTION_INDEPENDENT_BOOLEAN_PASS", "changed=17", "xor_area_nm2=0")

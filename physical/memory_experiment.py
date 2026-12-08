"""Compare a real IHP SRAM interface/area with the current 64x32 flop store.

PDK files stay outside this repository. This experiment does not integrate the
macro into the production top or establish routed timing/power connectivity.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
from manifest import collect

ROOT=Path(__file__).resolve().parents[1]
MACRO="RM_IHPSG13_1P_256x32_c2_bm_bist"
PDK_REV="e73adb4045731ddec21634146d536380057f6a26"

def quote(path: Path)->str:
    return '"'+path.resolve().as_posix()+'"'

def main()->None:
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pdk-files",type=Path,required=True,help="directory containing standard-cell .lib and sram/ views")
    parser.add_argument("--output",type=Path,default=ROOT/"evidence/memory")
    parser.add_argument("--yosys",default=shutil.which("yosys") or "yosys")
    parser.add_argument("--iverilog",default=shutil.which("iverilog") or "iverilog")
    parser.add_argument("--vvp",default=shutil.which("vvp") or "vvp")
    args=parser.parse_args()
    out=args.output.resolve();out.mkdir(parents=True,exist_ok=True)
    stdlib=args.pdk_files/"sg13cmos5l_stdcell_typ_1p20V_25C.lib"
    maclib=args.pdk_files/"sram"/(MACRO+"_typ_1p20V_25C.lib")
    models=[args.pdk_files/"sram"/(MACRO+".v"),args.pdk_files/"sram/RM_IHPSG13_1P_core_behavioral_bm_bist.v"]
    lef=args.pdk_files/"sram"/(MACRO+".lef")
    inputs=[stdlib,maclib,lef,*models,ROOT/"src/pl_ihp_sram.v",ROOT/"physical/experiments/tb_sram64.sv",ROOT/"src/pl_store.v"]
    for path in inputs:
        if not path.is_file():raise SystemExit(f"Missing file: {path}")
    evidence=collect();evidence["pdk_revision"]=PDK_REV
    evidence["experiment_files"]={str(p.resolve()):hashlib.sha256(p.read_bytes()).hexdigest() for p in inputs}
    evidence["commands"]=[]
    evidence["tool_versions"]={}
    for name,exe in [("yosys",args.yosys),("iverilog",args.iverilog),("vvp",args.vvp)]:
        version=subprocess.run([exe,"-V"],capture_output=True,text=True)
        evidence["tool_versions"][name]=(version.stdout+version.stderr).splitlines()[0]
    def run(command:list[str],name:str)->None:
        result=subprocess.run(command,cwd=ROOT,capture_output=True,text=True)
        (out/(name+".log")).write_text(result.stdout+result.stderr,encoding="utf-8")
        evidence["commands"].append({"command":command,"exit_code":result.returncode,"log":name+".log"})
        (out/"manifest.json").write_text(json.dumps(evidence,indent=2)+"\n")
        if result.returncode:raise SystemExit(f"{name} failed: see {out}")
    for aw in (6,8):
        name=f"sram{1<<aw}"
        run([args.iverilog,"-g2012","-DFUNCTIONAL","-DSIM",f"-Ptb_sram64.AW={aw}","-s","tb_sram64","-o",str(out/(name+".vvp")),*[str(p.resolve()) for p in models],str(ROOT/"src/pl_ihp_sram.v"),str(ROOT/"physical/experiments/tb_sram64.sv")],"compile_"+name)
        run([args.vvp,str(out/(name+".vvp"))],"simulation_"+name)
    for name,top,source,aw in [("flop64","pl_store",ROOT/"src/pl_store.v",6),("sram64","pl_ihp_sram",ROOT/"src/pl_ihp_sram.v",6),("sram256","pl_ihp_sram",ROOT/"src/pl_ihp_sram.v",8)]:
        cmds=[]
        if name.startswith("sram"):cmds.append("read_liberty -lib "+quote(maclib))
        cmds += ["read_verilog -sv -DSIM "+quote(source),f"chparam -set AW {aw} {top}",f"hierarchy -check -top {top}",f"rename -top {top}",f"synth -flatten -top {top}","check -assert","read_liberty -lib "+quote(stdlib),"dfflibmap -liberty "+quote(stdlib),"abc -liberty "+quote(stdlib),"clean","check -assert"]
        libs=" -liberty "+quote(stdlib)+((' -liberty '+quote(maclib)) if name.startswith("sram") else "")
        cmds += ["tee -o "+quote(out/(name+"_statistics.json"))+" stat -json"+libs]
        script=out/(name+".ys");script.write_text("\n".join(cmds)+"\n")
        run([args.yosys,"-s",str(script)],name)
    evidence["scope"]="PASS functional interface tests and mapped standalone store area only; no integrated GDS, routed timing, DRC/LVS or power-connectivity result"
    evidence["summary"]={name:json.loads((out/(name+"_statistics.json")).read_text())["design"] for name in ("flop64","sram64","sram256")}
    (out/"manifest.json").write_text(json.dumps(evidence,indent=2)+"\n")
    print(json.dumps({name:{k:v[k] for k in ("num_cells","area")} for name,v in evidence["summary"].items()},indent=2))

if __name__=="__main__":main()

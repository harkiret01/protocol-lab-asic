#!/usr/bin/env python3
"""Run reviewer-selected faults against existing unchanged top-level tests."""
import json,os,shutil,sys
from datetime import datetime,timezone
from pathlib import Path
from run import ROOT,SUITES,digest,execute

CASES=[
 ("live_trace_high","top_sram","src/project.v","trace_snapshot[selected][63:32]","trace_data[selected][63:32]"),
 ("fallback_validity_resurrects","top","src/pl_store.v","if (invalidate_i) begin valid<=0; read_valid<=0; end","if (invalidate_i) begin read_valid<=0; end"),
 ("sram_validity_resurrects","top_sram","src/pl_ihp_sram.v","if (!rst_n || invalidate_i) begin\n            valid <= 0;","if (!rst_n || invalidate_i) begin\n            if (!rst_n) valid <= 0;"),
]

def main():
 env=os.environ.copy();td=ROOT.parents[1]/"work/tools/oss-cad-suite"
 if td.is_dir():env["PATH"]=os.pathsep.join([str(td/"bin"),str(td/"lib"),env.get("PATH","")])
 iv=shutil.which("iverilog",path=env.get("PATH"));vv=shutil.which("vvp",path=env.get("PATH"))
 md=next((p for p in [ROOT/"build/pdk/sram",ROOT.parents[1]/"work/pdk/sram"] if p.is_dir()),ROOT/"build/pdk/sram")
 models=[md/"RM_IHPSG13_1P_256x32_c2_bm_bist.v",md/"RM_IHPSG13_1P_core_behavioral_bm_bist.v"]
 out=ROOT/"build/reviewer-mutations";out.mkdir(parents=True,exist_ok=True)
 sources=sorted(set(x for _,suite,*_ in CASES for x in SUITES[suite][1]))+[str(p) for p in models]
 report={"evidence_level":"reviewer-selected mutation experiments","selected_by":"independent overall review workstream",
  "generated_utc":datetime.now(timezone.utc).isoformat(),"sources_sha256":{p:digest(ROOT/p) for p in sources},
  "runner_sha256":digest(Path(__file__)),"test_policy":"Existing tb_top.sv unchanged before first execution of the selected faults.",
  "baselines":{},"mutations":{},"limitations":["Two reviewer-selected fault concepts, with the validity fault applied to both storage implementations.","This finite set does not establish completeness."]}
 def run(suite,folder,replacement=None):
  folder.mkdir(parents=True,exist_ok=True);top,base=SUITES[suite];src=list(base);flags=[]
  if replacement:src=[str(replacement[1]) if p==replacement[0] else p for p in src]
  if suite=="top_sram":src += [str(p) for p in models];flags=["-DSIM","-DFUNCTIONAL","-DPL_USE_IHP_SRAM"]
  exe=folder/"test.vvp";r={"compile":execute([iv,"-g2012",*flags,"-s",top,"-o",str(exe),*src],env,120)}
  if r["compile"]["exit_code"]==0:r["run"]=execute([vv,str(exe)],env,120)
  return r
 if not iv or not vv:report.update(status="BLOCKED",reason="iverilog/vvp unavailable")
 else:
  report["tools"]={"iverilog":execute([iv,"-V"],env,20),"vvp":execute([vv,"-V"],env,20)}
  for suite in ["top","top_sram"]:
   r=run(suite,out/f"baseline-{suite}");r["status"]="PASS" if r.get("run",{}).get("exit_code")==0 and "PASS tb_top" in r["run"]["stdout"] else "FAIL"
   report["baselines"][suite]=r;print(f"Baseline {suite}: {r['status']}",flush=True)
  for name,suite,source,needle,new in CASES:
   original=(ROOT/source).read_text();folder=out/name;folder.mkdir(parents=True,exist_ok=True);path=folder/Path(source).name
   if original.count(needle)!=1 or report["baselines"][suite]["status"]!="PASS":report["mutations"][name]={"status":"BLOCKED","reason":"source changed or baseline failed"};continue
   path.write_text(original.replace(needle,new));r=run(suite,folder,(source,path));r.update(source=source,mutant_sha256=digest(path),replaced=needle,replacement=new)
   if r["compile"]["exit_code"]!=0:r["status"]="COMPILE_ERROR"
   elif r["run"]["exit_code"] is None:r["status"]="TIMEOUT"
   elif r["run"]["exit_code"]!=0 and "FATAL:" in r["run"]["stdout"]:r["status"]="DETECTED"
   elif r["run"]["exit_code"]==0:r["status"]="SURVIVED"
   else:r["status"]="RUN_ERROR"
   report["mutations"][name]=r;print(f"{name}: {r['status']}",flush=True)
  report["status"]="PASS" if all(r["status"]=="DETECTED" for r in report["mutations"].values()) else "FAIL"
  if any(digest(ROOT/p)!=h for p,h in report["sources_sha256"].items()):report.update(status="STALE",reason="source changed while running")
 (out/"report.json").write_text(json.dumps(report,indent=2)+"\n")
 return 0 if report["status"]=="PASS" else 1
if __name__=="__main__":sys.exit(main())

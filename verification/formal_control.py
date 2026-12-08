#!/usr/bin/env python3
"""Inductive occupancy/flag/acceptance proofs, not a data-ordering proof."""
import json,os,shutil,sys
from datetime import datetime,timezone
from run import ROOT,digest,execute
def main():
    env=os.environ.copy();td=ROOT.parents[1]/"work/tools/oss-cad-suite"
    if td.is_dir():env["PATH"]=os.pathsep.join([str(td/"bin"),str(td/"lib"),env.get("PATH","")])
    yosys=shutil.which("yosys",path=env.get("PATH"));out=ROOT/"build/formal-control";out.mkdir(parents=True,exist_ok=True)
    report={"evidence_level":"inductive proof of FIFO control properties","generated_utc":datetime.now(timezone.utc).isoformat(),
      "sources_sha256":{n:digest(ROOT/n) for n in ["src/pl_fifo.v","verification/fifo_control_formal.sv","verification/formal_control.py"]},
      "assumptions":["Reset on first edge; all subsequent control inputs unrestricted.","Data input tied to zero: these properties concern control only, not payload ordering."],"checks":{}}
    if not yosys:report.update(status="BLOCKED",reason="yosys unavailable")
    else:
      report["tool"]=execute([yosys,"-V"],env,20)
      for depth in [1,3,4,8]:
        script=(f"read_verilog -formal -sv src/pl_fifo.v verification/fifo_control_formal.sv; chparam -set DEPTH {depth} fifo_control_formal; "
          "prep -top fifo_control_formal -flatten; memory_map; opt; async2sync; chformal -lower; "
          "sat -tempinduct -seq 4 -maxsteps 8 -prove-asserts -verify -set-assumes -set-def-inputs")
        r=execute([yosys,"-p",script],env,60);log=out/f"depth{depth}.log";log.write_text(r["stdout"]+r["stderr"],encoding="utf-8")
        r["status"]="PASS" if r["exit_code"]==0 and "Induction step proven: SUCCESS!" in r["stdout"] else ("TIMEOUT" if r["exit_code"] is None else "FAIL")
        r["log"]=str(log.relative_to(ROOT));r.pop("stdout");r.pop("stderr");report["checks"][str(depth)]=r
        print(f"{r['status']} FIFO control induction depth={depth}",flush=True)
      report["status"]="PASS" if all(r["status"]=="PASS" for r in report["checks"].values()) else "FAIL"
    (out/"report.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    return 0 if report["status"]=="PASS" else 1
if __name__=="__main__":sys.exit(main())

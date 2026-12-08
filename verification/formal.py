#!/usr/bin/env python3
"""Run scoped bounded FIFO proofs with Yosys' built-in SAT engine."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import sys
from run import ROOT, digest, execute

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--tool-dir",type=Path)
    p.add_argument("--steps",type=int,default=20)
    p.add_argument("--depths",type=int,nargs="+",default=[1,3,4,8])
    args=p.parse_args()
    env=os.environ.copy()
    td=args.tool_dir or ROOT.parents[1]/"work/tools/oss-cad-suite"
    if td.is_dir():env["PATH"]=os.pathsep.join([str(td/"bin"),str(td/"lib"),env.get("PATH","")])
    yosys=shutil.which("yosys",path=env.get("PATH"))
    output=ROOT/"build/formal";output.mkdir(parents=True,exist_ok=True)
    report={"evidence_level":"bounded formal check","steps":args.steps,
      "generated_utc":datetime.now(timezone.utc).isoformat(),
      "sources_sha256":{name:digest(ROOT/name) for name in ["src/pl_fifo.v","verification/fifo_formal.sv","verification/formal.py"]},
      "assumptions":["Reset asserted on first modeled edge; subsequent inputs unrestricted."],
      "limitations":["Not an inductive unbounded proof; see separate formal_control.py for control-only induction.","No CDC, analog, timing, engine or system properties are proved by this harness."],"checks":{},"reachability":{}}
    if not yosys:report.update(status="BLOCKED",reason="yosys unavailable")
    else:
      report["tool"]=execute([yosys,"-V"],env,20)
      for depth in args.depths:
        script=(f"read_verilog -formal -sv src/pl_fifo.v verification/fifo_formal.sv; "
          f"chparam -set DEPTH {depth} fifo_formal; prep -top fifo_formal -flatten; "
          f"memory_map; opt; async2sync; chformal -lower; sat -seq {args.steps} -prove-asserts -verify -set-assumes -set-def-inputs -show-ports")
        result=execute([yosys,"-p",script],env,180)
        log=output/f"fifo-depth{depth}.log";log.write_text(result["stdout"]+result["stderr"],encoding="utf-8")
        result["status"]="PASS" if result["exit_code"]==0 and "SUCCESS!" in result["stdout"] else ("TIMEOUT" if result["exit_code"] is None else "FAIL")
        result["log"]=str(log.relative_to(ROOT));result.pop("stdout");result.pop("stderr")
        report["checks"][str(depth)]=result
        print(f"{result['status']} FIFO depth={depth}, {args.steps} arbitrary-input edges",flush=True)
        witness_script=(f"read_verilog -formal -sv src/pl_fifo.v verification/fifo_formal.sv; "
          f"chparam -set DEPTH {depth} fifo_formal; prep -top fifo_formal -flatten; "
          "memory_map; opt; async2sync; chformal -lower; sat -seq 6 -set-assumes -set-def-inputs -set-at 6 tracked_pop_o 1 -show-ports")
        witness=execute([yosys,"-p",witness_script],env,30)
        witness_log=output/f"fifo-depth{depth}-witness.log";witness_log.write_text(witness["stdout"]+witness["stderr"],encoding="utf-8")
        witness["status"]="PASS" if witness["exit_code"]==0 and "SAT solving finished - model found:" in witness["stdout"] else "FAIL"
        witness["log"]=str(witness_log.relative_to(ROOT));witness.pop("stdout");witness.pop("stderr");report["reachability"][str(depth)]=witness
        print(f"{witness['status']} FIFO watched-item pop witness depth={depth}",flush=True)
      report["status"]="PASS" if all(x["status"]=="PASS" for x in [*report["checks"].values(),*report["reachability"].values()]) else "FAIL"
    (output/"report.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    return 0 if report["status"]=="PASS" else 1

if __name__=="__main__":sys.exit(main())

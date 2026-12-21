#!/usr/bin/env python3
"""Inductive occupancy/flag/acceptance proofs, not a data-ordering proof."""
import hashlib,json,os,shutil,subprocess,sys
from datetime import datetime,timezone
from run import ROOT,digest,execute
LEGACY_REF = "ef76349672f7bafdff00d2822f5ff8e712670ca8"
PREP_ASSERTS = "opt; async2sync; chformal -lower; opt; "


def check_engine(yosys, env, out, report):
    rtl = (ROOT/"src/pl_engine.v").read_text()
    old = subprocess.check_output(
        ["git", "show", f"{LEGACY_REF}:src/pl_engine.v"], cwd=ROOT, env=env)
    directory = out/"sources"
    directory.mkdir(exist_ok=True)
    baseline = directory/"legacy.v"
    baseline.write_bytes(old.replace(b"module pl_engine #", b"module legacy_engine #", 1))

    # Give the miter identical external ports, with the candidate's L1-capable
    # elaboration locked in legacy mode. Legacy imem_addr already exposes PC.
    candidate = directory/"candidate_l0.v"
    candidate.write_text(rtl.replace("module pl_engine #", "module l0_engine #", 1)
        .replace("parameter L1_SUPPORTED = 1'b0", "parameter L1_SUPPORTED = 1'b1")
        .replace("    input  wire l1_i,\n", "")
        .replace("    output wire [IMEM_AW-1:0] pc_o,\n", "")
        .replace("    assign pc_o = pc;", "    wire l1_i = 1'b0;"))

    proof = directory/"candidate_formal.v"
    properties = (ROOT/"verification/l1_control_formal.vh").read_text()
    proof.write_text(rtl.replace("endmodule", properties+"\nendmodule", 1))

    report["legacy_reference"] = {"commit": LEGACY_REF, "engine_sha256": hashlib.sha256(old).hexdigest()}
    report["engine_assumptions"] = [
        "Initial reset for the bounded miter and L1 control proof; subsequent inputs unrestricted.",
        "The equivalence check uses structurally matched state signals as induction points.",
        "Engine inputs include arbitrary instruction data and validity. SRAM behavior is checked by simulation.",
    ]
    for aw in (6,8):
        load = (f"read_verilog -formal -sv {baseline} {candidate}; "
                f"chparam -set IMEM_AW {aw} legacy_engine l0_engine; proc; opt; ")
        scripts = {
            f"legacy_miter_aw{aw}": (
                load + "miter -equiv -make_assert -flatten legacy_engine l0_engine l0_miter; "
                "hierarchy -top l0_miter; " + PREP_ASSERTS +
                "sat -seq 10 -set-at 1 in_rst_n 0 -set-def-inputs -prove-skip 1 -prove-asserts -verify",
                "SUCCESS!"),
            f"legacy_equivalence_aw{aw}": (
                load + "equiv_make legacy_engine l0_engine l0_equiv; hierarchy -top l0_equiv; "
                "equiv_simple -seq 3; equiv_induct -seq 5; equiv_status -assert",
                "Equivalence successfully proven!"),
            f"l1_control_aw{aw}": (
                f"read_verilog -formal -sv {proof}; "
                f"chparam -set IMEM_AW {aw} -set L1_SUPPORTED 1 pl_engine; "
                "prep -top pl_engine -flatten; " + PREP_ASSERTS +
                "sat -tempinduct -seq 4 -maxsteps 8 -prove-asserts -verify -set-assumes -set-def-inputs",
                "Induction step proven: SUCCESS!"),
        }
        for name, (script, marker) in scripts.items():
            result = execute([yosys,"-p",script],env,90)
            log = out/f"{name}.log"
            stdout, stderr = result.pop("stdout"), result.pop("stderr")
            log.write_text(stdout+stderr,encoding="utf-8")
            result["status"] = ("PASS" if result["exit_code"]==0 and marker in stdout else
                                "TIMEOUT" if result["exit_code"] is None else "FAIL")
            result["log"] = str(log.relative_to(ROOT))
            report["checks"][name] = result
            print(f"{result['status']} {name}",flush=True)
            if result["status"] != "PASS":
                print("\n".join((stdout+stderr).splitlines()[-25:]),flush=True)


def main():
    env=os.environ.copy();td=ROOT.parents[1]/"work/tools/oss-cad-suite"
    if td.is_dir():env["PATH"]=os.pathsep.join([str(td/"bin"),str(td/"lib"),env.get("PATH","")])
    yosys=shutil.which("yosys",path=env.get("PATH"));out=ROOT/"build/formal-control";out.mkdir(parents=True,exist_ok=True)
    report={"evidence_level":"FIFO and engine induction, plus reset-bounded legacy miter","generated_utc":datetime.now(timezone.utc).isoformat(),
      "sources_sha256":{n:digest(ROOT/n) for n in ["src/pl_fifo.v","src/pl_engine.v","verification/fifo_control_formal.sv",
                               "verification/l1_control_formal.vh","verification/formal_control.py"]},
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
      check_engine(yosys,env,out,report)
      report["status"]="PASS" if all(r["status"]=="PASS" for r in report["checks"].values()) else "FAIL"
    (out/"report.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    return 0 if report["status"]=="PASS" else 1
if __name__=="__main__":sys.exit(main())

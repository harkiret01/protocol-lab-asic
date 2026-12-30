#!/usr/bin/env python3
"""Inductive occupancy/flag/acceptance proofs, not a data-ordering proof."""
import hashlib,json,os,shutil,subprocess,sys
from datetime import datetime,timezone
from run import ROOT,digest,execute
LEGACY_REF = "ef76349672f7bafdff00d2822f5ff8e712670ca8"
L1_REF = "b80fc57aad14a4541fe35ea1810e7fd3ca78295f"
PREP_ASSERTS = "memory_map; opt; async2sync; chformal -lower; opt; "


# Every baseline state register appears here, including the registered outputs.
ARCH_STATE = (
    "state, pc, osr, isr, loop_count, loop_count_y, owner, open_drain, "
    "anchor, deadline, anchor_valid, staged_mask, staged_value, staged_oe, "
    "staged_valid, scheduled_commit, wait_mode, wait_pin, wait_previous, "
    "pins_o, oe_o, done_o, fault_o, event_valid_o, event_kind_o, event_data_o, event_time_o"
)
# This vector is 194 bits plus PC. Proving its equality makes the miter
# inductive rather than requiring a long unrolling of the execution paths.


def expose_arch_state(rtl, *, l1=False):
    state = ARCH_STATE + (", l1, read_tag, read_eligible" if l1 else "")
    width = "2*IMEM_AW+195" if l1 else "IMEM_AW+193"
    return rtl.replace("    output reg [23:0] event_time_o",
        f"    output wire [{width}:0] arch_state_o,\n    output reg [23:0] event_time_o", 1
    ).replace("endmodule", f"    assign arch_state_o = {{{state}}};\nendmodule", 1)


def check_engine(yosys, env, out, report):
    rtl = (ROOT/"src/pl_engine.v").read_text()
    old = subprocess.check_output(
        ["git", "show", f"{LEGACY_REF}:src/pl_engine.v"], cwd=ROOT, env=env)
    directory = out/"sources"
    directory.mkdir(exist_ok=True)
    baseline = directory/"legacy.v"
    baseline.write_text(expose_arch_state(old.decode().replace("module pl_engine #", "module legacy_engine #", 1)))

    # Give the miter identical external ports, with the candidate's L1-capable
    # elaboration locked in legacy mode. Legacy imem_addr already exposes PC.
    # The baseline miters predate Receiver's ports. Project their
    # candidate onto the same public interface with Receiver compiled out.
    receiver_ports = [
        "    input wire receiver_i,", "    input wire [7:0] fall_pins_i,",
        "    output wire receiving_o,", "    output wire imem_write_o,",
        "    output wire [IMEM_AW-1:0] imem_write_addr_o,",
        "    output wire [31:0] imem_write_data_o,",
    ]
    receiver_wires = (
        "    wire receiver_i = 1'b0;\n"
        "    wire [7:0] fall_pins_i = 8'b0;\n"
        "    wire receiving_o, imem_write_o;\n"
        "    wire [IMEM_AW-1:0] imem_write_addr_o;\n"
        "    wire [31:0] imem_write_data_o;\n"
    )
    legacy_interface = rtl
    for port in receiver_ports:
        legacy_interface = legacy_interface.replace(port + "\n", "")
    if legacy_interface != rtl:
        legacy_interface = legacy_interface.replace(
            "    localparam [2:0] IDLE", receiver_wires + "    localparam [2:0] IDLE", 1)
    shifter_off = (legacy_interface.replace("    input  wire shifter_i,\n", "")
                   .replace("    reg l1, shifter;", "    reg l1, shifter;\n    wire shifter_i = 1'b0;"))
    candidate = directory/"candidate_l0.v"
    candidate.write_text(expose_arch_state(shifter_off.replace("module pl_engine #", "module l0_engine #", 1)
        .replace("parameter L1_SUPPORTED = 1'b0", "parameter L1_SUPPORTED = 1'b1")
        .replace("    input  wire l1_i,\n", "")
        .replace("    output wire [IMEM_AW-1:0] pc_o,\n", "")
        .replace("    assign pc_o = pc;", "    wire l1_i = 1'b0;")))

    proof = directory/"candidate_formal.v"
    properties = (ROOT/"verification/l1_control_formal.vh").read_text()
    proof.write_text(rtl.replace("endmodule", properties+"\nendmodule", 1))

    l1_old = subprocess.check_output(["git", "show", f"{L1_REF}:src/pl_engine.v"], cwd=ROOT, env=env)
    l1_baseline = directory/"l1_baseline.v"
    l1_baseline.write_text(expose_arch_state(l1_old.decode().replace("module pl_engine #", "module baseline_l1 #", 1), l1=True))
    l1_candidate = directory/"l1_candidate.v"
    l1_candidate.write_text(expose_arch_state(shifter_off.replace("module pl_engine #", "module candidate_l1 #", 1), l1=True))
    symbol_proof = directory/"symbol_formal.v"
    properties = (ROOT/"verification/symbol_control_formal.vh").read_text()
    symbol_proof.write_text(rtl.replace("endmodule", properties+"\nendmodule", 1))
    report["shifter_off_reference"] = {"commit": L1_REF, "engine_sha256": hashlib.sha256(l1_old).hexdigest()}
    report["legacy_reference"] = {"commit": LEGACY_REF, "engine_sha256": hashlib.sha256(old).hexdigest()}
    report["engine_assumptions"] = [
        "The reset miter checks all legacy state and outputs after a single synchronous reset.",
        "The induction miter proves the same equality from an arbitrary equal architectural state, "
        "with both cycles of inputs unrestricted.",
        "Initial reset for L1 control; all inputs unrestricted after that edge.",
        "Engine inputs include arbitrary instruction data and validity. SRAM behavior is checked by simulation.",
        "The Core D miter ties shifter_i low with both L1 settings unrestricted at START.",
        "Core D induction checks ownership, one-word promotion, bounded progress and aborts with arbitrary SRAM validity.",
    ]
    for aw in (6,8):
        load = (f"read_verilog -formal -sv {baseline} {candidate}; "
                f"chparam -set IMEM_AW {aw} legacy_engine l0_engine; proc; opt; ")
        miter = (load + "miter -equiv -make_outcmp -flatten legacy_engine l0_engine l0_miter; "
                 "hierarchy -top l0_miter; opt; ")
        proof_options = "-set-init-def -set-def-inputs -prove-skip 1 -prove trigger 0 -verify"
        l1_miter = (f"read_verilog -formal -sv {l1_baseline} {l1_candidate}; "
                    f"chparam -set IMEM_AW {aw} -set L1_SUPPORTED 1 baseline_l1; "
                    f"chparam -set IMEM_AW {aw} -set L1_SUPPORTED 1 -set SHIFTER_SUPPORTED 1 candidate_l1; "
                    "proc; opt; miter -equiv -make_outcmp -flatten baseline_l1 candidate_l1 shifter_off_miter; "
                    "hierarchy -top shifter_off_miter; opt; ")
        scripts = {
            f"shifter_off_reset_aw{aw}": (
                l1_miter + "sat -seq 2 -set-at 1 in_rst_n 0 " + proof_options, "SUCCESS!"),
            f"shifter_off_induction_aw{aw}": (
                l1_miter + "sat -seq 2 -set-at 1 cmp_arch_state_o 1 " + proof_options, "SUCCESS!"),
            f"symbol_control_aw{aw}": (
                f"read_verilog -formal -sv {symbol_proof}; "
                f"chparam -set IMEM_AW {aw} -set L1_SUPPORTED 1 -set SHIFTER_SUPPORTED 1 pl_engine; "
                "prep -top pl_engine -flatten; " + PREP_ASSERTS +
                "sat -tempinduct-def -seq 3 -maxsteps 8 -prove-asserts -verify -set-assumes -set-def-inputs "
                "-show state -show stream_first -show stream_addr -show stream_resume -show stream_wait "
                "-show stream_left -show stream_remaining -show stream_buffered -show stream_read_ready "
                "-show shifter -show rst_n -show start_i -show stop_i",
                "Induction step proven: SUCCESS!"),
            f"legacy_miter_reset_aw{aw}": (
                miter + "sat -seq 2 -set-at 1 in_rst_n 0 " + proof_options, "SUCCESS!"),
            f"legacy_miter_induction_aw{aw}": (
                miter + "sat -seq 2 -set-at 1 cmp_arch_state_o 1 " + proof_options, "SUCCESS!"),
            f"l1_control_aw{aw}": (
                f"read_verilog -formal -sv {proof}; "
                f"chparam -set IMEM_AW {aw} -set L1_SUPPORTED 1 pl_engine; "
                "prep -top pl_engine -flatten; " + PREP_ASSERTS +
                "sat -tempinduct-def -seq 4 -maxsteps 8 -prove-asserts -verify -set-assumes -set-def-inputs "
                "-show state -show l1_past_valid -show l1 -show pc -show read_tag -show read_eligible "
                "-show rst_n -show start_i -show stop_i -show opcode",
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
                print((stdout+stderr)[-3500:],flush=True)


def main():
    env=os.environ.copy();td=ROOT.parents[1]/"work/tools/oss-cad-suite"
    if td.is_dir():env["PATH"]=os.pathsep.join([str(td/"bin"),str(td/"lib"),env.get("PATH","")])
    yosys=shutil.which("yosys",path=env.get("PATH"));out=ROOT/"build/formal-control";out.mkdir(parents=True,exist_ok=True)
    report={"evidence_level":"FIFO, L1, and symbol control induction, plus inductive equivalence miters","generated_utc":datetime.now(timezone.utc).isoformat(),
      "sources_sha256":{n:digest(ROOT/n) for n in ["src/pl_fifo.v","src/pl_engine.v","verification/fifo_control_formal.sv",
                               "verification/l1_control_formal.vh","verification/symbol_control_formal.vh","verification/formal_control.py"]},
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

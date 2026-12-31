#!/usr/bin/env python3
"""Two-lane composition checks around the real project.v, and an SPI replay."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import re
import shutil

from formal_engine import OUT, relative, sat, yosys_call
from run import ROOT, digest, execute

HARNESS = ROOT / "verification/engine_top_formal.sv"
REPLAY = ROOT / "verification/tb_engine_owner_replay.sv"
RTL_DIR = ROOT / "src"
BOUND = 12
SHOW = ("-show-ports -show core_rst_n -show pins_enabled -show start_cmd -show stop_cmd "
        "-show running -show f_top_owners -show f_top_latched_masks -show f_top_enables")


def substitute(rtl: str, pattern: str, replacement: str) -> str:
    text, matches = re.subn(pattern, lambda _: replacement, rtl, flags=re.DOTALL)
    if matches != 1:
        raise ValueError(f"expected one formal observation site, got {matches} for {pattern}")
    return text


def prepare(yosys: str, name: str, mutant: str | None = None):
    directory = OUT / "top" / name
    directory.mkdir(parents=True, exist_ok=True)
    project = (RTL_DIR / "project.v").read_text()
    engine = (RTL_DIR / "pl_engine.v").read_text()
    # Free decoded transactions and store responses provide an overapproximation;
    # the replay below checks the suspected trace using the actual SPI and store.
    project = substitute(project, r" input wire \[7:0\] ui_in,", """
 input wire f_cmd_valid,
 input wire [63:0] f_cmd,
 input wire [63:0] f_store_words,
 input wire [1:0] f_store_valid,
 input wire [7:0] ui_in,""")
    project = substitute(project, r" pl_host host\(.*?\);", """
 assign host_miso = 0;
 assign frame_error = 0;
 assign command_valid = f_cmd_valid;
 assign command = f_cmd;""")
    project = substitute(project, r"   pl_store #\(.*?\);", """
   assign imem_valid[g] = f_store_valid[g];
   assign imem_data[g] = f_store_words[g*32 +: 32];""")
    # The arrays must be declared before the generated instantiation uses them.
    include = HARNESS.read_text()
    declarations = "wire [7:0] f_lane_owner [0:1];\nwire [1:0] f_lane_staging_ok;\n"
    include = include.replace(declarations, "")
    project = substitute(project, r" genvar g;", declarations + " genvar g;")
    project = substitute(project, r"    \.owner_i\(owners\[g\]\),",
                         "    .f_owner(f_lane_owner[g]), .f_staging_ok(f_lane_staging_ok[g]),\n"
                         "    .owner_i(owners[g]),")
    project = substitute(project, r"endmodule", include + "endmodule")
    engine = substitute(engine, r"    output reg \[23:0\] event_time_o",
                        "    output wire [7:0] f_owner,\n    output wire f_staging_ok,\n"
                        "    output reg [23:0] event_time_o")
    engine = substitute(engine, r"endmodule", """
    assign f_owner = owner;
    assign f_staging_ok = (!staged_valid || (staged_mask & ~owner) == 0) &&
                          (!scheduled_commit || staged_valid);
endmodule""")
    if mutant == "pads":
        project = substitute(project, r" assign uio_oe=pins_enabled \? .*?;",
                             " assign uio_oe=pin_enables[0]|pin_enables[1];")
    if mutant == "ownership":
        old = "if (|(mask & ~owner)) fail(8'd3);"
        if old not in engine:
            raise ValueError("missing direct-PINS ownership guard")
        engine = engine.replace(old, "if (1'b0) fail(8'd3);", 1)
    (directory / "project.v").write_text(project)
    (directory / "pl_engine.v").write_text(engine)
    netlist = directory / "top.il"
    result, _ = yosys_call(yosys,
        f"read_verilog -sv -formal {relative(directory)}/project.v {relative(directory)}/pl_engine.v "
        "src/pl_fifo.v src/pl_receiver.v; prep -top tt_um_harkiret_protocol_lab -flatten; "
        f"memory_map; opt; async2sync; chformal -lower; opt; write_rtlil {relative(netlist)}",
        directory / "compile.log")
    return netlist, result


def top_sat(yosys, netlist, signal, name, mode):
    if mode == "induction":
        goals = f"-prove {signal} 1"
        if signal in {"f_top_conditional", "f_top_contention"}:
            goals += " -prove f_top_helpers 1"
        opts = f"-tempinduct -seq 3 -maxsteps 7 {goals}"
    elif mode == "cover":
        opts = f"-seq {BOUND} -set-at {BOUND} {signal} 1"
    else:
        opts = f"-seq {BOUND} -prove {signal} 1"
    result, output = sat(yosys, netlist, name, opts, f"-show {signal}", show=SHOW)
    status = "TIMEOUT" if result["exit_code"] is None or "TIMEOUT!" in output else "ERROR"
    bound = BOUND
    if result["exit_code"] == 0:
        steps = re.findall(r"\[induction step (\d+)\]", output)
        if mode == "induction" and steps and "Induction step proven: SUCCESS!" in output:
            status, bound = "PASS", None
            result["induction_depth"] = int(steps[-1])
        elif mode == "cover" and "SAT solving finished - model found:" in output and result["trace"]:
            status = "REACHED"
        elif mode == "bounded" and "SAT proof finished - model found: FAIL!" in output and result["trace"]:
            status = "COUNTEREXAMPLE"
        elif mode == "bounded" and "SAT proof finished - no model found: SUCCESS!" in output:
            status = "PASS"
        elif mode == "induction":
            status = "UNPROVEN"
    return {**result, "method": "k-induction" if mode == "induction" else "bounded SAT",
            "bound": bound, "status": status}


def prove_top(yosys, netlist, name):
    proof = top_sat(yosys, netlist, f"f_top_{name}", f"{name}-induction", "induction")
    if proof["status"] == "PASS":
        return proof
    bounded = top_sat(yosys, netlist, f"f_top_{name}", f"{name}-bounded", "bounded")
    bounded["induction_attempt"] = proof
    if bounded["status"] == "PASS" and proof["status"] in {"TIMEOUT", "ERROR"}:
        bounded["status"] = proof["status"]
    return bounded


def mutate_top(yosys, name, mutant):
    netlist, compilation = prepare(yosys, f"mutant-{name}", mutant)
    result = {"mutant": mutant, "compile": compilation}
    if compilation["exit_code"] == 0:
        result.update(top_sat(yosys, netlist, f"f_top_{name}", name, "bounded"))
        if result["status"] == "COUNTEREXAMPLE":
            result["status"] = "KILLED"
        elif result["status"] == "PASS":
            result["status"] = "SURVIVED"
    else:
        result["status"] = "COMPILE_ERROR"
    return result


def replay():
    binary = OUT / "top" / "owner-replay.vvp"
    log = OUT / "top" / "owner-replay.log"
    sources = [RTL_DIR / name for name in ("project.v", "pl_engine.v", "pl_receiver.v", "pl_host.v", "pl_fifo.v", "pl_store.v")]
    iv, vvp = shutil.which("iverilog"), shutil.which("vvp")
    if not iv or not vvp:
        return {"status": "BLOCKED", "reason": "iverilog/vvp unavailable for external SPI replay"}
    env = os.environ.copy()
    version = execute([iv, "-V"], env, 15)
    build = execute([iv, "-g2012", "-s", "tb_engine_owner_replay", "-o", relative(binary),
                     *(relative(p) for p in [REPLAY, *sources])], env, 30)
    result = {"sources_sha256": {relative(p): digest(p) for p in [REPLAY, *sources]},
              "tool": version["stdout"].splitlines()[0] if version["stdout"] else None,
              "log": log.relative_to(OUT).as_posix()}
    if build["exit_code"] != 0:
        log.write_text(build["stdout"] + build["stderr"])
        return {**result, "status": "COMPILE_ERROR"}
    run = execute([vvp, relative(binary)], env, 30)
    log.write_text(run["stdout"] + run["stderr"])
    reproduced = run["exit_code"] == 0 and "REPRODUCED stale overlap" in run["stdout"]
    return {**result, "status": "REPRODUCED" if reproduced else "FAIL"}


def run_top(yosys: str, workers: int) -> dict:
    netlist, compilation = prepare(yosys, "rtl")
    report = {
        "scope": "project.v of this checkout, two lanes and IMEM_AW=8",
        "sources_sha256": {relative(p): digest(p) for p in [HARNESS, Path(__file__).resolve(),
                               *(RTL_DIR / n for n in ("project.v", "pl_engine.v", "pl_receiver.v", "pl_fifo.v"))]},
        "compile": compilation,
        "assumptions_and_abstractions": [
            "First rising edge samples external reset low. All other external inputs are arbitrary.",
            "Host transaction valid/word and instruction store valid/data are arbitrary cut inputs. "
            "The real host decoder, interlocks, clocks/reset, FIFOs, both engines and pad merge remain.",
            "The SPI replay uses complete frames through the original top, receiver and program store.",
        ],
        "properties": {
            "pads": "!pins_enabled implies uio_oe == 0 && uio_out == 0 && uo_out == 0",
            "conditional": "disjoint latched owners imply (lane0_oe & lane1_oe) == 0",
            "contention": "(lane0_oe & lane1_oe) == 0 without assuming disjoint latched owners",
        },
        "diagnostic_statements": {
            "latched": "latched engine owner masks remain disjoint under every host command sequence. "
                       "Not required: an engine keeps its owner mask after it stops and reloads it on "
                       "START, so a stopped lane can hold a stale mask while its output enables are "
                       "zero. The contention proof does not assume this statement.",
        },
    }
    if compilation["exit_code"] != 0:
        return {**report, "status": "ERROR"}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        proof_jobs = {name: pool.submit(prove_top, yosys, netlist, name)
                      for name in ("pads", "conditional", "contention")}
        proof_jobs["latched"] = pool.submit(top_sat, yosys, netlist, "f_top_latched", "latched", "bounded")
        cover_jobs = {name: pool.submit(top_sat, yosys, netlist, f"f_top_cover_{name}", f"cover-{name}", "cover")
                      for name in ("driving", "gating", "both_masks")}
        mutant_jobs = {name: pool.submit(mutate_top, yosys, name, mutation)
                       for name, mutation in [("pads", "pads"), ("conditional", "ownership"),
                                              ("contention", "ownership")]}
        replay_job = pool.submit(replay)
        report["checks"] = {name: future.result() for name, future in proof_jobs.items()
                            if name != "latched"}
        report["diagnostics"] = {"latched": proof_jobs["latched"].result()}
        report["covers"] = {name: future.result() for name, future in cover_jobs.items()}
        report["mutants"] = {name: future.result() for name, future in mutant_jobs.items()}
        report["external_spi_replay"] = replay_job.result()
    # The replay also fails on any cycle in which both lanes enable one pin.
    passed = (all(p["status"] == "PASS" for p in report["checks"].values()) and
              all(c["status"] == "REACHED" for c in report["covers"].values()) and
              all(m["status"] == "KILLED" for m in report["mutants"].values()) and
              report["external_spi_replay"]["status"] == "REPRODUCED")
    report["status"] = "PASS" if passed else "FAIL"
    for kind in ("checks", "covers", "mutants", "diagnostics"):
        for name, result in report[kind].items():
            print(f"top {kind} {name}: {result['status']}", flush=True)
    print(f"top: {report['status']}, SPI replay: {report['external_spi_replay']['status']}", flush=True)
    return report

#!/usr/bin/env python3
"""Demonstrate checker sensitivity with controlled functional RTL defects.

Mutation files live under build/. The production RTL is never edited.
Compilation failures and timeouts are not counted as detected functional faults.
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import sys
from run import ROOT, SUITES, digest, execute

SUITES = {**SUITES, "symbol": ("tb_symbol", ["src/pl_engine.v", "verification/tb_symbol.sv"])}

MUTATIONS = [
    ("delay_plus_one", "core", "src/pl_engine.v", "4'h6: begin\n                                    deadline <= time_i + interval;", "4'h6: begin\n                                    deadline <= time_i + interval + 1'b1;", 1),
    ("timeout_beats_match", "core", "src/pl_engine.v", "if (wait_match) begin", "if (wait_match && time_i != deadline) begin", 1),
    ("invalid_fetch_ignored", "core", "src/pl_engine.v", "if (!imem_valid_i) begin", "if (1'b0) begin", 1),
    ("ownership_ignored", "core", "src/pl_engine.v", "if (|(mask & ~owner)) fail(8'd3);", "if (1'b0) fail(8'd3);", 2),
    ("stop_ignored", "core", "src/pl_engine.v", "if (stop_i) begin", "if (stop_i && 1'b0) begin", 1),
    ("wrong_input_pin", "protocols", "src/pl_engine.v", "pins_i[bit_pin]", "pins_i[bit_pin ^ 3'b001]", 2),
    ("open_drain_release_disabled", "protocols", "src/pl_engine.v", "oe_o[bit_pin] <= !(open_drain[bit_pin] && osr_bit);", "oe_o[bit_pin] <= 1'b1;", 1),
    ("clock_stretch_ignored", "protocols", "src/pl_engine.v", "(imem_data_i[27:26] == 1 && pins_i[imem_data_i[25:23]]))", "(imem_data_i[27:26] == 1 && 1'b1))", 1),
    ("l1_skip_tag", "l1", "src/pl_engine.v", "read_eligible && read_tag == pc", "read_eligible", 1),
    ("l1_keep_taken", "l1", "src/pl_engine.v",
     "pc <= imem_data_i[IMEM_AW-1:0];\n                                        state <= FETCH;",
     "pc <= imem_data_i[IMEM_AW-1:0];\n                                        state <= l1 ? EXEC : FETCH;\n                                        read_eligible <= l1;", 1),
    ("symbol_divider_plus_one", "symbol", "src/pl_engine.v",
     "stream_wait <= symbol_period;", "stream_wait <= symbol_period + 1'b1;", 1),
    ("symbol_refill_late", "symbol", "src/pl_engine.v",
     "if (stream_prefetch && stream_read_ready) begin",
     "if (stream_prefetch && stream_read_ready && stream_left == 0) begin", 1),
    ("symbol_ownership_ignored", "symbol", "src/pl_engine.v",
     "if (|(mask & ~owner)) begin // Symbol ownership check.",
     "if (1'b0) begin // Symbol ownership check.", 1),
    ("fifo_full_early", "fifo", "src/pl_fifo.v", "assign full_o = (level == DEPTH);", "assign full_o = (level == DEPTH-1);", 1),
    ("fifo_wrong_head", "fifo", "src/pl_fifo.v", "storage[rd_ptr];", "storage[wr_ptr];", 1),
]

# Exact firmware dependencies of tb_protocols.sv. Unrelated experimental files
# must not silently become inputs to an experiment that never loads them.
PROTOCOL_PROGRAMS = [
    'uart_tx', 'uart_rx', 'uart_echo', 'uart_transform', 'uart_addressed',
    'spi_mode0', 'spi_mode1', 'spi_mode2', 'spi_mode3',
    'i2c_write_100k', 'i2c_write_400k', 'i2c_read_100k', 'i2c_read_400k',
]

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--tool-dir",type=Path);p.add_argument("--timeout",type=int,default=120);args=p.parse_args()
    env=os.environ.copy();td=args.tool_dir or ROOT.parents[1]/"work/tools/oss-cad-suite"
    if td.is_dir():env["PATH"]=os.pathsep.join([str(td/"bin"),str(td/"lib"),env.get("PATH","")])
    iv=shutil.which("iverilog",path=env.get("PATH"));vv=shutil.which("vvp",path=env.get("PATH"))
    output=ROOT/"build/mutations";output.mkdir(parents=True,exist_ok=True)
    paths=sorted(set(x for _,suite,*_ in MUTATIONS for x in SUITES[suite][1]))
    paths += ['verification/run.py'] + [f'programs/{name}.hex' for name in PROTOCOL_PROGRAMS]
    hashes={x:digest(ROOT/x) for x in paths}
    report={"evidence_level":"RTL mutation experiments","generated_utc":datetime.now(timezone.utc).isoformat(),
      "sources_sha256":hashes,"runner_sha256":digest(Path(__file__)),"baselines":{},"mutations":{},
      "limitations":["These faults were selected by the verification author, not a held-out reviewer.","Detection of this finite fault set is not proof of completeness or correctness.","A compile failure or timeout is not a functional kill."]}
    def run_bench(suite,folder,replacement=None):
        top,sources=SUITES[suite];folder.mkdir(parents=True,exist_ok=True);exe=folder/"test.vvp"
        actual=[str(replacement[1]) if replacement and s==replacement[0] else s for s in sources]
        result={"compile":execute([iv,"-g2012","-s",top,"-o",str(exe),*actual],env,args.timeout)}
        if result["compile"]["exit_code"]==0:result["run"]=execute([vv,str(exe)],env,args.timeout)
        return result
    if not iv or not vv:report.update(status="BLOCKED",reason="iverilog/vvp unavailable")
    else:
      report["tools"]={"iverilog":execute([iv,"-V"],env,20),"vvp":execute([vv,"-V"],env,20)}
      for suite in sorted(set(x[1] for x in MUTATIONS)):
        result=run_bench(suite,output/f"baseline-{suite}")
        result["status"]="PASS" if result.get("run",{}).get("exit_code")==0 and f"PASS {SUITES[suite][0]}" in result["run"]["stdout"] else "FAIL"
        report["baselines"][suite]=result;print(f"Baseline {suite}: {result['status']}",flush=True)
      for name,suite,source,needle,replacement,expected in MUTATIONS:
        text=(ROOT/source).read_text(encoding="utf-8")
        if report["baselines"][suite]["status"]!="PASS":report["mutations"][name]={"status":"BLOCKED","reason":"baseline failed"};continue
        if text.count(needle)!=expected:
          report["mutations"][name]={"status":"BLOCKED","reason":"source pattern changed","expected_occurrences":expected,"actual":text.count(needle)};continue
        folder=output/name;folder.mkdir(parents=True,exist_ok=True);mutant=folder/Path(source).name
        mutant.write_text(text.replace(needle,replacement),encoding="utf-8")
        result=run_bench(suite,folder,(source,mutant));result.update(source=source,mutant_sha256=digest(mutant),replaced=needle,replacement=replacement)
        run=result.get("run")
        if result["compile"]["exit_code"]!=0:result["status"]="COMPILE_ERROR"
        elif run["exit_code"] is None:result["status"]="TIMEOUT"
        elif run["exit_code"]!=0 and "FATAL:" in run["stdout"]:result["status"]="DETECTED"
        elif run["exit_code"]==0:result["status"]="SURVIVED"
        else:result["status"]="RUN_ERROR"
        report["mutations"][name]=result;print(f"{name}: {result['status']}",flush=True)
      report["status"]="PASS" if all(x["status"]=="DETECTED" for x in report["mutations"].values()) else "FAIL"
      if any(not (ROOT/x).is_file() or digest(ROOT/x)!=h for x,h in hashes.items()):report.update(status="STALE",reason="source changed or disappeared during experiment")
    (output/"report.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    return 0 if report["status"]=="PASS" else 1

if __name__=="__main__":sys.exit(main())

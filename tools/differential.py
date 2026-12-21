#!/usr/bin/env python3
"""Compare exact cycle-visible RTL state/events with the independent ISA model."""
from __future__ import annotations
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
from plasm import assemble, DEFAULT_AW
from plmodel import Machine

ROOT=Path(__file__).resolve().parents[1]

def stimulus(pins=255,tx_valid=False,rx_full=False,start=False,stop=False,reset=False,tx_data=0xa5):
    return ((pins&255)<<24)|(bool(tx_valid)<<23)|(bool(rx_full)<<22)|(bool(start)<<21)|(bool(stop)<<20)|(bool(reset)<<19)|((tx_data&255)<<8)

def case(name,source,cycles=160,**kw):
    words=assemble(source,aw=kw.get("aw",DEFAULT_AW))[0] if isinstance(source,str) else source
    fn=kw.pop("stim",lambda c:stimulus(start=c==0,tx_valid=True))
    return {"name":name,"words":words,"stimuli":[fn(c) for c in range(cycles)],**kw}

def corpus():
    cases=[]
    cases.append(case("halt","HALT"))
    cases.append(case("output_open_drain","PINS 3, 3, 3\nPINS 1, 0, 1\nPINS 3, 0, 0\nHALT",owner=3,od=3))
    cases.append(case("nested_loops","LDI Y, 3\nouter: LDI X, 4\ninner: IN LSB, 2\nJMP LOOP, inner\nJMP YLOOP, outer\nPUSH\nHALT"))
    for mode in ("LOW","HIGH","RISE","FALL"):
        cases.append(case(f"wait_{mode.lower()}",f"WAIT {mode}, 0, 5\nHALT",stim=lambda c:stimulus(pins=(0 if c<7 else 255),start=c==0)))
    cases.append(case("wait_timeout_tie","WAIT RISE, 0, 5\nHALT",stim=lambda c:stimulus(pins=1 if c>=7 else 0,start=c==0)))
    cases.append(case("wait_timeout","WAIT RISE, 0, 5\nHALT",stim=lambda c:stimulus(pins=1,start=c==0)))
    cases.append(case("pull_timeout_tie","PULL 5\nOUT MSB, 1\nHALT",stim=lambda c:stimulus(start=c==0,tx_valid=c>=7)))
    cases.append(case("pull_timeout","PULL 5\nHALT",stim=lambda c:stimulus(start=c==0)))
    cases.append(case("push_full","LDI ISR, 42\nPUSH\nHALT",stim=lambda c:stimulus(start=c==0,rx_full=True)))
    cases.append(case("deadline_wrap","MARK\nSTAGE 3, 2, 3\nCOMMIT_AT 12\nWAIT_AT 8\nHALT",time_base=0xfffffa))
    cases.append(case("late_deadline","MARK\nNOP\nSTAGE 1, 1, 1\nCOMMIT_AT 5\nHALT"))
    cases.append(case("missing_stage","COMMIT_AT 20\nHALT"))
    cases.append(case("double_stage","STAGE 1, 1, 1\nSTAGE 1, 0, 1\nHALT"))
    cases.append(case("unauthorized_output","OUT LSB, 2\nHALT",owner=1))
    cases.append(case("invalid_fetch","NOP\nHALT",valid={0}))
    cases.append(case("illegal_reserved",[0x30000008,0]))
    for word in (0xf1000001,0xf1010000,0xf2000100,0xf3000000,0xff000000):
        cases.append(case(f"illegal_f_{word:08x}",[word,0]))
    cases.append(case("receive_transform","SAMPLE\nXOR ISR, 165\nMOV OSR, ISR\nXOR ISR, 165\nPUSH\nLDI X, 8\nbits: OUT LSB, 1\nJMP LOOP, bits\nHALT",
                      stim=lambda c:stimulus(start=c==0,pins=0x3c),owner=2))
    cases.append(case("addressed_branch","SAMPLE\nXOR ISR, 66\nJMP NONZERO, reject\nLDI ISR, 165\nMOV OSR, ISR\nOUT MSB, 1\nHALT\nreject: HALT",
                      stim=lambda c:stimulus(start=c==0,pins=66),owner=2))
    cases.append(case("high_address_branch",[0x500000ff]+[0xf0000000]*254+[0]))
    cases.append(case("stop_cancels","STAGE 1, 1, 1\nCOMMIT_AT 100\nHALT",stim=lambda c:stimulus(start=c==0,stop=c==10)))
    cases.append(case("start_while_running","DELAY 100\nHALT",stim=lambda c:stimulus(start=c in (0,8))))
    cases.append(case("reset_cancels","STAGE 1, 1, 1\nCOMMIT_AT 100\nHALT",stim=lambda c:stimulus(start=c in (0,20),reset=c==10)))
    cases.append(case("straight_line", "PINS 1, 1, 1\nPINS 1, 0, 1\n" * 16 + "HALT", owner=1))
    cases.append(case("redirect_over_unloaded", [0x50000002,0,0], valid={0,2}))
    cases.append(case("immediate_scheduled", "WAIT_AT 2\nWAIT_AT 2\nHALT"))
    cases.append(case("cancel_exec_restart", "NOP\nPUSH\nHALT", cycles=24,
                      stim=lambda c:stimulus(start=c in (0,8,11,16),stop=c==3,reset=c==14)))
    for aw in (6,8):
        last=(1<<aw)-1
        for name,word in (("pins",0x10010101),("push",0x80000000),("pull",0x90000005),("stage",0xc0010101),("wait",0x70000005),("mov",0xf1000000),("xor",0xf20000a5),("branch_false",0x51000000),("branch_taken",0x50000000)):
            cases.append(case(f"last_slot_aw{aw}_"+name,[0]*last+[word],start_pc=last,aw=aw))
    for byte in (0,0xa6,255):
        source=(ROOT/"programs"/"uart_tx.plasm").read_text()
        cases.append(case(f"uart_tx_{byte:02x}",source,cycles=3600,owner=1,stim=lambda c,b=byte:stimulus(start=c==0,tx_valid=True,tx_data=b)))
    for mode in range(4):
        cases.append(case(f"spi_mode{mode}",(ROOT/"programs"/f"spi_mode{mode}.plasm").read_text(),cycles=450,
                          owner=11,stim=lambda c:stimulus(start=c==0,tx_valid=True,pins=(c//13)&255)))
    for name,address in (("uart_echo",None),("uart_transform",None),("uart_addressed",0x42)):
        for byte in (0,0xa6,255):
            request=[byte] if address is None else [address,byte]
            def rx(c,data=request):
                index=(c-50)//347
                if index<0 or index>=10*len(data):pin=1
                else:
                    frame,bit=divmod(index,10)
                    pin=0 if bit==0 else 1 if bit==9 else (data[frame]>>(bit-1))&1
                return stimulus(start=c==0,pins=254|pin)
            cases.append(case(f"{name}_{byte:02x}",(ROOT/"programs"/(name+".plasm")).read_text(),cycles=11000,owner=2,stim=rx))
    for name, cycles in (("usb_ls_data0_tx", 1600), ("eth10_tx_frame", 2400)):
        source = (ROOT / "programs" / f"{name}.plasm").read_text()
        cases.append(case(name, source, cycles=cycles, owner=3, shifter=True))
    partial = ("SYMCFG 0, 3, 1, 3\nSYMCFG 1, 3, 2, 3\nSYMDIV 1\n"
               "SYMOUT 17\n.word 0x44444444\n.word 0\nPINS 3, 3, 3\nHALT")
    cases.append(case("shifter_div1", partial, owner=3, shifter=True))
    cases.append(case("shifter_open_drain", partial, owner=3, od=1, shifter=True))
    cases.append(case("shifter_unloaded", partial, owner=3, shifter=True, valid={0,1,2,3,4,6,7}))
    for action in ("stop", "start", "reset"):
        def abort(c, action=action):
            pulses = {"start": c == 0 or c == 50}
            if c == 23:
                pulses[action] = True
            return stimulus(**pulses)
        cases.append(case(f"shifter_{action}_abort", partial, owner=3, shifter=True, stim=abort))
    for seed in range(24):
        rng=random.Random(seed)
        lines=[]
        for block in range(8):
            choice=rng.randrange(8)
            if choice==0:lines += [f"LDI OSR, {rng.randrange(256)}",f"OUT {'MSB' if rng.randrange(2) else 'LSB'}, {rng.randrange(8)}"]
            elif choice==1:lines += [f"LDI X, {rng.randrange(1,5)}",f"loop_{block}: IN MSB, {rng.randrange(8)}",f"JMP LOOP, loop_{block}"]
            elif choice==2:lines += ["MARK",f"STAGE 255, {rng.randrange(256)}, 255",f"COMMIT_AT {rng.randrange(8,24)}"]
            elif choice==3:lines += [f"DELAY {rng.randrange(1,12)}","SAMPLE","PUSH"]
            elif choice==4:lines += [f"WAIT {'HIGH' if rng.randrange(2) else 'LOW'}, {rng.randrange(8)}, {rng.randrange(3,12)}"]
            elif choice==5:lines += [f"JMP PINHIGH, {rng.randrange(8)}, skip_{block}",f"PINS 255, {rng.randrange(256)}, 255",f"skip_{block}: NOP"]
            elif choice==6:lines += ["PULL 7",f"OUT LSB, {rng.randrange(8)}"]
            else:lines += ["SAMPLE",f"XOR ISR, {rng.randrange(256)}","MOV OSR, ISR",f"OUT MSB, {rng.randrange(8)}"]
        lines.append("HALT")
        stim_rng=random.Random(seed+1000)
        stim_words=[stimulus(start=c==0,pins=stim_rng.randrange(256),tx_valid=c%9>=2,
                             rx_full=c%29==12,tx_data=seed*7&255) for c in range(500)]
        cases.append({"name":f"seed_{seed:02d}","words":assemble("\n".join(lines))[0],"stimuli":stim_words,"seed":seed})
    return cases

def expected(case, *, l1=False):
    m=Machine(case["words"],owner=case.get("owner",255),open_drain=case.get("od",0),
              time_base=case.get("time_base",0),valid=case.get("valid"),aw=case.get("aw",DEFAULT_AW))
    rows=[]
    for c,s in enumerate(case["stimuli"]):
        m.tx.clear()
        if s&(1<<23):m.tx.append((s>>8)&255)
        # This adapter drives stopped-lane mode directly (no host transport).
        m.l1_config = l1
        m.shifter_config = case.get("shifter", False)
        event=m.step(s>>24,start=bool(s&(1<<21)),stop=bool(s&(1<<20)),reset=bool(s&(1<<19)),
                     start_pc=case.get("start_pc",0),rx_full=bool(s&(1<<22)))
        row={"cycle":c,"time":(case.get("time_base",0)+c)&0xffffff,"pins_in":s>>24,
             "pins":m.pins,"oe":m.oe,"fault":m.fault,"running":int(m.running),"done":int(m.done),
             "event_valid":int(event is not None),"tx_pop":int(event is not None and event.kind==4),
             "rx_push":int(event is not None and event.kind==3)}
        if event is not None:row.update(event_kind=event.kind,event_data=event.data,event_time=event.time)
        if row["rx_push"]:row["rx_data"]=event.data
        rows.append(row)
    return rows

def compare_rows(actual, predictions):
    """Compare cycle-tagged samples, including the location of every transition."""
    mismatches = []
    if len(actual) != len(predictions):
        mismatches.append({"rows": len(actual), "expected_rows": len(predictions)})
    for observed, want in zip(actual, predictions):
        for key, value in want.items():
            raw = observed.get(key)
            try:
                got = int(raw)
            except (TypeError, ValueError):
                got = raw
            if got != value:
                mismatches.append({"cycle": want["cycle"], "field": key, "rtl": got, "model": value})
                if len(mismatches) >= 10:
                    return mismatches
    return mismatches


def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--tool-dir",type=Path)
    p.add_argument("--build-dir",type=Path,default=ROOT/"build"/"differential")
    p.add_argument("--case",help="run just one named case")
    a=p.parse_args();a.build_dir.mkdir(parents=True,exist_ok=True)
    env=os.environ.copy();td=a.tool_dir or ROOT.parents[1]/"work"/"tools"/"oss-cad-suite"
    if td.is_dir():env["PATH"]=os.pathsep.join([str(td/"bin"),str(td/"lib"),env.get("PATH","")])
    iv=shutil.which("iverilog",path=env["PATH"]);vvp=shutil.which("vvp",path=env["PATH"])
    if not iv or not vvp:p.exit(2,"iverilog/vvp missing; configure --tool-dir\n")
    executables={}
    for aw in (6,8):
        executables[aw]=a.build_dir/f"trace_aw{aw}.vvp"
        subprocess.run([iv,"-g2012","-s","tb_model_trace",f"-Ptb_model_trace.IMEM_AW={aw}","-o",str(executables[aw]),"src/pl_engine.v","verification/tb_model_trace.sv"],cwd=ROOT,env=env,check=True,capture_output=True,text=True)
    results=[]
    cases = [item for item in corpus() if not a.case or item["name"] == a.case]
    for item, l1 in ((item, mode) for item in cases for mode in (False, True)):
        name=item["name"]
        label=f"{name}-l{int(l1)}"
        folder=a.build_dir/label;folder.mkdir(exist_ok=True)
        program=folder/"program.hex";stim=folder/"stimuli.hex";trace=folder/"rtl.csv";valid=folder/"valid.hex"
        aw=item.get("aw",DEFAULT_AW);depth=1<<aw
        program.write_text("".join(f"{w:08x}\n" for w in item["words"]+[0]*(depth-len(item["words"]))))
        stim.write_text("".join(f"{s:08x}\n" for s in item["stimuli"]))
        valid_set=item.get("valid",set(range(len(item["words"]))))
        valid.write_text("".join(f"{int(i in valid_set):x}\n" for i in range(depth)))
        argv=[vvp,str(executables[aw]),f"+PROGRAM={program}",f"+STIMULI={stim}",f"+TRACE={trace}",f"+VALID={valid}",
              f"+CYCLES={len(item['stimuli'])}",f"+TIME_BASE={item.get('time_base',0)}",f"+OWNER={item.get('owner',255)}",
              f"+OD={item.get('od',0)}",f"+START_PC={item.get('start_pc',0)}",f"+L1={int(l1)}",f"+SHIFTER={int(item.get('shifter', False))}"]
        run=subprocess.run(argv,cwd=ROOT,env=env,capture_output=True,text=True,timeout=60)
        mismatches=[]
        if run.returncode: mismatches.append({"run_error":run.stdout+run.stderr})
        else:
            actual=list(csv.DictReader(trace.open()))
            predictions=expected(item, l1=l1)
            mismatches = compare_rows(actual, predictions)
        result={"case":name,"l1":l1,"shifter":item.get("shifter",False),"status":"FAIL" if mismatches else "PASS","cycles":len(item["stimuli"]),"address_width":aw,
                "program_sha256":digest(program),"stimuli_sha256":digest(stim),"mismatches":mismatches}
        results.append(result);print(result["status"],label)
        if mismatches:print(json.dumps(mismatches,indent=2))
    paths=["src/pl_engine.v","verification/tb_model_trace.sv","tools/plmodel.py","tools/plasm.py","tools/differential.py"]
    versions = {}
    for tool in (iv, vvp):
        version = subprocess.run([tool, "-V"], env=env, capture_output=True, text=True, check=True)
        versions[Path(tool).name] = (version.stdout or version.stderr).splitlines()[0]
    report={"status":"PASS" if results and all(r["status"]=="PASS" for r in results) else "FAIL",
            "evidence_level":"cycle-by-cycle RTL/reference-model differential simulation",
            "tools": versions,
            "sources_sha256":{s:digest(ROOT/s) for s in paths},"cases":results,
            "cycles_compared":sum(r["cycles"] for r in results),
            "scope":"already-synchronized digital pins; no physical timing, analog, or silicon claims"}
    (a.build_dir/"report.json").write_text(json.dumps(report,indent=2)+"\n")
    print(report["status"],len(results),"cases",report["cycles_compared"],"cycles")
    return 0 if report["status"]=="PASS" else 1

if __name__=="__main__":raise SystemExit(main())

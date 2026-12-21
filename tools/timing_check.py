#!/usr/bin/env python3
"""Conservative bounded ISA timing exploration with explicit environment assumptions.

This is an internal-cycle checker, not a protocol/electrical compliance certificate.
Unknown pin/data branches are explored both ways. No external wait is silently
assumed immediate. Unsupported/unbounded paths return 'unproven', never 'pass'.
"""
from __future__ import annotations
import argparse
from dataclasses import dataclass, replace
import json
from pathlib import Path
from plasm import assemble, read_hex, decode, AssemblyError, validate_aw, DEFAULT_AW

@dataclass(frozen=True)
class State:
    pc:int=0
    x:int=0
    y:int=0
    isr:int|None=0
    age_lo:int=2
    age_hi:int=2
    time_lo:int=2
    time_hi:int=2
    staged:bool=False
    steps:int=0
    symbol_period:int=1

def analyze(words, *, aw=DEFAULT_AW, owner=255, tx_ready_max=None, wait_ready_max=None,
            rx_space=False, l1=False, shifter=False, max_states=50_000, max_steps=10_000):
    validate_aw(aw)
    if len(words)>1<<aw:
        return {"status":"error","issues":[{"kind":"error","pc":0,
                "message":f"image has {len(words)} words; physical store holds {1<<aw}"}],
                "scope":"input image rejected before timing analysis"}
    pending=[State()]
    issues=[]; exits=[]; visited=0
    assumptions={"tx_ready_max_cycles":tx_ready_max,"pin_wait_ready_max_cycles":wait_ready_max,
                 "rx_space_at_every_push":rx_space,"pin_ownership_mask":owner}
    if l1:
        assumptions["l1"] = True
    if shifter:
        assumptions["shifter"] = True
    def issue(kind,s,message):
        issues.append({"kind":kind,"pc":s.pc,"message":message,"path_steps":s.steps})
    def forward(s,lo=0,hi=0,*,refetch=False,**changes):
        cadence = 1 if l1 and not refetch else 2
        return replace(s,pc=s.pc+1,age_lo=s.age_lo+lo+cadence,age_hi=s.age_hi+hi+cadence,
                       time_lo=s.time_lo+lo+cadence,time_hi=s.time_hi+hi+cadence,steps=s.steps+1,**changes)
    while pending:
        s=pending.pop(); visited+=1
        if visited>max_states:
            issue("unproven",s,"state exploration limit reached"); break
        if s.steps>=max_steps:
            issue("unproven",s,"path step limit: possible unbounded control flow"); continue
        if not 0<=s.pc<min(len(words),1<<aw):
            issue("error",s,"path fetches outside loaded program"); continue
        try: d=decode(words[s.pc],aw,shifter=shifter)
        except AssemblyError as exc:
            issue("error",s,str(exc)); continue
        op=d["op"]
        if op=="HALT":
            exits.append({"cycles_min":s.time_lo,"cycles_max":s.time_hi,"instructions":s.steps+1}); continue
        if s.pc==(1<<aw)-1 and op!="JMP":
            issue("error",s,"noncontrol instruction in last physical word faults before effects"); continue
        if op in ("PINS","STAGE","SYMCFG") and d["mask"] & ~owner or op=="OUT" and not owner&(1<<d["pin"]):
            issue("error",s,"program writes a pin outside its configured ownership"); continue
        if op=="SYMDIV":
            pending.append(forward(s,symbol_period=d["ticks"]))
        elif op=="SYMOUT":
            resume = s.pc + 1 + (d["count"] + 15) // 16
            if resume >= 1 << aw:
                issue("error",s,"symbol stream resume falls outside physical store"); continue
            if resume >= len(words):
                issue("error",s,"symbol stream data or resume instruction is unloaded"); continue
            duration = 2 + d["count"] * s.symbol_period
            pending.append(replace(forward(s,duration,duration,refetch=True),pc=resume))
        elif op=="LDI":
            changes={1:{"x":d["value"]},2:{"isr":d["value"]},3:{"y":d["value"]}}.get(d["reg"],{})
            pending.append(forward(s,**changes))
        elif op=="JMP":
            c=d["cond"]
            if c in (1,6):
                field="x" if c==1 else "y"; val=getattr(s,field)
                if s.pc==(1<<aw)-1 and val<=1:
                    issue("error",s,"conditional branch falls off physical store"); continue
                ns=forward(s,refetch=val>1,**{field:max(0,val-1)})
                pending.append(replace(ns,pc=d["target"] if val>1 else s.pc+1))
            elif c==0:
                pending.append(replace(forward(s,refetch=True),pc=d["target"]))
            elif c in (4,5) and s.isr is not None:
                take=(s.isr==0) if c==4 else (s.isr!=0)
                if s.pc==(1<<aw)-1 and not take:
                    issue("error",s,"conditional branch falls off physical store"); continue
                pending.append(replace(forward(s,refetch=take),pc=d["target"] if take else s.pc+1))
            else:
                if s.pc==(1<<aw)-1:
                    issue("error",s,"one branch outcome falls off physical store")
                    pending.append(replace(forward(s,refetch=True),pc=d["target"]))
                else:
                    pending.extend([forward(s),replace(forward(s,refetch=True),pc=d["target"])])
        elif op=="DELAY":
            pending.append(forward(s,d["ticks"],d["ticks"],refetch=True))
        elif op=="MARK":
            ns = forward(replace(s,age_lo=0,age_hi=0))
            pending.append(ns)
        elif op in ("IN","SAMPLE"):
            pending.append(forward(s,isr=None))
        elif op=="XOR":
            pending.append(forward(s,isr=None if s.isr is None else s.isr^d["value"]))
        elif op=="STAGE":
            if s.staged: issue("error",s,"second STAGE without consuming previous update")
            else: pending.append(forward(s,staged=True))
        elif op in ("WAIT_AT","COMMIT_AT"):
            if op=="COMMIT_AT" and not s.staged:
                issue("error",s,"COMMIT_AT has no staged update"); continue
            if s.age_hi>=0x800000:
                issue("error",s,"anchor may have expired"); continue
            if s.age_hi>d["ticks"]:
                issue("error",s,f"deadline {d['ticks']} cycles; path arrives in [{s.age_lo},{s.age_hi}]"); continue
            ns=forward(s,d["ticks"]-s.age_hi,d["ticks"]-s.age_lo,refetch=True)
            pending.append(replace(ns,age_lo=2,age_hi=2,staged=False if op=="COMMIT_AT" else s.staged))
        elif op in ("WAIT","PULL"):
            bound=wait_ready_max if op=="WAIT" else tx_ready_max
            if bound is None:
                issue("unproven",s,f"{op} requires an explicit external service/event bound"); continue
            minimum=1 if op=="WAIT" and d["mode"]>=2 else 0
            if not minimum<=bound<=d["ticks"]:
                issue("error",s,f"assumed completion {bound} outside [{minimum},{d['ticks']}]"); continue
            ns=forward(s,minimum,bound,refetch=True)
            if op=="WAIT": ns=replace(ns,age_lo=2,age_hi=2)
            pending.append(ns)
        elif op=="PUSH":
            if not rx_space:
                issue("unproven",s,"PUSH requires RX capacity or service assumption"); continue
            pending.append(forward(s,isr=0))
        else:
            pending.append(forward(s))
    status="error" if any(i["kind"]=="error" for i in issues) else "unproven" if issues or not exits else "bounded_under_assumptions"
    return {"status":status,"scope":"internal clock cycles only; excludes analog/pad timing and protocol compliance",
            "assumptions":assumptions,"explored_states":visited,"halting_paths":len(exits),
            "cycles_min":min((x["cycles_min"] for x in exits),default=None),
            "cycles_max":max((x["cycles_max"] for x in exits),default=None),
            "issues":issues,"limits":{"states":max_states,"steps_per_path":max_steps}}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("program",type=Path);p.add_argument("--aw",type=int,default=DEFAULT_AW)
    p.add_argument("--owner",type=lambda s:int(s,0),default=255)
    p.add_argument("--tx-ready-max",type=int);p.add_argument("--wait-ready-max",type=int)
    p.add_argument("--l1",action="store_true",help="analyze opt-in L1 cadence")
    p.add_argument("--shifter",action="store_true",help="analyze opt-in symbol playback")
    p.add_argument("--rx-space",action="store_true");p.add_argument("--output",type=Path)
    a=p.parse_args()
    words=read_hex(a.program) if a.program.suffix==".hex" else assemble(a.program.read_text(),a.aw)[0]
    report=analyze(words,aw=a.aw,owner=a.owner,tx_ready_max=a.tx_ready_max,wait_ready_max=a.wait_ready_max,rx_space=a.rx_space,l1=a.l1,shifter=a.shifter)
    text=json.dumps(report,indent=2)+"\n"
    if a.output: a.output.write_text(text)
    print(text,end="")
    raise SystemExit(0 if report["status"]=="bounded_under_assumptions" else 1)

if __name__=="__main__":main()

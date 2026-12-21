#!/usr/bin/env python3
"""Independent cycle interpreter derived from docs/architecture.md, not RTL.

The model accepts already synchronized pins. It does not model analog pads,
metastability, or host transport. One step is one global clock edge.
"""
from __future__ import annotations
from collections import deque
from dataclasses import dataclass
from plasm import decode, AssemblyError, validate_aw, DEFAULT_AW

MASK = (1 << 24)-1
HALF = 1 << 23

@dataclass(frozen=True)
class Event:
    cycle: int
    time: int
    kind: int
    data: int
    pins: int
    oe: int

@dataclass
class SymbolStream:
    remaining: int
    address: int
    resume_pc: int
    next_symbol: int
    shift: int = 0
    left: int = 0


class Machine:
    def __init__(self, words, *, aw=DEFAULT_AW, owner=255, open_drain=0, time_base=0, valid=None, l1=False, shifter=False):
        validate_aw(aw)
        self.words = list(words)
        if len(self.words)>1<<aw:
            raise AssemblyError("model program exceeds physical instruction store")
        self.aw = aw
        self.owner = owner & 255
        self.open_drain = open_drain & 255
        self.time_base = time_base & MASK
        self.valid = set(range(len(words))) if valid is None else set(valid)
        self.cycle = 0
        self.tx = deque()
        self.rx = []
        self.events = []
        self.reset()
        self.l1_config = bool(l1)
        self.shifter_config = bool(shifter)

    @property
    def time(self):
        return (self.cycle+self.time_base)&MASK

    def reset(self):
        self.running = False
        self.done = False
        self.fault = 0
        self.pc = 0
        self.osr = self.isr = self.x = self.y = 0
        self.pins = self.oe = 0
        self.anchor = 0
        self.anchor_expired = False
        self.staged = None
        self.pending = None
        self.l1_config = self.l1 = False
        self.shifter_config = self.shifter = False
        self.init_symbols()
        self.read_result = None
        self.next_exec = None
        self.last_event = None

    def init_symbols(self):
        self.symbol_states = [(0, 0, 0)] * 4
        self.symbol_period = 1
        self.stream = None

    def event(self, kind, data):
        self.last_event = Event(self.cycle,self.time,kind,data&255,self.pins,self.oe)
        # There is one observable trace port per edge. A fault later in this
        # architectural action supersedes an intermediate update on that edge.
        if self.events and self.events[-1].cycle==self.cycle:
            self.events[-1]=self.last_event
        else:
            self.events.append(self.last_event)

    def fail(self, fault):
        self.fault = fault
        self.running = False
        self.oe = 0
        self.pending = self.staged = self.stream = None
        self.read_result = None
        self.event(15,fault)

    def refresh_anchor(self):
        self.anchor = self.time
        self.anchor_expired = False

    def advance(self, target=None, *, sequential=False):
        dest = self.pc+1 if target is None else target
        if not 0 <= dest < 1<<self.aw:
            self.fail(2)
            return
        self.pc = dest
        self.next_exec = self.cycle+(1 if self.l1 and sequential else 2)
        self.pending = None

    def read(self, address):
        word = self.words[address] if address in self.valid and address < len(self.words) else None
        return address, word

    def drive(self, mask, value, enable, *, trace=True):
        if mask & ~self.owner:
            self.fail(3)
            return False
        physical = value & ~self.open_drain
        enables = enable & ~(value & self.open_drain)
        self.pins = (self.pins & ~mask) | (physical & mask)
        self.oe = (self.oe & ~mask) | (enables & mask)
        if trace:
            self.event(1,self.pins)
        return True

    def step_symbols(self):
        stream = self.stream
        if self.cycle != stream.next_symbol:
            return
        if not stream.remaining:
            self.stream = None
            self.event(1, self.pins)
            self.advance(stream.resume_pc)
            return
        if not stream.left:
            _, word = self.read(stream.address)
            if word is None:
                self.fail(2)
                return
            stream.shift = word
            stream.address += 1
            stream.left = 16
        if self.drive(*self.symbol_states[stream.shift & 3], trace=False):
            stream.shift >>= 2
            stream.left -= 1
            stream.remaining -= 1
            stream.next_symbol += self.symbol_period

    def wait_matches(self,pins):
        p = self.pending
        value = (pins>>p["pin"])&1
        mode = p["mode"]
        result = (value == mode) if mode<2 else (p["last"] == (mode==3) and value == (mode==2))
        p["last"] = value
        return result

    def complete_wait(self,pins):
        kind = self.pending["kind"]
        if kind == "WAIT":
            self.refresh_anchor(); self.event(2,pins)
        elif kind == "PULL":
            self.osr = self.tx.popleft(); self.event(4,self.osr)
        elif kind in ("WAIT_AT", "COMMIT_AT"):
            self.refresh_anchor()
            if kind == "COMMIT_AT":
                staged = self.staged
                self.staged = None
                if not self.drive(*staged): return
        self.advance()

    def step(self, pins=255, *, start=False, stop=False, reset=False, start_pc=0, rx_full=False):
        self.last_event = None
        self.done = False
        if reset:
            self.reset()
        elif stop:
            self.running=False; self.oe=0; self.pending=self.staged=self.stream=None
            self.read_result=None
        elif start:
            if self.running:
                self.fail(10)
            else:
                self.running=True; self.fault=0; self.pc=start_pc
                self.l1=self.l1_config; self.read_result=None
                self.shifter=self.shifter_config
                self.init_symbols()
                self.osr=self.isr=self.x=self.y=0
                self.pins=self.oe=0; self.pending=self.staged=None
                self.refresh_anchor(); self.next_exec=self.cycle+2
        elif self.running:
            if ((self.time-self.anchor)&MASK) >= HALF:
                self.anchor_expired=True
            if self.stream:
                self.step_symbols()
            elif self.pending:
                kind=self.pending["kind"]
                due=self.time==self.pending["expires"]
                if kind=="WAIT" and self.wait_matches(pins):
                    self.complete_wait(pins)
                elif kind=="PULL" and self.tx:
                    self.complete_wait(pins)
                elif due:
                    if kind=="WAIT": self.fail(4)
                    elif kind=="PULL": self.fail(6)
                    else: self.complete_wait(pins)
            elif self.l1:
                executing = self.cycle == self.next_exec
                if executing:
                    # Sample the successor address before execute can change PC.
                    successor = self.read(self.pc+1) if self.pc < (1<<self.aw)-1 else None
                    self.execute(pins,rx_full)
                    self.read_result = successor if self.running and self.next_exec == self.cycle+1 else None
                else:
                    self.read_result = self.read(self.pc)
            elif self.cycle==self.next_exec:
                self.execute(pins,rx_full)
        self.cycle += 1
        return self.last_event

    def execute(self,pins,rx_full):
        response = self.read_result if self.l1 else self.read(self.pc)
        if response is None or response[0] != self.pc or response[1] is None:
            self.fail(2); return
        try: d=decode(response[1],self.aw,shifter=self.shifter)
        except AssemblyError:
            self.fail(1); return
        op=d["op"]
        if self.pc==(1<<self.aw)-1 and op not in ("HALT","JMP"):
            self.fail(2); return
        if op=="HALT":
            self.running=False; self.done=True; self.oe=0; self.staged=None
            self.event(5,0)
            return
        if op=="PINS":
            if not self.drive(d["mask"],d["value"],d["enable"]): return
        elif op=="SYMCFG":
            if d["mask"] & ~self.owner:
                self.fail(3)
                return
            self.symbol_states[d["index"]] = d["mask"], d["value"], d["enable"]
        elif op=="SYMDIV":
            self.symbol_period = d["ticks"]
        elif op=="SYMOUT":
            resume = self.pc + 1 + (d["count"] + 15) // 16
            if resume >= 1 << self.aw:
                self.fail(2)
                return
            self.stream = SymbolStream(d["count"], self.pc + 1, resume, self.cycle + 2)
            self.read_result = None
            return
        elif op=="LDI":
            setattr(self,("osr","x","isr","y")[d["reg"]],d["value"])
        elif op=="MOV":
            self.osr=self.isr
        elif op=="XOR":
            self.isr^=d["value"]
        elif op=="OUT":
            bit=(self.osr>>(7 if d["msb"] else 0))&1
            mask=1<<d["pin"]
            if not self.drive(mask,bit<<d["pin"],mask): return
            self.osr=((self.osr<<1)&255) if d["msb"] else self.osr>>1
        elif op=="IN":
            bit=(pins>>d["pin"])&1
            self.isr=((self.isr<<1)|bit)&255 if d["msb"] else (self.isr>>1)|(bit<<7)
        elif op=="JMP":
            c=d["cond"]
            take = (c==0 or c==2 and not ((pins>>d["pin"])&1) or c==3 and ((pins>>d["pin"])&1)
                    or c==4 and self.isr==0 or c==5 and self.isr!=0)
            if c in (1,6):
                reg="x" if c==1 else "y"
                val=getattr(self,reg)
                take=val>1
                if self.pc==(1<<self.aw)-1 and not take:
                    self.fail(2); return
                setattr(self,reg,val-1 if take else 0)
            if self.pc==(1<<self.aw)-1 and not take:
                self.fail(2); return
            self.advance(d["target"] if take else None, sequential=not take)
            return
        elif op in ("DELAY","WAIT","PULL"):
            self.pending={"kind":op,"expires":(self.time+d["ticks"])&MASK}
            if op=="WAIT":
                self.pending.update(mode=d["mode"],pin=d["pin"],last=(pins>>d["pin"])&1)
                if d["mode"]<2 and self.wait_matches(pins): self.complete_wait(pins)
            elif op=="PULL" and self.tx:
                self.complete_wait(pins)
            return
        elif op=="PUSH":
            if rx_full: self.fail(5); return
            self.rx.append((self.time,self.isr)); self.event(3,self.isr); self.isr=0
        elif op=="MARK": self.refresh_anchor()
        elif op=="STAGE":
            if self.staged is not None: self.fail(9); return
            if d["mask"] & ~self.owner: self.fail(3); return
            self.staged=(d["mask"],d["value"],d["enable"])
        elif op in ("WAIT_AT","COMMIT_AT"):
            if op=="COMMIT_AT" and self.staged is None: self.fail(8); return
            if self.anchor_expired: self.fail(11); return
            elapsed=(self.time-self.anchor)&MASK
            if elapsed>d["ticks"]: self.fail(7); return
            self.pending={"kind":op,"expires":(self.anchor+d["ticks"])&MASK}
            if elapsed==d["ticks"]: self.complete_wait(pins)
            return
        elif op=="SAMPLE": self.isr=pins&255
        self.advance(sequential=True)

    def run(self, *, tx=(), pins=None, max_cycles=1_000_000, rx_capacity=8):
        self.tx.extend(tx)
        self.step(start=True)
        while self.running and self.cycle<max_cycles:
            observed=255 if pins is None else pins(self)
            self.step(observed,rx_full=len(self.rx)>=rx_capacity)
        if self.running:
            raise TimeoutError(f"model did not halt within {max_cycles} cycles")
        return self.events

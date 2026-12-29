#!/usr/bin/env python3
"""Clock-by-clock checks of the symbolic adapter against the concrete model."""

import argparse
from collections import deque
from dataclasses import fields, is_dataclass
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import random
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from differential import case, corpus, stimulus
from plasm import assemble
from plmodel import Machine
from plproof_bits import BDD, Fork, Word, equal, resolved
from plproof_model import SymbolicMachine


def check_bdd():
    bdd = BDD()
    a, b, c = (bdd.variable(name) for name in ("a", "b", "c"))
    ab = bdd.apply("&", a, b)
    disjunction = bdd.apply("|", ab, c)
    equivalent = bdd.apply("&", bdd.apply("|", a, c), bdd.apply("|", b, c))
    assert disjunction == equivalent, "BDD canonical distributive law"
    for op, reference in (("&", int.__and__), ("|", int.__or__), ("^", int.__xor__)):
        node = bdd.apply(op, disjunction, a)
        for values in product(range(2), repeat=3):
            ai, bi, ci = values
            assert bdd.evaluate(node, values) == reference(ai & bi | ci, ai), "BDD truth table"
    for condition in (1, a, bdd.invert(a), ab):
        for node in (a, b, c, disjunction):
            bdd.condition = condition
            allowed = [v for v in product(range(2), repeat=3) if bdd.evaluate(condition, v)]
            yes = [v for v in allowed if bdd.evaluate(node, v)]
            no = [v for v in allowed if not bdd.evaluate(node, v)]
            try:
                selected = bdd.select(node)
            except Fork as fork:
                universe = list(product(range(2), repeat=3))
                assert yes and no, "unnecessary split"
                assert [v for v in universe if bdd.evaluate(fork.yes, v)] == yes, "lost true path condition"
                assert [v for v in universe if bdd.evaluate(fork.no, v)] == no, "lost false path condition"
            else:
                assert bool(yes) == selected and bool(no) != selected, "BDD dropped branch"
    x = Word(bdd, (a, b, c, 0, 0, 0, 0, 0))
    for values in product(range(2), repeat=3):
        assert resolved(x ^ 0x5a, values) == resolved(x, values) ^ 0x5a, "symbolic byte XOR"


class Valuation:
    """Independent concrete assignment with reusable symbolic byte shapes."""

    def __init__(self):
        self.bdd = BDD()
        self.a = self.bdd.byte("pins")
        self.b = self.bdd.byte("tx")
        self.pin_seed, self.tx_seed = 0xa5, 0x36
        self.values = tuple((byte >> bit) & 1 for byte in (self.pin_seed, self.tx_seed)
                            for bit in range(8))
        self.cache = {}
        self.pins = tuple(self.a ^ (value ^ self.pin_seed) for value in range(256))
        self.tx = tuple(self.b ^ (value ^ self.tx_seed) for value in range(256))
        self.bdd.condition = self.bdd.apply("&", equal(self.bdd, self.a, self.pin_seed),
                                           equal(self.bdd, self.b, self.tx_seed))

    def concrete(self, value):
        if isinstance(value, Word):
            if value.nodes not in self.cache:
                self.cache[value.nodes] = resolved(value, self.values)
            return self.cache[value.nodes]
        if isinstance(value, (list, tuple, deque)):
            return tuple(map(self.concrete, value))
        if isinstance(value, dict):
            return {k: self.concrete(v) for k, v in value.items()}
        if is_dataclass(value):
            return tuple(self.concrete(getattr(value, f.name)) for f in fields(value))
        return value


FIELDS = ("cycle", "time", "running", "done", "fault", "pc", "osr", "isr", "x", "y",
          "pins", "oe", "anchor", "anchor_expired", "staged", "pending", "l1_config", "l1",
          "shifter_config", "shifter", "symbol_states", "symbol_period", "stream",
          "read_result", "next_exec", "last_event", "tx", "rx")


def run_case(item, l1, shifter):
    valuation = Valuation()
    opts = {"l1": l1, "shifter": shifter}
    opts.update({field: item[field] for field in ("owner", "time_base", "valid", "aw") if field in item})
    opts["open_drain"] = item.get("od", 0)
    concrete = Machine(item["words"], **opts)
    symbolic = SymbolicMachine(item["words"], valuation.bdd, **opts)
    for clock, encoded in enumerate(item["stimuli"]):
        pins = encoded >> 24
        tx = encoded >> 8 & 255
        args = {"start": bool(encoded & (1 << 21)), "stop": bool(encoded & (1 << 20)),
                "reset": bool(encoded & (1 << 19)), "start_pc": item.get("start_pc", 0),
                "rx_full": bool(encoded & (1 << 22))}
        for machine, sampled, byte in ((concrete, pins, tx), (symbolic, valuation.pins[pins], valuation.tx[tx])):
            machine.l1_config = l1
            machine.shifter_config = shifter
            machine.tx.clear()
            if encoded & (1 << 23):
                machine.tx.append(byte)
            event = machine.step(sampled, **args)
            assert event is machine.last_event
        for field in FIELDS:
            actual = valuation.concrete(getattr(symbolic, field))
            expected = valuation.concrete(getattr(concrete, field))
            if actual != expected:
                raise AssertionError(f"{item['name']} L1={l1} Shifter={shifter} "
                                     f"clock {clock} {field}: {actual!r} != {expected!r}")
        # Check the full append/overwrite behavior under this clock's assignment.
        assert len(symbolic.events) == len(concrete.events)
        if symbolic.last_event:
            assert valuation.concrete(symbolic.events[-1]) == valuation.concrete(concrete.events[-1])


def extra_cases():
    files = sorted((ROOT / "programs").rglob("*.plasm"))
    for source in files:
        meta_file = source.with_suffix(".json")
        meta = json.loads(meta_file.read_text()) if meta_file.exists() else {}
        rng = random.Random(source.stem)
        # Pause and restart once, to exercise stopped-mode configuration even
        # for programs whose normal peer is absent in this differential run.
        yield case(str(source.relative_to(ROOT)), source.read_text(), cycles=4096,
                   owner=meta.get("owner", 255), od=meta.get("open_drain", 0),
                   stim=lambda c: stimulus(start=c in (0, 2048), stop=c == 2046,
                                          pins=rng.randrange(256) if c % 11 == 0 else (c // 23) & 255,
                                          tx_valid=True, tx_data=rng.randrange(256)))
    for seed in range(32):
        rng = random.Random(0x16B00 + seed)
        lines = []
        for block in range(12):
            pin, value = rng.randrange(8), rng.randrange(256)
            shift = rng.choice(("LSB", "MSB"))
            ops = (
                (f"LDI OSR, {value}", f"OUT {shift}, {pin}"),
                (f"IN {shift}, {pin}", f"XOR ISR, {value}", "MOV OSR, ISR"),
                ("MARK", f"STAGE {1 << pin}, {value}, {value}", "COMMIT_AT 8"),
                ("SAMPLE", f"JMP NONZERO, skip{block}", "PUSH", f"skip{block}: NOP"),
                (f"PULL {rng.randrange(1, 10)}", f"OUT {shift}, {pin}"),
                (f"LDI Y, {rng.randrange(1, 5)}", f"loop{block}: IN {shift}, {pin}",
                 f"JMP YLOOP, loop{block}"),
            )
            lines.extend(rng.choice(ops))
        lines.append("HALT")
        yield case(f"extra_random_{seed:02d}", "\n".join(lines), cycles=500, od=rng.randrange(256),
                   stim=lambda c: stimulus(start=c in (0, 240), pins=rng.randrange(256),
                                           tx_valid=True, tx_data=rng.randrange(256)))


def skip_check():
    source = ("WAIT RISE, 0, 511\nMARK\nLDI X, 4\nx: DELAY 31\n"
              "STAGE 3, 2, 3\nCOMMIT_AT 47\nJMP LOOP, x\nWAIT LOW, 1, 255\nHALT")
    for l1, shifter, edge in product((False, True), (False, True), (4, 256, 513, 514)):
        opts = dict(l1=l1, shifter=shifter, time_base=0xfffef0)
        words = assemble(source)[0]
        concrete = Machine(words, **opts)
        bdd = BDD()
        symbolic = SymbolicMachine(words, bdd, **opts)
        concrete.step(2, start=True)
        symbolic.step(2, start=True)
        for t in range(1, 1200):
            pins = (2 if t < 900 else 0) | int(t >= edge)
            # Ask about this exact clock with an already applied peer change.
            before_edge = min((e for e in (edge, 900, 1200) if e > t))
            do_step = symbolic.running and (
                t in (edge, 900) or symbolic.next_action(pins, before_edge) <= t)
            event = concrete.step(pins)
            if do_step:
                symbol_event = symbolic.step(pins)
            else:
                symbolic.skip(t + 1)
                symbol_event = None
            assert symbol_event == event, f"silent span hid event at {t}"
            assert symbolic.signature() == concrete_signature(concrete), f"silent span changed state at {t}"


def concrete_signature(machine):
    # Use the adapter's signature on a concrete snapshot only after comparing
    # that signature's clock-to-clock use under the optimized scheduler.
    return SymbolicMachine.signature(machine)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    then = perf_counter()
    check_bdd()
    skip_check()
    results = []
    for item in (*corpus(), *extra_cases()):
        if args.case and item["name"] != args.case:
            continue
        for l1, shifter in product((False, True), repeat=2):
            run_case(item, l1, shifter)
        identity = b"".join(w.to_bytes(4, "big") for w in item["words"])
        stimulus_bytes = b"".join(w.to_bytes(4, "big") for w in item["stimuli"])
        results.append({"case": item["name"], "clocks_per_mode": len(item["stimuli"]),
                        "program_sha256": sha256(identity).hexdigest(),
                        "stimulus_sha256": sha256(stimulus_bytes).hexdigest()})
    if not results:
        parser.error("no matching differential case")
    report = {"status": "PASS", "python": sys.version.split()[0], "modes": [(0,0),(0,1),(1,0),(1,1)],
              "cases": len(results), "runs": 4 * len(results),
              "compared_clocks": 4 * sum(r["clocks_per_mode"] for r in results),
              "silent_span_clocks": 16 * 1199, "seconds": round(perf_counter() - then, 3),
              "sources_sha256": {str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest() for p in
                                 (Path(__file__).resolve(), *(ROOT / "tools" / n for n in
                                    ("plasm.py", "plmodel.py", "differential.py",
                                     "plproof_bits.py", "plproof_model.py")))},
              "results": results}
    if args.output:
        args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(f"PASS {report['runs']} runs, {report['compared_clocks']} compared clocks, "
          f"{report['silent_span_clocks']} silent-span check clocks in {report['seconds']}s")


if __name__ == "__main__":
    main()

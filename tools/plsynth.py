#!/usr/bin/env python3
"""Search clocked single-pin waveform rules for proved Protocol Lab assembly."""

import argparse
from collections import Counter, OrderedDict
from dataclasses import replace
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import sys
from time import perf_counter

from plasm import AssemblyError, assemble
from plmodel import Machine
from plproof_bits import BDD, Limit
from plproof_contracts import Violation
from plproof_peer import Peer
from plprove import State, construct, feedback_after, options, prove, reaction
from plrules import MAX_INTERVAL, fields, input_count, integer, proof_spec, read_rules, validate
import plrules_judge  # Register the waveform rules judge.


class CandidateError(ValueError):
    pass


def point(bounds, rank):
    lo, hi = bounds
    return (lo + hi) // 2 if rank == "middle" else lo if rank == "lower" else hi


def fit(parts, total, rank):
    widths = [point(s["clocks"], rank) for s in parts]
    if total is not None:
        desired = min(total[1], max(total[0], sum(widths)))
        for index, part in reversed(list(enumerate(parts))):
            lo, hi = part["clocks"]
            widths[index] = min(hi, max(lo, widths[index] + desired - sum(widths)))
    return tuple((part["level"], width) for part, width in zip(parts, widths))


def pins(level, pin=0):
    mask = 1 << pin
    return f"{mask}, {level * mask}, {mask}"


def read_carrier(path):
    carrier = json.loads(Path(path).read_text())
    fields(carrier, ("pin", "period", "high", "max_tail"), (), "carrier")
    integer(carrier["pin"], 2, 7, "carrier.pin")
    period = integer(carrier["period"], 12, MAX_INTERVAL, "carrier.period")
    integer(carrier["high"], 6, period - 6, "carrier.high")
    integer(carrier["max_tail"], 1, period, "carrier.max_tail")
    return carrier


class Compiler:
    """Lower sections to a clock grid. Each section enters with anchor T-lead."""

    def __init__(self, rules, structure, lead, rank, launch, carrier, looped=False):
        self.rules = rules
        self.structure = structure
        self.lead = lead
        self.rank = rank
        self.launch = launch
        self.carrier = carrier
        self.looped = looped and not carrier
        self.parity_pin = next(pin for pin in (2, 3) if not carrier or pin != carrier["pin"])
        self.patterns = tuple(fit(cell["segments"], cell.get("total"), rank)
                              for cell in (rules["cells"]["0"], rules["cells"]["1"]))
        self.lines = [
            "; Generated from sampled-clock waveform rules at 40 MHz.",
            f"; {structure}, {lead} clocks setup, {rank} segment durations.",
            "; Legacy cadence. Pin 0 is the protocol output; use external idle bias.",
            "; Exactly the declared FIFO bytes must be preloaded before START.",
        ]
        self.serial = 0
        self.byte = 0

    def label(self, name):
        self.serial += 1
        return f"{name}_{self.serial}"

    def emit(self, *lines):
        self.lines.extend(lines)

    def schedule(self, op, delta):
        if not 0 < delta <= MAX_INTERVAL:
            raise CandidateError("scheduled offset outside instruction range")
        self.emit(f"{op} {delta}")

    def edge(self, at, anchor, update, out=False):
        if self.structure == "staged" and not out:
            self.emit("STAGE " + update)
            self.schedule("COMMIT_AT", at - anchor)
            return at
        self.schedule("WAIT_AT", at - 2 - anchor)
        self.emit(update if out else "PINS " + update)
        return at - 2

    def begin_phase(self, at, anchor, level, width):
        if not (self.carrier and level != self.rules["idle"]):
            mask = 1 << self.carrier["pin"] if self.carrier else 0
            return self.edge(at, anchor, f"{mask | 1}, {level}, {mask | 1}")
        mask = 1 << self.carrier["pin"]
        high, period = self.carrier["high"], self.carrier["period"]
        periods, tail = divmod(width - high, period)
        if periods < 0 or not 0 <= tail <= self.carrier["max_tail"]:
            raise CandidateError("requested mark does not align with carrier tail window")
        anchor = self.edge(at, anchor, f"{mask | 1}, {mask | level}, {mask | 1}")

        def one_period():
            self.schedule("WAIT_AT", high)
            self.emit(f"PINS {mask}, 0, {mask}")
            self.schedule("WAIT_AT", period - high)
            self.emit(f"PINS {mask}, {mask}, {mask}")

        # Group repetitions when the byte-wide loop counter cannot hold them.
        repeat = (periods + 254) // 255 if periods else 1
        count, remainder = divmod(periods, repeat)
        if count > 1:
            loop = self.label("carrier")
            self.emit(f"LDI X, {count}", loop + ":")
        if count:
            for _ in range(repeat):
                one_period()
            if count > 1:
                self.emit(f"JMP LOOP, {loop}")
        for _ in range(remainder):
            one_period()
        self.schedule("WAIT_AT", high)
        self.emit(f"PINS {mask}, 0, {mask}")
        return anchor + periods * period + high

    def phases(self, pattern, anchor, skip_first=False):
        at = 0
        for index, (level, width) in enumerate(pattern):
            if not (index == 0 and skip_first):
                anchor = self.begin_phase(at, anchor, level, width)
            at += width
        self.schedule("WAIT_AT", at - self.lead - anchor)

    def toggle(self):
        low, done = self.label("parity_low"), self.label("parity_join")
        self.emit(f"JMP PINHIGH, {self.parity_pin}, {low}",
                  "PINS " + pins(1, self.parity_pin), f"JMP {done}", low + ":",
                  "PINS " + pins(0, self.parity_pin), done + ":")

    def body(self, direction=None, capture=False, parity=False):
        zero, one = self.patterns
        if self.structure == "direct" and direction and not (capture or parity) and (
                len(zero) == len(one) == 1 and zero[0][0] == 0 and one[0][0] == 1
                and zero[0][1] == one[0][1]):
            anchor = self.edge(0, -self.lead, f"OUT {direction}, 0", out=True)
            self.schedule("WAIT_AT", zero[0][1] - self.lead - anchor)
            return

        target, join = self.label("one"), self.label("cell_end")
        # Shared first edge can occur before OUT, leaving low-time for byte setup.
        common = zero[0][0] == one[0][0] and (not self.carrier or zero[0] == one[0])
        anchor = self.begin_phase(0, -self.lead, *zero[0]) if common else -self.lead
        if direction:
            self.emit(f"OUT {direction}, 1", "NOP")
            if capture:
                self.emit(f"IN {direction}, 1")
        pin = 1 if direction else self.parity_pin
        self.emit(f"JMP PINHIGH, {pin}, {target}")
        self.phases(zero, anchor, common)
        self.emit(f"JMP {join}", target + ":")
        if parity:
            self.toggle()
        self.phases(one, anchor, common)
        self.emit(join + ":")

    def data_loop(self, direction, capture=False, parity=False):
        label = self.label("bit")
        self.emit("LDI Y, 8", label + ":")
        self.body(direction, capture, parity)
        self.emit(f"JMP YLOOP, {label}")

    def compile(self):
        if self.carrier and (self.structure == "staged" or self.rules["idle"] != 0):
            raise CandidateError("carrier requires active-high output and WAIT_AT structure")
        if input_count(self.rules):
            self.emit("PULL 400000")
        prologue = len(self.lines)
        self.emit("PINS 1, 0, 1")
        self.schedule("WAIT_AT", self.launch - self.lead)
        if self.rules.get("leader"):
            self.emit("; Fixed leading waveform.")
            self.phases(fit(self.rules["leader"], None, self.rank), -self.lead)
        for field in self.rules["frame"]:
            if "bits" in field:
                for bit in field["bits"]:
                    self.emit(f"; Constant bit {bit}.")
                    self.phases(self.patterns[int(bit)], -self.lead)
                continue
            direction = field["order"].upper()
            parity = field.get("parity")
            capture = field.get("complement", False)
            count = field["bytes"]
            again = self.label("next_byte") if self.looped and count > 1 else None
            for _ in range(1 if again else count):
                self.emit(f"; FIFO byte {self.byte}, {direction} first.")
                if again:
                    # X counts bytes, Y counts bits. The first PULL is already done.
                    self.emit(f"; Repeated for {count} bytes.")
                    first = self.label("first_byte")
                    if self.byte:
                        self.emit(f"LDI X, {count}")
                    else:
                        self.lines.insert(prologue, f"LDI X, {count}")
                        prologue += 1
                        self.emit(f"JMP {first}")
                    self.emit(again + ":", "PULL 400000")
                    if not self.byte:
                        self.emit(first + ":")
                elif self.byte:
                    self.emit("PULL 400000")
                self.byte += count if again else 1
                if parity:
                    self.emit("PINS " + pins(int(parity == "odd"), self.parity_pin))
                self.data_loop(direction, capture, bool(parity))
                if parity:
                    self.emit(f"; {parity} parity for this FIFO byte.")
                    self.body()
                if capture:
                    self.emit("; Complement formed from the sampled output bits.",
                              "XOR ISR, 255", "MOV OSR, ISR")
                    self.data_loop(direction)
                if again:
                    self.emit(f"JMP LOOP, {again}")
        if self.rules.get("trailer"):
            self.emit("; Fixed trailing waveform.")
            self.phases(fit(self.rules["trailer"], None, self.rank), -self.lead)
        self.emit("; Park at idle, hold quiet time, then release at HALT.")
        anchor = self.edge(0, -self.lead, pins(self.rules["idle"]))
        if self.rules["quiet"]:
            self.schedule("WAIT_AT", max(4, self.rules["quiet"] - anchor))
        self.emit("HALT")
        owner = self.proof_config()["owner"]
        self.lines[prologue] = f'PINS {owner}, {self.rules["idle"]}, {owner}'
        return "\n".join(self.lines) + "\n"

    def proof_config(self):
        uses_parity = any(field.get("parity") for field in self.rules["frame"])
        reads_data = any(line in ("OUT MSB, 1", "OUT LSB, 1") for line in self.lines)
        feedback = (2 if reads_data else 0) | ((1 << self.parity_pin) if uses_parity else 0)
        owner = 1 | feedback | ((1 << self.carrier["pin"]) if self.carrier else 0)
        return proof_spec(self.rules, owner, feedback)


def rejects_replay(words, spec, witness):
    """Replay through the witness clock or the candidate's earlier HALT."""
    bdd = BDD()
    case = witness["scenario"]
    tx, data, _ = construct(spec, bdd, case, list(witness["bits"].values()))
    peer = Peer(spec, bdd, tx, data, case)
    judge = plrules_judge.RulesJudge(spec, bdd, tx, data, case)
    machine = Machine(words, **options(spec, False, False))
    machine.tx.extend(tx)
    pad = peer.bias & peer.loopback
    state = State(machine, 1, judge.initial, peer.initial, pad, pad, ())
    try:
        for clock in range(witness["cycle"] + 1):
            obs, state.sampled, queue = reaction(state, peer, clock, False)
            state.peer, pad = peer.advance(state.peer, clock, obs.pins, obs.oe)
            state.judge = judge.observe(state.judge, replace(obs, bus=pad))
            if judge.complete(obs):
                return False
            state.pad, state.feedback = feedback_after(peer, clock, pad, state.pad, queue)
    except Violation:
        return True
    except Limit:
        return False
    return False


def needs_loop(rules, structure, launch, carrier):
    """Use a byte loop only when the straight program cannot fit the store."""
    if carrier or all(field.get("bytes", 0) < 2 for field in rules["frame"]):
        return False
    straight = Compiler(rules, structure, 0, "middle", launch, None)
    straight.schedule = lambda op, delta: straight.emit(f"{op} {delta}")  # size only
    source = straight.compile().splitlines()
    return sum(not line.endswith(":") and not line.startswith(";") for line in source) > 256


def search(rules, *, carrier=None, max_candidates=500, max_proofs=40,
           max_steps=None, max_cycles=None):
    started = perf_counter()
    validate(rules)
    cells = rules["cells"]
    direct = all(len(cells[str(bit)]["segments"]) == 1
                 and cells[str(bit)]["segments"][0]["level"] == bit for bit in (0, 1))
    plain_data = any(field.get("bytes") and not (field.get("parity") or field.get("complement"))
                     for field in rules["frame"])
    structures = (["direct"] if direct and plain_data else []) + ["staged", "branch"]
    if carrier:
        structures = ["branch"]
    leads = [14, 18, 12, 16, 20, 22, 24, 10, 8, 6, 4, 2, 26, 28, 30, 32]
    ranks = ["middle", "lower", "upper"]
    launch = rules["launch"]
    launches = list(dict.fromkeys([point(launch, "middle"), launch[0], launch[1]]))
    looped = needs_loop(rules, structures[-1], launches[0], carrier)
    domain = list(product(ranks, launches, structures, leads))
    stored = OrderedDict()
    failures = Counter()
    counters = Counter(dict(visited=0, duplicate=0, replay_rejections=0,
                            full_proofs=0, failed_proofs=0))
    unknown = Counter()
    tried = set()
    spec = proof_spec(rules)
    report = {"verdict": "NONE FOUND", "scope": spec["scope"],
              "search": {"structures": structures, "setup_clocks": leads, "durations": ranks,
                         "launch_clocks": launches, "grid_points": len(domain),
                         "byte_loop": looped},
              "limits": {"candidates": max_candidates, "full_proofs": max_proofs,
                         "steps_per_proof": max_steps,
                         "clocks_per_proof": max_cycles}, "carrier": carrier}
    for rank, launch_clock, structure, lead in domain:
        if counters["visited"] >= max_candidates:
            unknown["candidate limit"] += 1
            break
        counters["visited"] += 1
        compiler = Compiler(rules, structure, lead, rank, launch_clock, carrier, looped)
        try:
            source = compiler.compile()
            words = tuple(assemble(source)[0])
        except CandidateError as error:
            failures[str(error)] += 1
            continue
        except AssemblyError as error:
            failures[str(error).splitlines()[0]] += 1
            continue
        if words in tried:
            counters["duplicate"] += 1
            continue
        tried.add(words)
        spec = compiler.proof_config()
        for witness_key, witness in list(stored.items()):
            if rejects_replay(words, spec, witness):
                stored.move_to_end(witness_key, last=False)
                counters["replay_rejections"] += 1
                break
        else:
            if counters["full_proofs"] >= max_proofs:
                unknown["full-proof limit"] += 1
                break
            counters["full_proofs"] += 1
            proof = prove(words, spec, max_steps=max_steps, max_cycles=max_cycles)
            if proof["verdict"] == "PROVED":
                report.update(verdict="PROVED", program=source, words=len(words), proof=proof,
                              owner=spec["owner"], loopback=spec["loopback"],
                              program_sha256=sha256(source.encode()).hexdigest(),
                              structure=structure, timing=dict(lead=lead, launch=launch_clock, rank=rank))
                break
            if proof["verdict"] == "FAILED":
                witness = proof["counterexample"]
                key = (tuple(witness["bits"].values()), witness["cycle"])
                stored[key] = witness
                counters["failed_proofs"] += 1
                fault = witness["symbolic_observation"]["fault"]
                label = f"engine fault {fault}" if fault else witness["obligation"]
                failures[label] += 1
                report.setdefault("first_counterexample", witness)
            else:
                unknown[proof.get("reason", proof["verdict"])] += 1

    if report["verdict"] != "PROVED" and unknown:
        report["verdict"] = "UNKNOWN"
    report.update(counts=dict(counters), rejected=dict(failures), unresolved=dict(unknown),
                  counterexamples=len(stored), seconds=round(perf_counter() - started, 6))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rules", type=Path)
    parser.add_argument("--carrier", type=Path, help="optional parallel carrier output configuration")
    parser.add_argument("--output", type=Path, help="write proved assembly here")
    parser.add_argument("--json", action="store_true", help="print structured evidence including assembly")
    parser.add_argument("--max-candidates", type=int, default=500)
    parser.add_argument("--max-proofs", type=int, default=40)
    parser.add_argument("--max-steps", type=int)
    parser.add_argument("--max-cycles", type=int)
    args = parser.parse_args()
    try:
        for name in ("max_candidates", "max_proofs", "max_steps", "max_cycles"):
            value = getattr(args, name)
            if value is not None and value < 1:
                raise ValueError(f"{name} must be positive")
        rules = read_rules(args.rules)
        carrier = read_carrier(args.carrier) if args.carrier else None
        report = search(rules, carrier=carrier, max_candidates=args.max_candidates,
                        max_proofs=args.max_proofs, max_steps=args.max_steps, max_cycles=args.max_cycles)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    report.update(rules_sha256=sha256(args.rules.read_bytes()).hexdigest(),
                  python=sys.version.split()[0])
    if report["verdict"] == "PROVED" and args.output:
        args.output.write_text(report["program"])
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        program = report.get("program")
        print(json.dumps({key: value for key, value in report.items() if key != "program"}, indent=2))
        if program is not None:
            print(program, end="")
    return 0 if report["verdict"] == "PROVED" else 1


if __name__ == "__main__":
    sys.exit(main())

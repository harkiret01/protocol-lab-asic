#!/usr/bin/env python3
"""Prove sampled digital firmware behavior or replay a failing input."""

import argparse
from collections import defaultdict
from dataclasses import dataclass, replace
from hashlib import sha256
from heapq import heappop, heappush
import json
from pathlib import Path
import sys
from time import perf_counter

from plasm import assemble, read_hex
from plmodel import Machine
from plproof_bits import BDD, Fork, Limit, equal, freeze, key, resolved
from plproof_contracts import JUDGES, Observation, Violation
from plproof_model import SymbolicMachine
from plproof_peer import PEERS, Peer, scenarios
import plproof_bus  # Registers pin-only bus peers and judges.
import plproof_device


@dataclass
class Counts:
    paths: int = 0
    splits: int = 0
    joins: int = 0
    clocks: int = 0
    max_clock: int = 0
    steps: int = 0
    scenarios: int = 0


@dataclass
class State:
    machine: SymbolicMachine
    condition: int
    judge: object
    peer: object
    sampled: object
    pad: object
    feedback: tuple

    def signature(self):
        return (self.machine.signature(), freeze(self.judge), freeze(self.peer),
                key(self.sampled), key(self.pad),
                tuple((c, key(v)) for c, v in self.feedback))


def first(*cycles):
    return min(c for c in cycles if c is not None)


def reaction(state, peer, t, symbolic):
    sampled, queue = state.sampled, state.feedback
    if queue and queue[0][0] == t:
        (_, sampled), queue = queue[0], queue[1:]
    external, _ = peer.external(t)
    incoming = (external & ~peer.loopback) | sampled
    m = state.machine
    if m.running or t == 0:
        # 'step' consumes and returns a single clock's external observation.
        event = m.step(incoming, start=t == 0, rx_full=len(m.rx) >= 8)
        if symbolic:
            m.events.clear()
    else:
        event = None
        m.cycle = t + 1
    push = event.data if event and event.kind == 3 else None
    obs = Observation(t, m.pins, m.oe, push, m.fault, m.done,
                      t != 0 and not m.running)
    return obs, sampled, queue


def feedback_after(peer, t, pad, previous, queue):
    pad &= peer.loopback
    if key(pad) != key(previous):
        queue += ((t + peer.delay, pad),)
    return pad, queue


def options(spec, l1, shifter):
    return dict(owner=spec["owner"], open_drain=spec.get("open_drain", 0),
                l1=l1, shifter=shifter)


def construct(spec, bdd, case, assignment=None):
    tx = tuple(bdd.byte(f"tx{i}") for i in range(spec.get("tx_bytes", 0)))
    data = bdd.byte("peer") if spec.get("peer_byte") else 0
    assumption = 1
    if tx and spec["protocol"] in ("i2c_write", "i2c_read"):
        assumption = 0
        for address in range(0x08, 0x78):
            assumption = bdd.apply("|", assumption, equal(bdd, tx[0], address << 1))
        if spec["protocol"] == "i2c_read":
            assumption = bdd.apply("&", assumption, equal(bdd, tx[0] | 1, tx[2]))
    if "data" in case:
        assumption = equal(bdd, data, case["data"])
    if case.get("name") == "empty TX FIFO":
        tx = ()
    if spec["protocol"] == "spi":
        for index in range(8):
            domain = bdd.declare_window(f"miso_delay{index}", spec["miso_delay"], assignment)
            assumption = bdd.apply("&", assumption, domain)
    if spec["protocol"] in ("i2c_write", "i2c_read") and not case.get("fault"):
        tokens = plproof_bus.i2c_tokens(spec, tx, data, case)
        for index in range(len(tokens) - 1):
            domain = bdd.declare_window(f"sda_delay{index}", spec["sda_delay"], assignment)
            assumption = bdd.apply("&", assumption, domain)
    if spec.get("assume") is False:
        assumption = 0
    if assignment is not None:
        tx = tuple(resolved(v, assignment) for v in tx)
        data = resolved(data, assignment)
    return tx, data, assumption


def replay(words, spec, case, assignment, cycle, l1, shifter):
    """Replay with ordinary Machine.step, including previously quiet clocks."""
    bdd = BDD()
    tx, data, _ = construct(spec, bdd, case, assignment)
    peer = PEERS.get(spec["protocol"], Peer)(spec, bdd, tx, data, case)
    judge = JUDGES[spec["protocol"]](spec, bdd, tx, data, case)
    machine = Machine(words, **options(spec, l1, shifter))
    machine.tx.extend(tx)
    pad = peer.bias & peer.loopback
    state = State(machine, 1, judge.initial, peer.initial, pad, pad, ())
    try:
        for t in range(cycle + 1):
            obs, sampled, queue = reaction(state, peer, t, False)
            state.peer, pad = peer.advance(state.peer, t, obs.pins, obs.oe)
            state.judge = judge.observe(state.judge, replace(obs, bus=pad))
            state.pad, state.feedback = feedback_after(peer, t, pad, state.pad, queue)
            state.sampled = sampled
    except Violation as error:
        return observation_report(error)
    return None


def observation_report(error, assignment=()):
    obs = error.observation
    return {"cycle": error.cycle, "obligation": error.label,
            "pins": resolved(obs.pins, assignment), "oe": resolved(obs.oe, assignment),
            "bus": resolved(obs.bus, assignment), "push": resolved(obs.push, assignment),
            "fault": obs.fault}


def split_call(bdd, condition, call, counts):
    pending = [condition]
    while pending:
        term = pending.pop()
        bdd.condition = term
        try:
            value = call()
        except Fork as branch:
            pending.extend((branch.no, branch.yes))
            counts.splits += 1
        else:
            yield term, value


def prove_case(words, spec, case, bdd, tx, data, initial, counts, l1, shifter, limits):
    peer = PEERS.get(spec["protocol"], Peer)(spec, bdd, tx, data, case)
    judge = JUDGES[spec["protocol"]](spec, bdd, tx, data, case)
    machine = SymbolicMachine(words, bdd, **options(spec, l1, shifter))
    machine.tx.extend(tx)
    pad = peer.bias & peer.loopback
    start = State(machine, initial, judge.initial, peer.initial, pad, pad, ())
    heap = []
    frontier = defaultdict(dict)
    terminals = 0

    def enqueue(cycle, state):
        bucket = frontier[cycle]
        if not bucket:
            heappush(heap, cycle)
        signature = state.signature()
        previous = bucket.get(signature)
        if previous is None:
            bucket[signature] = state
        else:
            previous.condition = bdd.apply("|", previous.condition, state.condition)
            counts.joins += 1

    enqueue(0, start)
    while heap:
        t = heappop(heap)
        for state in frontier.pop(t).values():
            counts.steps += 1
            if t >= limits["clocks"] or counts.steps > limits["steps"]:
                raise Limit("clock limit" if t >= limits["clocks"] else "state step limit")
            # The next bucket must still be processed if the limit interrupts
            # this case. Only a drained queue can establish coverage.
            m = state.machine
            counts.clocks += t - m.cycle + 1
            counts.max_clock = max(t, counts.max_clock)
            m.skip(t)

            def step():
                branch_state = State(m.fork(), state.condition, state.judge, state.peer,
                                     state.sampled, state.pad, state.feedback)
                return branch_state.machine, reaction(branch_state, peer, t, True)

            for condition, (advanced, (obs, sampled, past)) in split_call(
                    bdd, state.condition, step, counts):
                def observe():
                    peer_state, bus = peer.advance(state.peer, t, obs.pins, obs.oe)
                    observed = judge.observe(state.judge, replace(obs, bus=bus))
                    return peer_state, bus, observed

                for guard, (peer_state, bus, observed) in split_call(bdd, condition, observe, counts):
                    if judge.complete(obs):
                        terminals = bdd.apply("|", terminals, guard)
                        counts.paths += 1
                        continue
                    pad, queue = feedback_after(peer, t, bus, state.pad, past)
                    external, edge = peer.external(t)
                    input_edge = first(edge, queue[0][0] if queue else None,
                                       peer.wake(peer_state), limits["clocks"])
                    bdd.condition = guard
                    action = advanced.next_action((external & ~peer.loopback) | sampled, input_edge)
                    deadline = judge.wake(observed, t)
                    nxt = first(action, input_edge, deadline, limits["clocks"])
                    enqueue(nxt, State(advanced.fork(), guard, observed, peer_state, sampled, pad, queue))
    if terminals != initial or not terminals:
        raise Limit("terminal conditions do not cover the entire assumed input set")


def prove(words, spec, *, l1=False, shifter=False, max_steps=None, max_cycles=None, max_nodes=250_000):
    start = perf_counter()
    counts = Counts()
    result = {"verdict": "UNKNOWN", "scope": spec["scope"], "l1": l1, "shifter": shifter}
    limits = dict(steps=spec.get("max_steps", 2_000_000) if max_steps is None else max_steps,
                  clocks=spec["max_cycles"] if max_cycles is None else max_cycles)
    try:
        for case in scenarios(spec):
            bdd = BDD(max_nodes)
            tx, data, condition = construct(spec, bdd, case)
            if not condition:
                raise ValueError("impossible contract assumption")
            counts.scenarios += 1
            prove_case(words, spec, case, bdd, tx, data, condition, counts, l1, shifter, limits)
        if not counts.scenarios:
            raise ValueError("empty scenario set")
        if spec.get("open_ended"):
            result["reason"] = "finite scripts completed; arbitrary controller traffic remains open"
        else:
            result["verdict"] = "PROVED"
    except Violation as error:
        assignment = bdd.witness(error.bad)
        witness = {
            "scenario": case, "bits": dict(zip(bdd.variables, assignment)),
            "tx": [resolved(value, assignment) for value in tx],
            "peer": resolved(data, assignment), "cycle": error.cycle,
            "obligation": error.label, "symbolic_observation": observation_report(error, assignment),
            "peer_timing": {name: offset + resolved(value, assignment)
                            for name, (offset, value) in bdd.timing.items()},
        }
        concrete = replay(words, spec, case, assignment, error.cycle, l1, shifter)
        result["counterexample"] = witness
        result["model_replay"] = concrete
        if concrete == witness["symbolic_observation"]:
            result["verdict"] = "FAILED"
        else:
            result["reason"] = "counterexample did not replay against plmodel"
    except (Limit, RecursionError) as error:
        result["reason"] = str(error)
    except ValueError as error:
        result.update(verdict="INVALID", reason=str(error))
    result.update(vars(counts), seconds=round(perf_counter() - start, 6), limits=limits)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("program", type=Path)
    parser.add_argument("contract", type=Path)
    parser.add_argument("--l1", action="store_true", help="enable L1 (early fetch)")
    parser.add_argument("--shifter", action="store_true", help="enable Shifter (USB and Ethernet send)")
    parser.add_argument("--max-cycles", type=int)
    parser.add_argument("--max-steps", type=int)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    source = args.program.read_bytes()
    contract = args.contract.read_bytes()
    spec = json.loads(contract)
    words = read_hex(args.program) if args.program.suffix == ".hex" else assemble(source.decode())[0]
    result = prove(words, spec, l1=args.l1, shifter=args.shifter,
                   max_cycles=args.max_cycles, max_steps=args.max_steps)
    result.update(python=sys.version.split()[0], program_sha256=sha256(source).hexdigest(),
                  contract_sha256=sha256(contract).hexdigest())
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"{result['verdict']} {args.program.stem} ({result['seconds']:.3f}s)")
        print(f"Input set: {result['scope']}")
        print(f"{result['paths']} terminal path classes, {result['splits']} splits, {result['joins']} joins, "
              f"{result['clocks']} checked path-clocks, latest clock {result['max_clock']}")
        if "counterexample" in result:
            print(json.dumps(result["counterexample"], indent=2))
            print("plmodel replay:", result["model_replay"])
        if "reason" in result:
            print(result["reason"])
    return 0 if result["verdict"] == "PROVED" else 1


if __name__ == "__main__":
    raise SystemExit(main())

"""Browser and command-line test entry point for the four prover demos."""

from hashlib import sha256
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
ASSETS = HERE if (HERE / "contracts").is_dir() else ROOT
if ASSETS == ROOT:
    sys.path.insert(0, str(ROOT / "tools"))

from plasm import AssemblyError, assemble
from plproof_bits import BDD
from plprove import PEERS, Peer, State, construct, feedback_after, options, prove, reaction, scenarios
from plmodel import Machine
from timing_only import check_timing

EXAMPLES = {item["id"]: item for item in json.loads((HERE / "examples.json").read_text(encoding="utf-8"))}


def trace(words, spec, case, assignment, through=None, focus=None):
    """Record pin transitions during ordinary plmodel replay with the same peer."""
    bdd = BDD()
    tx, data, _ = construct(spec, bdd, case, assignment)
    peer = PEERS.get(spec["protocol"], Peer)(spec, bdd, tx, data, case)
    machine = Machine(words, **options(spec, False, False))
    machine.tx.extend(tx)
    pad = peer.bias & peer.loopback
    state = State(machine, 1, None, peer.initial, pad, pad, ())
    changes = []
    pushes = []
    stopped = None
    at_focus = None
    end = spec["max_cycles"] - 1 if through is None else through
    for clock in range(end + 1):
        obs, sampled, queue = reaction(state, peer, clock, False)
        machine.events.clear()
        state.peer, bus = peer.advance(state.peer, clock, obs.pins, obs.oe)
        state.pad, state.feedback = feedback_after(peer, clock, bus, state.pad, queue)
        state.sampled = sampled
        if not changes or changes[-1][1] != bus:
            changes.append((clock, bus))
        if clock == focus:
            at_focus = {"pins": obs.pins, "oe": obs.oe, "bus": bus, "fault": obs.fault,
                        "push": obs.push}
        if obs.push is not None:
            pushes.append((clock, obs.push))
        if stopped is None and obs.stopped:
            stopped = clock
            if through is None:
                break
    return {"changes": changes, "end": clock, "stopped": stopped, "pushes": pushes,
            "at_focus": at_focus}


def sample_assignment(spec, case, sample, peer_sample):
    bdd = BDD()
    _, _, condition = construct(spec, bdd, case)
    values = {f"tx{i}": byte for i, byte in enumerate(sample)}
    values["peer"] = peer_sample
    assignment = []
    for variable in bdd.variables:
        name, bit = variable.rstrip("]").split("[")
        assignment.append((values.get(name, 0) >> int(bit)) & 1)
    if not bdd.evaluate(condition, assignment):
        raise ValueError("display sample is outside the contract")
    return assignment


def explain(obligation):
    translations = (
        (r"pin 0 cell (\d+)", lambda i: "The start bit should be low." if i == "0"
         else "The stop bit should be high." if i == "9" else f"Data bit {i} has the wrong level."),
        (r"SPI pin 1 first-bit launch", lambda: "The send line launched the wrong first bit."),
        (r"SPI pin 1 bit (\d+).*", lambda i: f"The send line has the wrong level for bit {int(i) + 1}."),
        (r"SPI pin 0 clock grid", lambda: "The SPI clock changed at the wrong time."),
        (r"SPI push before last sampling edge", lambda: "The program returned a byte before all eight bits arrived."),
        (r"WS2812B high bit (\d+).*", lambda i: f"Bit {int(i) + 1} stayed high for the wrong number of clocks."),
        (r"WS2812B low bit (\d+).*", lambda i: f"Bit {int(i) + 1} stayed low for the wrong number of clocks."),
        (r"WS2812B cell: (\d+) clocks outside \[(\d+), (\d+)\]", lambda n, lo, hi:
         f"Successive pulses started {n} clocks apart. The allowed range is {lo}–{hi}."),
        (r"I2C pin 1 (?:wire|master drive) slot (\d+)", lambda i: f"The data line is wrong in transfer slot {i}."),
        (r"I2C SCL (low|high|period) (\d+) clocks \(minimum (\d+)\)", lambda phase, n, lo:
         f"The clock's {phase} interval lasted {n} clocks. It needs at least {lo}."),
        (r"I2C pin 1 stop, expected bit", lambda: "The program ended the transfer while the receiver still expected bits."),
        (r"SDA changed on SCL rising", lambda: "The data line changed on the clock edge that reads it."),
    )
    for pattern, message in translations:
        match = re.fullmatch(pattern, obligation)
        if match:
            return message(*match.groups())
    return "The run broke a contract rule at the marked clock."


def run(example_id, source):
    """Assemble and prove edited source, then return JSON for the browser."""
    example = EXAMPLES[example_id]
    stem = example["stem"]
    contract = (ASSETS / "contracts" / f"{stem}.json").read_bytes()
    spec = json.loads(contract)
    try:
        words, _ = assemble(source)
    except (AssemblyError, RecursionError) as error:
        return json.dumps({"verdict": "INVALID", "reason": str(error) or "Expression is too deeply nested."})

    result = prove(words, spec)
    result.update(program_sha256=sha256(source.encode()).hexdigest(),
                  contract_sha256=sha256(contract).hexdigest(), python=sys.version.split()[0])
    result["timing"] = check_timing(words, spec)
    if result["verdict"] == "FAILED":
        witness = result["counterexample"]
        case = witness["scenario"]
        assignment = list(witness["bits"].values())
        clock = witness["cycle"]
        original = (ASSETS / "programs" / f"{stem}.plasm").read_text(encoding="utf-8")
        reference = assemble(original)[0]
        end = min(clock + example["zoom"], spec["max_cycles"] - 1)
        actual = trace(words, spec, case, assignment, through=end, focus=clock)
        if any(value != result["model_replay"][key] for key, value in actual["at_focus"].items()):
            raise RuntimeError("plot replay disagrees with prover replay")
        result["plot"] = {"actual": actual, "expected": trace(reference, spec, case, assignment, through=end, focus=clock),
                          "clock": clock, "tx": witness["tx"], "peer": witness["peer"],
                          "scenario": case["name"], "summary": explain(witness["obligation"])}
    elif result["verdict"] == "PROVED":
        case = next(iter(scenarios(spec)))
        assignment = sample_assignment(spec, case, example["sample"], example["peer_sample"])
        result["plot"] = {"actual": trace(words, spec, case, assignment),
                          "tx": example["sample"], "peer": example["peer_sample"],
                          "scenario": case["name"]}
    return json.dumps(result)

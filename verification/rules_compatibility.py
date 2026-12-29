"""Check published rules against existing firmware and deliberate defects."""

import argparse
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys

from firmware_proof_cases import PARITY, load, replace_line

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from plasm import assemble
from plprove import prove
from plrules import proof_spec, read_rules, validate
import plrules_judge  # Register the pin-only recognizer.

ROOT = Path(__file__).resolve().parents[1]
MUTANTS = {
    "uart_tx": (("OUT LSB, 0", "OUT MSB, 0"),
                ("WAIT_AT BIT", "WAIT_AT 348"), ("JMP LOOP, bits", "NOP")),
    "manchester_tx": (("OUT MSB, 1", "OUT LSB, 1"),
                      ("WAIT_AT 22", "WAIT_AT 26")),
    "ws2812b_tx": (("OUT MSB, 1", "OUT LSB, 1"), ("DELAY 10", "DELAY 18")),
    "nec_tx": (("XOR ISR, 255", "XOR ISR, 254"), ("DELAY 179988", "DELAY 159988")),
}


def checked(source, spec, verdict):
    report = prove(assemble(source)[0], spec)
    assert report["verdict"] == verdict, report
    report["program_sha256"] = sha256(source.encode()).hexdigest()
    return report


def compatibility(name):
    source, old, _, contract_hash = load(name)
    rules_path = ROOT / "rules" / (name + ".json")
    rules = read_rules(rules_path)
    spec = proof_spec(rules, old["owner"], old.get("loopback", 0))
    spec["max_cycles"] = max(spec["max_cycles"], old["max_cycles"])
    result = dict(rules_sha256=sha256(rules_path.read_bytes()).hexdigest(),
                  old_contract_sha256=contract_hash, original=checked(source, spec, "PROVED"),
                  rejected={}, differences={})
    for before, after in MUTANTS[name]:
        defect = checked(replace_line(source, before, after), spec, "FAILED")
        result["rejected"][f"{before} -> {after}"] = defect
        print(name, before, "->", after, defect["counterexample"]["obligation"], flush=True)

    changed = dict(rules, launch=[0, 1])
    result["changed_launch"] = checked(source, dict(spec, rules=changed), "FAILED")
    changed = deepcopy(rules)
    if name in ("uart_tx", "manchester_tx"):
        period = 348 if name == "uart_tx" else 19
        for cell in changed["cells"].values():
            for segment in cell["segments"]:
                segment["clocks"] = [period, period]
    elif name == "ws2812b_tx":
        changed["cells"]["0"]["segments"][0]["clocks"][0] = 17
    else:
        changed["cells"]["0"]["segments"][1]["clocks"][0] = 23_000
    result["changed_timing"] = checked(source, dict(spec, rules=validate(changed)), "FAILED")
    result["changed_timing"]["rules_sha256"] = sha256(
        json.dumps(changed, sort_keys=True).encode()).hexdigest()
    if name == "uart_tx":
        parity = deepcopy(rules)
        parity["frame"][1]["parity"] = "even"
        parity_spec = dict(spec, rules=parity, loopback=1)
        result["parity_fixture"] = checked(PARITY, parity_spec, "PROVED")
        for before, after in (("JMP PINLOW, 0, even", "JMP even"),
                              ("XOR ISR, 1", "XOR ISR, 0")):
            result["rejected"][f"{before} -> {after}"] = checked(
                replace_line(PARITY, before, after), parity_spec, "FAILED")
    if name == "nec_tx":
        carrier_only = replace_line(replace_line(source, "DELAY 347", "DELAY 380"),
                                    "DELAY 698", "DELAY 665")
        result["differences"]["overlong carrier high"] = dict(
            rules=checked(carrier_only, spec, "PROVED"),
            existing=checked(carrier_only, old, "FAILED"))
    if name == "ws2812b_tx":
        prefix, suffix = source.rsplit("DELAY 12000", 1)
        short = prefix + "DELAY 2001" + suffix
        result["differences"]["quiet without full final data low phase"] = dict(
            rules=checked(short, spec, "FAILED"), existing=checked(short, old, "PROVED"))
    print(f"{name}: {result['original']['paths']} path classes; "
          f"{len(result['rejected'])} defect rejections; two changed rules rejected", flush=True)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("names", nargs="*", default=list(MUTANTS))
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = {name: compatibility(name) for name in args.names}
    if args.output:
        args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()

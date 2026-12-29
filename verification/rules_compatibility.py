"""Check the rules recognizer against existing firmware and deliberate defects."""

import argparse
from pathlib import Path
import sys

from firmware_proof_cases import load, replace_line

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from plasm import assemble
from plprove import prove
from plrules import proof_spec, read_rules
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("names", nargs="*", default=list(MUTANTS))
    for name in parser.parse_args().names:
        source, old, _, _ = load(name)
        rules = read_rules(ROOT / "rules" / (name + ".json"))
        spec = proof_spec(rules, old["owner"], old.get("loopback", 0))
        spec["max_cycles"] = max(spec["max_cycles"], old["max_cycles"])
        report = prove(assemble(source)[0], spec)
        print(name, report, flush=True)
        assert report["verdict"] == "PROVED", report
        for before, after in MUTANTS[name]:
            failed = prove(assemble(replace_line(source, before, after))[0], spec)
            assert failed["verdict"] == "FAILED", failed
            print(name, before, "->", after, failed["counterexample"]["obligation"], flush=True)
        changed = dict(rules, launch=[0, 1])
        failed = prove(assemble(source)[0], dict(spec, rules=changed))
        assert failed["verdict"] == "FAILED", failed


if __name__ == "__main__":
    main()

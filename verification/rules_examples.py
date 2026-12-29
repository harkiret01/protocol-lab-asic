"""Generate the four published profiles and check existing contracts and pins."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from plasm import assemble
from plprove import prove
from plrules import read_rules
from plsynth import read_carrier, search
from rules_pin_decode import check

NAMES = ("uart_tx", "manchester_tx", "ws2812b_tx", "nec_tx")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", choices=NAMES)
    parser.add_argument("output", type=Path)
    parser.add_argument("--first-vector", type=int, default=0)
    parser.add_argument("--last-vector", type=int, default=16)
    args = parser.parse_args()
    name = args.name
    rules_path = ROOT / "rules" / (name + ".json")
    contract_path = ROOT / "contracts" / (name + ".json")
    rules = read_rules(rules_path)
    carrier = read_carrier(ROOT / "rules/nec_carrier.json") if name == "nec_tx" else None
    result = search(rules, carrier=carrier)
    assert result["verdict"] == "PROVED", result
    words = assemble(result["program"])[0]
    old = prove(words, json.loads(contract_path.read_bytes()))
    assert old["verdict"] == "PROVED", old
    result.update(existing_contract=old, python=sys.version.split()[0],
                  rules_sha256=sha256(rules_path.read_bytes()).hexdigest(),
                  existing_contract_sha256=sha256(contract_path.read_bytes()).hexdigest())
    result["concrete_vectors"] = check(words, rules, result["owner"], result["loopback"],
                                       result["proof"]["limits"]["clocks"],
                                       start=args.first_vector, stop=args.last_vector)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(f"{name}: {len(words)} words, {result['proof']['paths']}/{old['paths']} "
          f"rules/existing terminal classes, {len(result['concrete_vectors'])} decoded inputs",
          flush=True)


if __name__ == "__main__":
    main()

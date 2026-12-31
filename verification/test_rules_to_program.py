"""Fast unit checks for the rules parser, waveform recognizer and search."""

from copy import deepcopy
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from plasm import assemble
from plprove import prove
from plrules import proof_spec, read_rules, validate
from plsynth import rejects_replay, search
from rules_experiment import segment
from rules_pin_decode import check


class RulesToProgram(unittest.TestCase):
    def setUp(self):
        self.rules = read_rules(ROOT / "rules/uart_tx.json")

    def test_schema(self):
        invalid = (
            (lambda r: r.pop("units"), "missing.*units"),
            (lambda r: r["frame"].append(dict(bytes=8, order="lsb")), "FIFO"),
            (lambda r: r["cells"]["1"]["segments"][0].update(clocks=[12, 8]), "clocks"),
            (lambda r: r["cells"]["1"].update(total=[33, 44]), "do not intersect"),
            (lambda r: r["cells"].update({"1": r["cells"]["0"]}), "same isolated waveform"),
            (lambda r: r["frame"][0].update(bits="1"), "visible against idle"),
        )
        for mutate, explanation in invalid:
            with self.subTest(explanation=explanation):
                rules = deepcopy(self.rules)
                mutate(rules)
                with self.assertRaisesRegex(ValueError, explanation):
                    validate(rules)

    def test_direct_and_replay(self):
        report = search(self.rules)
        self.assertEqual(report["verdict"], "PROVED", report)
        self.assertEqual(report["structure"], "direct")
        source = report["program"]
        words = assemble(source)[0]
        spec = proof_spec(self.rules, report["owner"], report["loopback"])
        shifted_launch = source.replace("WAIT_AT 51", "WAIT_AT 112", 1)
        wrong = assemble(shifted_launch.replace("OUT LSB, 0", "OUT MSB, 0"))[0]
        bad = prove(wrong, spec)
        self.assertEqual(bad["verdict"], "FAILED")
        witness = dict(bad["counterexample"], cycle=report["proof"]["max_clock"] + 150)
        self.assertTrue(rejects_replay(wrong, spec, witness))
        self.assertFalse(rejects_replay(words, spec, witness))

    def test_staged_parity_and_complement(self):
        self.rules["idle"] = 0
        self.rules["cells"]["0"]["segments"] = [segment(1, 48), segment(0, 48)]
        self.rules["cells"]["1"]["segments"] = [segment(0, 48), segment(1, 48)]
        self.rules["frame"][1].update(parity="odd", complement=True)
        report = search(self.rules)
        self.assertEqual(report["verdict"], "PROVED", report)
        self.assertIn("STAGE ", report["program"])
        spec = proof_spec(self.rules, report["owner"], report["loopback"])
        bad = report["program"].replace("XOR ISR, 255", "XOR ISR, 254")
        self.assertEqual(prove(assemble(bad)[0], spec)["verdict"], "FAILED")
        bad = report["program"].replace("PINS 4, 4, 4", "PINS 4, 0, 4", 1)
        self.assertEqual(prove(assemble(bad)[0], spec)["verdict"], "FAILED")
        self.assertEqual(len(check(assemble(report["program"])[0], self.rules,
                                   report["owner"], report["loopback"],
                                   report["proof"]["limits"]["clocks"])), 16)

    def test_hidden_variable_boundary(self):
        rules = dict(self.rules, idle=0, frame=[dict(bytes=1, order="lsb")],
                     cells={
                         "0": dict(segments=[segment(1, 22, 1), segment(1, 22, 1), segment(0, 34)]),
                         "1": dict(segments=[segment(1, 60, 1), segment(0, 34)]),
                     }, quiet=8)
        report = search(rules)
        self.assertEqual(report["verdict"], "PROVED", report)
        words = assemble(report["program"])[0]
        spec = proof_spec(rules, report["owner"], report["loopback"])
        changed = deepcopy(rules)
        changed["cells"]["0"]["segments"][1]["clocks"] = [30, 32]
        spec["rules"] = changed
        self.assertEqual(prove(words, spec)["verdict"], "FAILED")

    def test_limits_and_rapid_edges(self):
        rules = read_rules(ROOT / "rules/manchester_tx.json")
        for cell in rules["cells"].values():
            for phase in cell["segments"]:
                phase["clocks"] = [1, 1]
        result = search(rules)
        self.assertEqual(result["verdict"], "NONE FOUND", result)
        limited = search(self.rules, max_steps=1, max_proofs=1)
        self.assertEqual(limited["verdict"], "UNKNOWN", limited)
        self.assertNotIn("program", limited)


if __name__ == "__main__":
    unittest.main()

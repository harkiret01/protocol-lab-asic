"""Run the generated examples through the exact Python entry used by the worker."""

from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

from build import HERE, ROOT, build


class DemoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stage = HERE / "build"
        cls.manifest = build(cls.stage)

    def test_asset_hashes_match_original_files(self):
        for name, digest in self.manifest["files"].items():
            staged = (self.stage / name).read_bytes()
            self.assertEqual(sha256(staged).hexdigest(), digest, name)
            if name.startswith(("contracts/", "programs/")):
                self.assertEqual(staged, (ROOT / name).read_bytes(), name)
            elif (ROOT / "tools" / name).is_file():
                self.assertEqual(staged, (ROOT / "tools" / name).read_bytes(), name)
        self.assertEqual(self.manifest["pyodide"], "0.27.7")

    def test_worker_entry(self):
        witnesses = {
            "uart": [([128], 357), ([1], 357), ([0], 3133)],
            "spi": [([1], 34), ([0], 72), ([0], 316)],
            "neopixel": [([128, 0, 0, 0, 0, 0], 12032), ([0] * 6, 12024), ([0] * 6, 12074)],
            "i2c": [([128, 0, 0], 170), ([128, 0, 0], 245), ([128, 0, 128], 2252)],
        }
        # Fault or empty queue cases are included in UART and I2C coverage.
        scenario_counts = {"uart": 2, "spi": 1, "neopixel": 1, "i2c": 22}
        inputs = []
        for example in self.manifest["examples"]:
            inputs.extend((example["id"], program["source"]) for program in [example, *example["edits"]])
        inputs.extend([("uart", "NOT_AN_INSTRUCTION"), ("uart", "again: JMP again")])
        # Start in the static staging directory, just as the worker starts
        # with the copied Python modules, contracts, and program inputs.
        completed = subprocess.run(
            [sys.executable, "-B", "-c",
             "import json, sys; from prove_demo import run; "
             "print(json.dumps([json.loads(run(*args)) for args in json.load(sys.stdin)]))"],
            cwd=self.stage, input=json.dumps(inputs), text=True,
            capture_output=True, check=True, env={**os.environ, "PYTHONPATH": ""},
        )
        results = json.loads(completed.stdout)
        self.assertEqual(len(results), 18)
        for offset, example in enumerate(self.manifest["examples"]):
            example_id = example["id"]
            original, *mutations = results[4 * offset:4 * (offset + 1)]
            source = example["source"].encode()
            with self.subTest(example=example_id, edit="original"):
                self.assertEqual(original["verdict"], "PROVED")
                self.assertEqual(original["timing"]["verdict"], "PROVED")
                self.assertEqual(original["scenarios"], scenario_counts[example_id])
                self.assertEqual(original["plot"]["tx"], example["sample"])
                self.assertIsNotNone(original["plot"]["actual"]["stopped"])
                self.assertEqual(original["program_sha256"], sha256(source).hexdigest())
                self.assertEqual(original["contract_sha256"],
                                 self.manifest["files"][f"contracts/{example['stem']}.json"])
                self.assertFalse(original["l1"])
                self.assertFalse(original["shifter"])
            for index, (result, (tx, clock)) in enumerate(zip(mutations, witnesses[example_id])):
                with self.subTest(example=example_id, edit=example["edits"][index]["label"]):
                    self.assertEqual(result["verdict"], "FAILED")
                    self.assertEqual(result["timing"]["verdict"], "PROVED" if index == 0 else "FAILED")
                    witness = result["counterexample"]
                    self.assertEqual(result["model_replay"], witness["symbolic_observation"])
                    plot = result["plot"]
                    self.assertEqual((plot["tx"], plot["clock"]), (tx, clock))
                    self.assertEqual((witness["tx"], witness["cycle"]), (tx, clock))
                    for name in ("actual", "expected"):
                        self.assertGreaterEqual(plot[name]["end"], clock)
                        self.assertIsNotNone(plot[name]["at_focus"])
                    self.assertTrue(plot["summary"])
        self.assertEqual(results[-2]["verdict"], "INVALID")
        self.assertNotIn("plot", results[-2])
        self.assertEqual(results[-1]["verdict"], "UNKNOWN")
        self.assertNotIn("plot", results[-1])


if __name__ == "__main__":
    unittest.main(verbosity=2)

"""Replay generated assembly on the existing RTL fixture and decode its pins."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess

from firmware_protocols import ROOT, Case, MONITORS, check, compare_rows, model_samples, rtl_samples
from plasm import assemble
from plrules import read_rules
from rules_pin_decode import decode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rules", type=Path)
    parser.add_argument("generated_report", type=Path)
    parser.add_argument("--rtl", type=Path, required=True, help="compiled tb_firmware_protocols")
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--vvp", default="vvp")
    parser.add_argument("--vector", action="append", required=True, help="packed hex FIFO vector")
    args = parser.parse_args()
    rules = read_rules(args.rules)
    report = json.loads(args.generated_report.read_bytes())
    source = report["program"]
    if (report["verdict"] != "PROVED"
            or sha256(source.encode()).hexdigest() != report["program_sha256"]
            or sha256(args.rules.read_bytes()).hexdigest() != report["rules_sha256"]):
        raise ValueError("rules and program must match the generated proof report")
    args.build_dir.mkdir(parents=True, exist_ok=True)
    words = assemble(source)[0]
    name = args.rules.stem
    records = []
    for vector in args.vector:
        data = bytes.fromhex(vector)
        case = Case(f"{name}-{data.hex()}", name, tuple(data), report["owner"],
                    report["proof"]["limits"]["clocks"], rules["idle"])
        actual = rtl_samples(case, words, args.build_dir, args.vvp, args.rtl)
        reference = model_samples(case, words)
        if mismatches := compare_rows(actual, reference):
            raise ValueError(f"{case.name}: {mismatches}")
        last = rules["idle"]
        edges = []
        for row in actual:
            level = row["bus"] & 1
            if level != last:
                edges.append((row["cycle"], level))
                last = level
        if decode(rules, edges, actual[-1]["cycle"]) != data:
            raise ValueError(f"{case.name}: pin decoder disagrees with preloaded bytes")
        if not actual[-1]["done"] or actual[-1]["oe"] or actual[-1]["fault"]:
            raise ValueError(f"{case.name}: engine did not HALT and release the pins")
        if sum(row["tx_pop"] for row in actual) != len(data):
            raise ValueError(f"{case.name}: wrong FIFO pop count")
        if name in MONITORS:
            check(case, actual)
        records.append(dict(tx=data.hex(), clocks=actual[-1]["cycle"] + 1))
        print(case.name, "RTL/model pins and independent decode agree", flush=True)
    version = subprocess.run([args.vvp, "-V"], capture_output=True, text=True, check=True)
    sources = ("src/pl_engine.v", "verification/tb_firmware_protocols.sv",
               "verification/firmware_protocols.py", "verification/rules_rtl.py",
               "verification/rules_pin_decode.py", "tools/plmodel.py", "tools/plasm.py")
    result = dict(rules_sha256=report["rules_sha256"], program_sha256=report["program_sha256"],
                  rtl_executable_sha256=sha256(args.rtl.read_bytes()).hexdigest(),
                  sources_sha256={name: sha256((ROOT / name).read_bytes()).hexdigest()
                                  for name in sources},
                  vvp_version=(version.stdout + version.stderr).splitlines()[0], cases=records)
    (args.build_dir / f"{name}-rtl.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()

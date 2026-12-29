"""Repeat a recorded held-out search, then run every proved program on the engine RTL."""

import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
VOLATILE = ("seconds",)


def stable(row):
    row = json.loads(json.dumps(row))
    for part in (row, row.get("proof") or {}):
        for name in VOLATILE:
            part.pop(name, None)
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recorded", type=Path)
    parser.add_argument("--rtl", type=Path, required=True)
    parser.add_argument("--build-dir", type=Path, required=True)
    args = parser.parse_args()
    recorded = [json.loads(line) for line in args.recorded.read_text().splitlines()]
    setup = recorded[0]["experiment"]
    rules_dir, output = args.build_dir / "rules", args.build_dir / "repeat.jsonl"
    args.build_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run([sys.executable, "verification/rules_experiment.py", "--seed", str(setup["seed"]),
                    "--count", str(setup["cases"]), "--max-steps", str(setup["search_budget"]["max_steps"]),
                    "--rules-dir", str(rules_dir), "--output", str(output)],
                   cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
    repeated = [json.loads(line) for line in output.read_text().splitlines()]
    different = [old["case"] for old, new in zip(recorded[1:-1], repeated[1:-1]) if stable(old) != stable(new)]
    if len(recorded) != len(repeated) or different:
        raise SystemExit(f"repeated search differs from the record: {different}")
    print(f"search repeated: {recorded[-1]['summary']['verdicts']}", flush=True)
    passed = failed = 0
    for row in repeated[1:-1]:
        if row["verdict"] != "PROVED":
            continue
        report = args.build_dir / f"{row['case']}.json"
        report.write_text(json.dumps(dict(row, program=(rules_dir / f"{row['case']}.plasm").read_text())))
        chosen = [row["concrete_vectors"][i] for i in (0, 1, 2, -1)]
        command = [sys.executable, "verification/rules_rtl.py", str(rules_dir / f"{row['case']}.json"),
                   str(report), "--rtl", str(args.rtl), "--build-dir", str(args.build_dir / "runs")]
        for vector in chosen:
            command += ["--vector", vector]
        run = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
        agreed = run.stdout.count("RTL/model pins and independent decode agree")
        if run.returncode or agreed != len(chosen):
            failed += 1
            print("FAIL", row["case"], row["family"], run.stderr[-600:], flush=True)
        else:
            passed += 1
            print("PASS", row["case"], row["family"], f"{agreed} inputs", flush=True)
    expected = recorded[-1]["summary"]["verdicts"]["PROVED"]
    print(f"generated programs on engine RTL: {passed} passed, {failed} failed, {expected} expected")
    return 0 if passed == expected and not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())

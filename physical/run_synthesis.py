"""Run Yosys screening. Default cells are generic, not silicon area or timing."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import yaml
from manifest import collect

ROOT = Path(__file__).resolve().parents[1]

def quoted(path: Path) -> str:
    return '"' + path.resolve().as_posix().replace('"', '\\"') + '"'

def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--yosys", default=shutil.which("yosys") or shutil.which("yowasp-yosys") or "yosys")
    parser.add_argument("--liberty", type=Path)
    parser.add_argument("--output", type=Path, default=ROOT / "evidence/synthesis")
    args = parser.parse_args()
    project = yaml.safe_load((ROOT / "info.yaml").read_text())["project"]
    top = project["top_module"]
    if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", top):
        raise SystemExit("Invalid top-module identifier")
    sources = [ROOT / "src" / name for name in project["source_files"]]
    for path in sources:
        if not path.is_file():
            raise SystemExit(f"Missing RTL source: {path}")
    if args.liberty and not args.liberty.is_file():
        raise SystemExit(f"Missing Liberty library: {args.liberty}")
    args.output.mkdir(parents=True, exist_ok=True)
    cmds = ["read_verilog -sv " + " ".join(quoted(path) for path in sources), f"hierarchy -check -top {top}", f"synth -top {top}", "check -assert"]
    if args.liberty:
        cmds += [f"dfflibmap -liberty {quoted(args.liberty)}", f"abc -liberty {quoted(args.liberty)}", "clean", "check -assert"]
    stat = "stat -json" + (f" -liberty {quoted(args.liberty)}" if args.liberty else "")
    cmds += [f"tee -o {quoted(args.output / 'statistics.json')} {stat}", f"write_verilog -noattr {quoted(args.output / 'netlist.v')}"]
    script = args.output / "synthesis.ys"
    script.write_text("\n".join(cmds) + "\n")
    version = subprocess.run([args.yosys, "-V"], capture_output=True, text=True, check=True).stdout.strip()
    result = subprocess.run([args.yosys, "-s", str(script.resolve())], cwd=ROOT, capture_output=True, text=True)
    (args.output / "synthesis.log").write_text(result.stdout + result.stderr, encoding="utf-8")
    evidence = collect()
    evidence.update({"yosys_version": version, "exit_code": result.returncode, "library": str(args.liberty) if args.liberty else None, "scope": "mapped synthesis screening" if args.liberty else "technology-independent synthesis screening; not silicon area/timing"})
    (args.output / "manifest.json").write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    print(f"Yosys exit={result.returncode}; reports: {args.output}")
    raise SystemExit(result.returncode)

if __name__ == "__main__":
    main()

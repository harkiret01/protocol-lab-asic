"""Run Yosys screening. Default cells are generic, not silicon area or timing."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import time
import yaml
from manifest import collect

ROOT = Path(__file__).resolve().parents[1]

def quoted(path: Path) -> str:
    return '"' + path.resolve().as_posix().replace('"', '\\"') + '"'

def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--yosys", default=shutil.which("yosys") or shutil.which("yowasp-yosys") or "yosys")
    parser.add_argument("--liberty", type=Path)
    parser.add_argument("--macro-liberty", type=Path, action="append", default=[])
    parser.add_argument("--define", action="append", default=[])
    parser.add_argument("--engines", type=int, choices=(1, 2), default=2)
    parser.add_argument("--imem-aw", type=int, choices=(5, 6, 7, 8), default=6)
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
    for library in args.macro_liberty:
        if not library.is_file():
            raise SystemExit(f"Missing macro Liberty library: {library}")
    if any(not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*(=[A-Za-z_0-9]+)?", define) for define in args.define):
        raise SystemExit("Invalid preprocessor define")
    args.output.mkdir(parents=True, exist_ok=True)
    cmds = ["read_liberty -lib " + quoted(path) for path in args.macro_liberty]
    defines = " ".join("-D" + define for define in args.define)
    cmds += ["read_verilog -sv " + defines + " " + " ".join(quoted(path) for path in sources),
            f"chparam -set NUM_ENGINES {args.engines} -set IMEM_AW {args.imem_aw} {top}",
            f"hierarchy -check -top {top}", f"rename -top {top}", f"synth -flatten -top {top}", "check -assert"]
    cmds += [f"tee -o {quoted(args.output / 'generic_statistics.json')} stat -json"]
    if args.liberty:
        cmds += [f"read_liberty -lib {quoted(args.liberty)}", f"dfflibmap -liberty {quoted(args.liberty)}", f"abc -liberty {quoted(args.liberty)}", "clean", "check -assert"]
    stat = "stat -json" + (f" -liberty {quoted(args.liberty)}" if args.liberty else "") + "".join(" -liberty " + quoted(path) for path in args.macro_liberty)
    cmds += [f"tee -o {quoted(args.output / 'statistics.json')} {stat}", f"write_verilog -noattr {quoted(args.output / 'netlist.v')}"]
    script = args.output / "synthesis.ys"
    script.write_text("\n".join(cmds) + "\n")
    version = subprocess.run([args.yosys, "-V"], capture_output=True, text=True, check=True).stdout.strip()
    evidence = collect()
    rtl_hash = hashlib.sha256(json.dumps({k:v for k,v in evidence["source_files"].items() if k.startswith("src/")}, sort_keys=True).encode()).hexdigest()
    command = [args.yosys, "-s", str(script.resolve())]
    started = time.perf_counter()
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    elapsed = time.perf_counter() - started
    (args.output / "synthesis.log").write_text(result.stdout + result.stderr, encoding="utf-8")
    evidence.update({"yosys_version": version, "exit_code": result.returncode, "library": str(args.liberty) if args.liberty else None, "scope": "mapped synthesis screening" if args.liberty else "technology-independent synthesis screening; not silicon area/timing"})
    evidence.update({"command": command, "script_sha256": hashlib.sha256(script.read_bytes()).hexdigest(),
                     "elapsed_seconds": elapsed, "parameters": {"NUM_ENGINES": args.engines, "IMEM_AW": args.imem_aw},
                     "source_changed_during_run": collect()["source_sha256"] != evidence["source_sha256"],
                     "rtl_sha256": rtl_hash,
                     "rtl_changed_during_run": any(digest != hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name,digest in evidence["source_files"].items() if name.startswith("src/")),
                     "library_sha256": hashlib.sha256(args.liberty.read_bytes()).hexdigest() if args.liberty else None})
    evidence["defines"] = args.define
    evidence["macro_libraries"] = {str(path.resolve()):hashlib.sha256(path.read_bytes()).hexdigest() for path in args.macro_liberty}
    (args.output / "manifest.json").write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    print(f"Yosys exit={result.returncode}; reports: {args.output}")
    raise SystemExit(result.returncode)

if __name__ == "__main__":
    main()

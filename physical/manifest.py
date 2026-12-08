"""Record exact source/build provenance without interpreting it as sign-off."""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]

def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()

def git(*args: str) -> str | None:
    result = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, check=False)
    return result.stdout.strip() if result.returncode == 0 else None

def collect() -> dict:
    inputs = [ROOT / "info.yaml", ROOT / "physical/toolchain.lock.json", ROOT / "odb_stripes.py"]
    inputs.extend(ROOT.glob("librelane_plugin_*.py"))
    for folder in ("src", "physical", ".github/workflows", "test", "tools", "programs"):
        for path in (ROOT / folder).rglob("*"):
            if path.is_file() and not any(part in {"__pycache__", "sim_build", "output"} for part in path.parts):
                if path.suffix not in {".pyc", ".vcd", ".fst", ".xml"} and path.name not in {"gate_level_netlist.v", "config_merged.json", "user_config.json"}:
                    inputs.append(path)
    hashes = {path.relative_to(ROOT).as_posix(): digest(path) for path in sorted(set(inputs)) if path.is_file()}
    serialized = json.dumps(hashes, sort_keys=True, separators=(",", ":")).encode()
    build_files = {}
    for folder in (ROOT / "tt_submission", ROOT / "runs/wokwi"):
        if folder.exists():
            for path in folder.rglob("*"):
                if path.is_file() and (path.name in {"pdk.json", "resolved.json", "metrics.json", "metrics.csv"} or path.suffix in {".gds", ".oas", ".lef", ".sdc", ".spef", ".sdf"} or path.name.endswith((".gds.gz", ".oas.gz"))):
                    build_files[path.relative_to(ROOT).as_posix()] = digest(path)
    pdk_file = ROOT / "tt_submission/pdk.json"
    return {
        "schema_version": 1,
        "captured_at_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": git("rev-parse", "HEAD"),
        "git_dirty": bool(git("status", "--porcelain")),
        "source_sha256": hashlib.sha256(serialized).hexdigest(),
        "source_files": hashes,
        "expected_toolchain": json.loads((ROOT / "physical/toolchain.lock.json").read_text()),
        "actual_build_pdk": json.loads(pdk_file.read_text()) if pdk_file.is_file() else None,
        "build_files": build_files,
        "host": {"python": sys.version.split()[0], "platform": platform.platform()},
        "ci": {key: os.environ.get(key) for key in ("GITHUB_SHA", "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT")},
        "interpretation": "Provenance only. File presence or hashing does not establish functional, timing, or precheck success. Runtime protocol assumptions are separate from SDC constraints.",
    }

def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "evidence/physical/manifest.json")
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(collect(), indent=2) + "\n", encoding="utf-8")
    print(args.output)

if __name__ == "__main__":
    main()

"""Fetch unmodified, checksum-pinned IHP SRAM views for simulation/inspection."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import urllib.request

ROOT=Path(__file__).resolve().parents[1]

def main()->None:
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,default=ROOT/"build/pdk/sram")
    parser.add_argument("--models-only",action="store_true")
    args=parser.parse_args()
    lock=json.loads((ROOT/"physical/sram_views.lock.json").read_text())
    args.output.mkdir(parents=True,exist_ok=True)
    for name,item in lock["files"].items():
        if args.models_only and not name.endswith(".v"):continue
        path=args.output/name
        if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest()!=item["sha256"]:
            with urllib.request.urlopen(item["url"],timeout=60) as response:
                data=response.read()
            if hashlib.sha256(data).hexdigest()!=item["sha256"]:
                raise SystemExit(f"Checksum mismatch: {name}")
            path.write_bytes(data)
        print(f"Verified {name}")

if __name__=="__main__":main()

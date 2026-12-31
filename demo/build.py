#!/usr/bin/env python3
"""Stage a static prover demo in demo/build without modifying repository inputs."""

from hashlib import sha256
import json
from pathlib import Path
from shutil import copyfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PYODIDE_VERSION = "0.27.7"


def build(output):
    examples = json.loads((HERE / "examples.json").read_text(encoding="utf-8"))
    files = {}
    inputs = [*sorted((ROOT / "tools").glob("plproof_*.py")),
              *(ROOT / "tools" / name for name in
                ("plasm.py", "plmodel.py", "plreceiver.py", "plprove.py"))]
    for example in examples:
        stem = example["stem"]
        inputs.extend((ROOT / "contracts" / f"{stem}.json", ROOT / "programs" / f"{stem}.plasm"))
        source = inputs[-1].read_text(encoding="utf-8")
        edits = []
        for label, before, after in example["edits"]:
            if source.count(before) != 1:
                raise ValueError(f"{stem}: edit {label!r} must match exactly once")
            edits.append({"label": label, "source": source.replace(before, after, 1)})
        example.update(source=source, edits=edits)
    inputs.extend(HERE / name for name in
                  ("index.html", "style.css", "app.js", "worker.js", "prove_demo.py", "timing_only.py", "examples.json"))
    for source in inputs:
        name = str(source.relative_to(ROOT)) if source.parent.name in ("programs", "contracts") else source.name
        target = output / name
        target.parent.mkdir(parents=True, exist_ok=True)
        copyfile(source, target)
        files[name] = sha256(target.read_bytes()).hexdigest()
    worker_files = [name for name in files if name.endswith((".py", ".json", ".plasm"))]
    manifest = {"pyodide": PYODIDE_VERSION, "examples": examples,
                "files": files, "worker_files": worker_files}
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


if __name__ == "__main__":
    build(HERE / "build")
    print("Static site generated in demo/build")

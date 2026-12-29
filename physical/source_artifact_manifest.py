#!/usr/bin/env python3
"""Bind a downloaded Tiny Tapeout GDS artifact set to Git hardware inputs."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

from manifest import ROOT
from check_signoff import last_step

GDS_WORKFLOW = ".github/workflows/gds.yaml"
HARDWARE_FILES = {
    "info.yaml", GDS_WORKFLOW, ".gitmodules", "odb_stripes.py",
    "physical/toolchain.lock.json", "physical/sram_views.lock.json",
}
ACTIONS_CHECKS = ("gds", "precheck", "gl_test")


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, stderr=subprocess.PIPE)


def commit_id(ref):
    return git("rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}").decode().strip()


def digest(path):
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        for data in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(data)
    return sha.hexdigest()


def hardware_inputs(commit):
    """Read tracked bytes from Git, including RTL, constraints and layout hooks."""
    inputs = {}
    for entry in git("ls-tree", "-r", "-z", commit).decode().split("\0"):
        if not entry:
            continue
        info, name = entry.split("\t", 1)
        mode, kind, object_id = info.split()
        plugin = name.startswith("librelane_plugin_") and "/" not in name and name.endswith(".py")
        if kind == "commit":
            inputs[name] = {"mode": mode, "gitlink_commit": object_id}
        elif name in HARDWARE_FILES or name.startswith("src/") or plugin:
            inputs[name] = {"mode": mode, "sha256": hashlib.sha256(git("cat-file", "blob", object_id)).hexdigest()}
    if "info.yaml" not in inputs or GDS_WORKFLOW not in inputs or not any(p.startswith("src/") for p in inputs):
        raise ValueError(f"missing required hardware inputs at {commit}")
    return inputs


def actions_api(repo, endpoint):
    return json.loads(subprocess.check_output(["gh", "api", f"repos/{repo}/actions/{endpoint}"],
                                              cwd=ROOT, stderr=subprocess.PIPE))


def run_identity(args):
    if args.offline_run_commit:
        return {
            "id": args.run,
            "head_sha": commit_id(args.offline_run_commit),
            "source": "caller-supplied historical run commit; archived src files checked separately",
            "actions_checks": {name: "PENDING" for name in ACTIONS_CHECKS},
        }
    if args.run_metadata:
        run = json.loads(args.run_metadata.read_text())
        source = "saved GitHub Actions run metadata"
        jobs_path = args.run_metadata.with_name("jobs.json")
        jobs = json.loads(jobs_path.read_text()).get("jobs", []) if jobs_path.is_file() else []
    else:
        run = actions_api(args.repo, f"runs/{args.run}")
        attempt = run.get("run_attempt")
        jobs = actions_api(args.repo, f"runs/{args.run}/attempts/{attempt}/jobs").get("jobs", [])
        source = "GitHub Actions API"
    if run.get("id") != args.run or run.get("path") != GDS_WORKFLOW:
        raise ValueError("run metadata does not identify the requested GDS workflow run")
    if not re.fullmatch(r"[a-f0-9]{40}", run.get("head_sha", "")):
        raise ValueError("run metadata lacks a full head SHA")
    checks = {}
    for name in ACTIONS_CHECKS:
        matches = [job for job in jobs if job.get("name") == name]
        if matches:
            if len(matches) != 1 or f"/actions/runs/{args.run}/" not in matches[0].get("html_url", ""):
                raise ValueError(f"{name} job metadata does not uniquely match GDS run {args.run}")
            result = matches[0].get("conclusion")
            checks[name] = "PASS" if result == "success" else "FAIL" if result == "failure" else "PENDING"
        else:
            checks[name] = "PENDING"
    return {
        "id": args.run, "head_sha": commit_id(run["head_sha"]), "source": source,
        "run_attempt": run.get("run_attempt"), "actions_status": run.get("status"),
        "actions_conclusion": run.get("conclusion"), "actions_checks": checks,
    }


def compare_inputs(expected, actual):
    mismatch = sorted(name for name in expected.keys() | actual.keys() if expected.get(name) != actual.get(name))
    if mismatch:
        raise ValueError("GDS run hardware inputs differ: " + ", ".join(mismatch))


def artifact_file(root, path):
    if not path.is_file() or not path.resolve().is_relative_to(root):
        raise ValueError(f"missing or invalid artifact {path.relative_to(root)}")
    return {"path": path.relative_to(root).as_posix(), "sha256": digest(path), "bytes": path.stat().st_size}


def verify_archived_src(root, logs, inputs):
    verified = {}
    for name, data in inputs.items():
        if name.startswith("src/"):
            actual = artifact_file(root, logs / name)
            if actual["sha256"] != data["sha256"]:
                raise ValueError(f"archived source disagrees with run commit: {name}")
            verified[name] = actual
    return verified


def check_results(root, run):
    result = subprocess.run([sys.executable, str(ROOT / "physical/check_signoff.py"), str(run)],
                            cwd=ROOT, check=False, capture_output=True, text=True)
    records = {}
    for line in result.stdout.splitlines():
        label, detail, name = line.split(" | ", 2)
        check, status = label.rsplit(" ", 1)
        path = run / name
        records[check] = {
            "status": "PENDING" if status == "MISSING" else status,
            "detail": detail,
            "report": artifact_file(root, path) if path.is_file() else None,
        }
    if result.returncode not in (0, 1) or not records:
        raise ValueError(f"sign-off result parser failed with exit {result.returncode}")
    return records


def tool_versions(root, run, commit):
    pdk = run / "pdk.json"
    observed = json.loads(pdk.read_text())
    evidence = {"flow_and_pdk": artifact_file(root, pdk)}
    for name, step, file, pattern in (
        ("yosys", "yosys-synthesis", "yosys-synthesis.log", r"^ (Yosys [\d.]+) \(git sha1 ([0-9a-f]+)"),
        ("verilator", "verilator-lint", "verilator-lint.log", r"(Verilator [0-9][^\n]+)"),
        ("magic", "magic-writelef", "magic-writelef.log", r"^(Magic [^\n]+)"),
        ("netgen", "netgen-lvs", "netgen-lvs.log", r"^(Netgen [^\n]+)"),
        ("openroad", "openroad-floorplan", "openroad-floorplan.log", r"^(OpenROAD v?[0-9][^\n]+)"),
        ("klayout", "klayout-streamout", "klayout-streamout.log", r"^(KLayout v?[0-9][^\n]+)"),
    ):
        log = last_step(run, step) / file
        match = re.search(pattern, log.read_text(errors="replace"), re.M) if log.is_file() else None
        observed[name] = " ".join(match.groups()).strip() if match else "PENDING"
        if match:
            evidence[name] = artifact_file(root, log)
    lock = "physical/toolchain.lock.json"
    return {"declared": json.loads(git("show", f"{commit}:{lock}")),
            "observed": observed, "version_reports": evidence}


def collect(args):
    if args.run < 1:
        raise ValueError("GDS run ID must be positive")
    commit = commit_id(args.commit)
    identity = run_identity(args)
    inputs = hardware_inputs(commit)
    compare_inputs(inputs, hardware_inputs(identity["head_sha"]))

    root = args.artifacts.resolve()
    logs = root / "GDS_logs" if (root / "GDS_logs").is_dir() else root
    run = logs / "runs/wokwi"
    verified = verify_archived_src(root, logs, inputs)
    top = re.search(r'^\s*top_module:\s*["\']?(\w+)', git("show", f"{commit}:info.yaml").decode(), re.M)
    if top is None:
        raise ValueError("cannot identify top_module in info.yaml")

    final = run / "final"
    artifacts = {label: artifact_file(root, final / directory / (top[1] + suffix))
                 for label, directory, suffix in (
                     ("gds", "gds", ".gds"), ("lef", "lef", ".lef"),
                     ("netlist", "nl", ".nl.v"), ("def", "def", ".def"),
                 )}
    for label, directory, suffix in (
        ("powered_netlist", "pnl", ".pnl.v"), ("resolved_sdc", "sdc", ".sdc")
    ):
        path = final / directory / (top[1] + suffix)
        if path.is_file():
            artifacts[label] = artifact_file(root, path)
    return {
        "schema_version": 1, "requested_commit": commit, "gds_run": identity,
        "manifest_tool_sha256": digest(Path(__file__)),
        "report_checker_sha256": digest(ROOT / "physical/check_signoff.py"),
        "hardware_inputs": inputs, "verified_archived_src": verified,
        "final_artifacts": artifacts, "tool_versions": tool_versions(root, run, commit),
        "checks_from_downloaded_reports": check_results(root, run),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commit", required=True, help="commit whose hardware inputs must match")
    parser.add_argument("--run", required=True, type=int, help="GDS workflow run ID")
    parser.add_argument("--artifacts", required=True, type=Path, help="downloaded artifact directory")
    parser.add_argument("--output", required=True, type=Path, help="destination JSON")
    parser.add_argument("--repo", default="harkiret01/protocol-lab-asic", help="GitHub repository for API lookup")
    identity = parser.add_mutually_exclusive_group()
    identity.add_argument("--run-metadata", type=Path, help="local GitHub run JSON, with optional adjacent jobs.json")
    identity.add_argument("--offline-run-commit", help="known historical run commit for an offline trial")
    args = parser.parse_args()
    try:
        report = collect(args)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        detail = error.stderr.decode().strip() if isinstance(error, subprocess.CalledProcessError) else str(error)
        parser.exit(1, f"Source-to-artifact manifest failed: {detail}\n")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(args.output)


if __name__ == "__main__":
    main()

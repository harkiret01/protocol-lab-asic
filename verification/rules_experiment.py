"""Generate seeded waveform rules, then record every search and pin decode."""

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import random
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from plasm import assemble
from plrules import read_rules
from plsynth import search
from rules_pin_decode import check


def segment(level, nominal, tolerance=0):
    return dict(level=level, clocks=[nominal - tolerance, nominal + tolerance])


def family(rng):
    """Independent random profiles, including deliberate timing and size stress."""
    category = rng.choice(("level", "two-phase", "pulse", "skewed-pulse",
                           "one-clock", "large-frame"))
    idle = rng.randrange(2)
    active = idle ^ 1
    count = rng.randint(1, 3)
    parity = rng.choice((None, None, "odd", "even"))
    complement = rng.choice((False, False, True))
    leader, trailer = [], []
    cells = {}
    prefix = []
    if category == "level":
        width = rng.randint(12, 64)
        for bit in (0, 1):
            cells[str(bit)] = dict(segments=[segment(bit, width)])
        prefix = [dict(bits=f"{active}{rng.randrange(2)}")]
    elif category in ("two-phase", "one-clock", "large-frame"):
        if category == "one-clock":
            width, count, parity, complement = 1, 1, None, False
        elif category == "large-frame":
            width, count, complement = rng.randint(24, 44), 8, True
            parity = rng.choice(("odd", "even"))
        else:
            width = rng.randint(15, 47)
        polarity = rng.randrange(2)
        for bit in (0, 1):
            first = bit ^ polarity
            levels = (first, first ^ 1)
            if category == "large-frame":
                levels *= 2
            cells[str(bit)] = dict(segments=[segment(level, width) for level in levels])
        prefix = [dict(bits=str(active ^ polarity))]
    else:
        tolerance = rng.randint(1, 3)
        short = rng.randint(15, 22)
        long = short + rng.randint(10, 22)
        for bit, mark in enumerate((short, long)):
            low = (rng.randint(14, 61) if category == "skewed-pulse" else
                   short + long + rng.randint(5, 9) - mark)
            # In the ordinary pulse family the second width shares a period.
            if category == "pulse" and bit:
                base = cells["0"]["total"][0] + tolerance
                low = base - mark
            cells[str(bit)] = dict(segments=[segment(active, mark, tolerance),
                                             segment(idle, low, tolerance)],
                                   total=[mark + low - tolerance, mark + low + tolerance])
        if rng.randrange(2):
            leader = [segment(active, rng.randint(34, 69)), segment(idle, rng.randint(25, 55))]
        if rng.randrange(2):
            trailer = [segment(active, rng.randint(22, 61))]
    group = dict(bytes=count, order=rng.choice(("lsb", "msb")), complement=complement)
    if parity:
        group["parity"] = parity
    earliest = rng.randint(22, 41)
    return category, dict(clock_hz=40_000_000, units="clocks", idle=idle,
                          launch=[earliest, earliest + rng.randint(5, 31)],
                          quiet=rng.randint(0, 55), cells=cells, leader=leader,
                          frame=[*prefix, group], trailer=trailer)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def experiment(seed, count, rules_dir, output, max_steps):
    rules_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    paths = [*ROOT.glob("tools/plproof*.py"), *ROOT.glob("src/*.v"),
             *(ROOT / "tools" / name for name in
               ("plasm.py", "plmodel.py", "plprove.py", "plrules.py", "plrules_judge.py", "plsynth.py")),
             Path(__file__).resolve(), ROOT / "verification/rules_pin_decode.py"]
    metadata = dict(
        seed=seed, cases=count, python=sys.version.split()[0],
        source_commit=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        sources_sha256={str(path.relative_to(ROOT)): digest(path) for path in sorted(set(paths))},
        search_budget=dict(max_proofs=12, max_steps=max_steps),
    )
    totals = Counter()
    checked_vectors = 0
    concrete_errors = 0
    with output.open("x") as handle:
        handle.write(json.dumps({"experiment": metadata}, sort_keys=True) + "\n")
        for index in range(count):
            category, raw = family(rng)
            label = f"{index:03d}"
            rule_file = rules_dir / (label + ".json")
            rule_file.write_text(json.dumps(raw, indent=2) + "\n")
            rules = read_rules(rule_file)
            result = search(rules, **metadata["search_budget"])
            program = result.pop("program", None)
            if program is not None:
                (rules_dir / (label + ".plasm")).write_text(program)
                try:
                    vectors = check(assemble(program)[0], rules, result["owner"], result["loopback"],
                                    result["proof"]["limits"]["clocks"])
                except ValueError as error:
                    result["concrete_error"] = str(error)
                    concrete_errors += 1
                else:
                    result["concrete_vectors"] = vectors
                    checked_vectors += len(vectors)
            result.update(case=label, family=category, rules_sha256=digest(rule_file))
            handle.write(json.dumps(result, sort_keys=True) + "\n")
            handle.flush()
            totals[result["verdict"]] += 1
            print(label, category, result["verdict"], result["counts"], flush=True)
        summary = dict(verdicts=dict(totals), concrete_vectors=checked_vectors,
                       concrete_errors=concrete_errors)
        handle.write(json.dumps({"summary": summary}, sort_keys=True) + "\n")
    print(summary, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--count", type=int, default=100)
    parser.add_argument("--rules-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--max-steps", type=int, default=60000,
                        help="state steps per proof; the first held-out run used 3000")
    args = parser.parse_args()
    experiment(args.seed, args.count, args.rules_dir, args.output, args.max_steps)


if __name__ == "__main__":
    main()

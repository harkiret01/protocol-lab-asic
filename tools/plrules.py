"""Validate the waveform rules and construct their finite proof input set."""

import json
from pathlib import Path

MAX_INTERVAL = 0x7fffff


def integer(value, low, high, label):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{label}: expected integer in {low}..{high}")
    return value


def fields(value, required, optional, label):
    if not isinstance(value, dict):
        raise ValueError(f"{label}: expected object")
    missing = set(required) - value.keys()
    extra = value.keys() - set(required) - set(optional)
    if missing or extra:
        raise ValueError(f"{label}: missing {sorted(missing)}, unknown {sorted(extra)}")


def bounds(value, label, minimum=1):
    if not isinstance(value, list) or len(value) != 2:
        raise ValueError(f"{label}: expected inclusive [minimum, maximum] in clocks")
    lo = integer(value[0], minimum, MAX_INTERVAL, label)
    integer(value[1], lo, MAX_INTERVAL, label)


def segments(value, label):
    if not isinstance(value, list) or len(value) > 16:
        raise ValueError(f"{label}: expected up to 16 segments")
    for index, segment in enumerate(value):
        item = f"{label}[{index}]"
        fields(segment, ("level", "clocks"), (), item)
        integer(segment["level"], 0, 1, item + ".level")
        bounds(segment["clocks"], item + ".clocks")


def overlap(first, second):
    def runs(cell):
        result = []
        for segment in cell["segments"]:
            level = segment["level"]
            lo, hi = segment["clocks"]
            if result and result[-1][0] == level:
                _, previous_lo, previous_hi = result.pop()
                lo, hi = lo + previous_lo, hi + previous_hi
            result.append((level, lo, hi))
        return result

    a, b = runs(first), runs(second)
    if [level for level, _, _ in a] != [level for level, _, _ in b]:
        return False
    widths = [(max(lo, other_lo), min(hi, other_hi))
              for (_, lo, hi), (_, other_lo, other_hi) in zip(a, b)]
    if any(lo > hi for lo, hi in widths):
        return False
    lower = sum(lo for lo, _ in widths)
    upper = sum(hi for _, hi in widths)
    for cell in (first, second):
        if "total" in cell:
            lower = max(lower, cell["total"][0])
            upper = min(upper, cell["total"][1])
    return lower <= upper


def validate(rules):
    fields(rules, ("clock_hz", "units", "idle", "launch", "cells", "frame", "quiet"),
           ("leader", "trailer", "reference"), "rules")
    if rules["clock_hz"] != 40_000_000 or rules["units"] != "clocks":
        raise ValueError("rules: expected 40000000 Hz and units 'clocks'")
    if "reference" in rules and not isinstance(rules["reference"], str):
        raise ValueError("reference: expected text")
    idle = integer(rules["idle"], 0, 1, "idle")
    bounds(rules["launch"], "launch", 0)
    integer(rules["quiet"], 0, MAX_INTERVAL, "quiet")
    for field in ("leader", "trailer"):
        segments(rules.get(field, []), field)
    fields(rules["cells"], ("0", "1"), (), "cells")
    for bit, cell in rules["cells"].items():
        label = f"cells.{bit}"
        fields(cell, ("segments",), ("total",), label)
        segments(cell["segments"], label)
        if not cell["segments"]:
            raise ValueError(f"{label}: empty pattern")
        if "total" in cell:
            bounds(cell["total"], label + ".total")
            low, high = cell["total"]
            if (sum(s["clocks"][0] for s in cell["segments"]) > high
                    or sum(s["clocks"][1] for s in cell["segments"]) < low):
                raise ValueError(f"{label}: segment and cell duration ranges do not intersect")
    if overlap(rules["cells"]["0"], rules["cells"]["1"]):
        raise ValueError("cells: zero and one allow the same isolated waveform")
    frame = rules["frame"]
    if not isinstance(frame, list) or not frame or len(frame) > 32:
        raise ValueError("frame: expected 1..32 fields")
    byte_count = 0
    for index, field in enumerate(frame):
        label = f"frame[{index}]"
        if isinstance(field, dict) and "bits" in field:
            fields(field, ("bits",), (), label)
            if not isinstance(field["bits"], str) or not 1 <= len(field["bits"]) <= 64 or (
                    set(field["bits"]) - {"0", "1"}):
                raise ValueError(f"{label}.bits: expected 1..64 binary digits")
        else:
            fields(field, ("bytes", "order"), ("complement", "parity"), label)
            byte_count += integer(field["bytes"], 1, 8, label + ".bytes")
            if field["order"] not in ("lsb", "msb"):
                raise ValueError(f"{label}.order: expected 'lsb' or 'msb'")
            if type(field.get("complement", False)) is not bool:
                raise ValueError(f"{label}.complement: expected Boolean")
            if field.get("parity") not in (None, "even", "odd"):
                raise ValueError(f"{label}.parity: expected 'even' or 'odd'")
    integer(byte_count, 0, 8, "total preloaded FIFO bytes")
    initial = rules.get("leader") or (
        rules["cells"][frame[0]["bits"][0]]["segments"] if "bits" in frame[0] else None)
    if initial and initial[0]["level"] == idle:
        raise ValueError("frame start: first segment must be visible against idle")
    if initial is None and any(cell["segments"][0]["level"] == idle
                               for cell in rules["cells"].values()):
        raise ValueError("frame start: both first data segments must be visible against idle")
    return rules


def read_rules(path):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"duplicate key {key!r}")
            result[key] = value
        return result

    return validate(json.loads(Path(path).read_text(), object_pairs_hook=unique))


def input_count(rules):
    return sum(field.get("bytes", 0) for field in rules["frame"])


def cycle_bound(rules):
    largest = max(sum(s["clocks"][1] for s in cell["segments"])
                  for cell in rules["cells"].values())
    cells = sum(len(field["bits"]) if "bits" in field else field["bytes"] * (
        8 + 8 * field.get("complement", False) + bool(field.get("parity")))
                for field in rules["frame"])
    fixed = sum(s["clocks"][1] for field in ("leader", "trailer")
                for s in rules.get(field, []))
    return rules["launch"][1] + fixed + largest * cells + rules["quiet"] + 256


def proof_spec(rules, owner=3, loopback=2):
    n = input_count(rules)
    return dict(protocol="waveform_rules_v1", rules=rules, owner=owner, loopback=loopback,
                bias=rules["idle"], tx_bytes=n, max_cycles=cycle_bound(rules),
                scope=f"All {256 ** n} exactly {n}-byte preloaded TX vectors; one START, "
                      "no refill or STOP; single digital protocol pin")

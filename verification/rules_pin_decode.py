"""Independent offline decoder for the exact-grid and alternating-run fixtures."""

from bisect import bisect_right
import random

from plmodel import Machine


def observe(words, data, owner, loopback, idle, limit):
    lane = Machine(words, owner=owner)
    lane.tx.extend(data)
    samples = [idle & loopback] * 3
    slot = 0
    edges = []
    last = idle
    for clock in range(limit):
        lane.step((idle & ~loopback) | samples[slot], start=clock == 0)
        pad = (lane.pins & lane.oe) | (idle & ~lane.oe)
        samples[slot] = pad & loopback
        slot = (slot + 1) % 3
        level = pad & 1
        if level != last:
            edges.append((clock, level))
            last = level
        if not lane.running:
            if lane.fault or not lane.done or lane.oe or lane.tx:
                raise ValueError(f"invalid termination at clock {clock}, fault {lane.fault}")
            return edges, clock
    raise ValueError("ordinary model exceeded clock limit")


def tokens(rules):
    """Each entry is a set of possible wire patterns with its semantic role."""
    cells = rules["cells"]

    def options(values):
        return {bit: (cells[str(bit)]["segments"], cells[str(bit)].get("total"))
                for bit in values}

    if rules.get("leader"):
        yield "fixed", {"leader": (rules["leader"], None)}
    for field in rules["frame"]:
        if "bits" in field:
            for bit in field["bits"]:
                yield "fixed", options([int(bit)])
        else:
            for _ in range(field["bytes"]):
                for _ in range(8):
                    yield field["order"], options((0, 1))
                if field.get("parity"):
                    yield field["parity"], options((0, 1))
                if field.get("complement"):
                    for _ in range(8):
                        yield "inverse_" + field["order"], options((0, 1))
    if rules.get("trailer"):
        yield "fixed", {"trailer": (rules["trailer"], None)}


def clock_grid(patterns):
    layouts = {tuple(p["clocks"][0] for p in parts) for parts, _ in patterns.values()}
    return len(layouts) == 1 and all(p["clocks"][0] == p["clocks"][1]
                                    for parts, _ in patterns.values() for p in parts)


def decode(rules, edges, halt):
    if not edges:
        raise ValueError("missing launch edge")
    first, cursor = edges[0][0], edges[0][0]
    if not rules["launch"][0] <= first <= rules["launch"][1]:
        raise ValueError("launch outside allowed range")
    idle, quiet = rules["idle"], rules["quiet"]
    clocks = [clock for clock, _ in edges]
    levels = [level for _, level in edges]
    frame = list(tokens(rules))
    grid = all(clock_grid(patterns) for _, patterns in frame)

    def grid_end(start, parts):
        for segment in parts:
            index = bisect_right(clocks, start)
            level = levels[index - 1] if index else idle
            end = start + segment["clocks"][0]
            if level != segment["level"] or (index < len(clocks) and clocks[index] < end):
                return None
            start = end
        return start

    def run_end(start, parts, total, last):
        index = bisect_right(clocks, start) - 1
        if index < 0 or clocks[index] != start:
            return None
        begin = start
        for phase, segment in enumerate(parts):
            lo, hi = segment["clocks"]
            if index >= len(clocks) or levels[index] != segment["level"]:
                return None
            if index + 1 == len(clocks):
                if not (last and phase == len(parts) - 1 and levels[index] == idle):
                    return None
                if total:
                    lo = max(lo, total[0] - (clocks[index] - begin))
                    hi = min(hi, total[1] - (clocks[index] - begin))
                if lo > hi or clocks[index] + lo + quiet > halt:
                    return None
                return clocks[index] + lo
            width = clocks[index + 1] - clocks[index]
            if not lo <= width <= hi:
                return None
            index += 1
        end = clocks[index]
        return end if not total or total[0] <= end - begin <= total[1] else None

    payload = []
    pending = []
    for index, (role, patterns) in enumerate(frame):
        matches = []
        for bit, (parts, total) in patterns.items():
            end = (grid_end(cursor, parts) if grid else
                   run_end(cursor, parts, total, index + 1 == len(frame)))
            if end is not None:
                matches.append((bit, end))
        if len(matches) != 1:
            raise ValueError(f"wire field {index} has {len(matches)} decodings")
        bit, cursor = matches[0]
        if role == "fixed":
            continue
        if role in ("odd", "even"):
            if (bin(payload[-1]).count("1") + bit) % 2 != (role == "odd"):
                raise ValueError("wrong decoded parity")
            continue
        pending.append(bit)
        if len(pending) == 8:
            if role.endswith("msb"):
                pending.reverse()
            value = sum(bit << shift for shift, bit in enumerate(pending))
            if role.startswith("inverse_"):
                if payload[-1] ^ 255 != value:
                    raise ValueError("wrong decoded complement")
            else:
                payload.append(value)
            pending.clear()
    tail_index = bisect_right(clocks, cursor)
    if tail_index < len(clocks) or levels[-1] != idle or halt < cursor + quiet:
        raise ValueError("wrong or truncated idle tail")
    return bytes(payload)


def vectors(count):
    if count == 0:
        return [b""]
    values = [bytes([a] * count) for a in (0, 255, 0x96, 0x69, 0x55, 0xaa)]
    rng = random.Random(95701)
    while len(values) < 16:
        value = bytes(rng.randrange(256) for _ in range(count))
        if value not in values:
            values.append(value)
    return values


def check(words, rules, owner, loopback, limit, *, start=0, stop=16):
    count = sum(field.get("bytes", 0) for field in rules["frame"])
    inputs = vectors(count)[start:stop]
    for data in inputs:
        edges, halt = observe(words, data, owner, loopback, rules["idle"], limit)
        actual = decode(rules, edges, halt)
        if actual != data:
            raise ValueError(f"decoded {actual.hex()}, expected {data.hex()}")
    return [data.hex() for data in inputs]

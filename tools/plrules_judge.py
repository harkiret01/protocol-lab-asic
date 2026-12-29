"""Waveform recognizer independent of the assembler and synthesis backend."""

from plproof_bits import Limit, equal
from plproof_contracts import JUDGES, Judge, Violation, order


class RulesJudge(Judge):
    initial = (None, None)

    def __init__(self, spec, bdd, tx, peer, scenario):
        super().__init__(spec, bdd, tx, peer, scenario)
        self.rules = rules = spec["rules"]
        cells = rules["cells"]
        groups = []

        def literal(name):
            if rules.get(name):
                groups.append(((1, rules[name], None),))

        def emit(bit):
            groups.append(tuple((equal(bdd, bit, value), cells[str(value)]["segments"],
                                 cells[str(value)].get("total")) for value in (0, 1)
                                if equal(bdd, bit, value)))

        literal("leader")
        source = iter(tx)
        for field in rules["frame"]:
            if "bits" in field:
                for bit in field["bits"]:
                    emit(int(bit))
                continue
            for _ in range(field["bytes"]):
                data = order((next(source),), lsb=field["order"] == "lsb")
                for bit in data:
                    emit(bit)
                if field.get("parity"):
                    parity = int(field["parity"] == "odd")
                    for bit in data:
                        parity ^= bit
                    emit(parity)
                if field.get("complement"):
                    for bit in data:
                        emit(bit ^ 1)
        literal("trailer")
        self.groups = tuple(tuple((guard, tuple((s["level"], *s["clocks"]) for s in parts), total)
                                  for guard, parts, total in group) for group in groups)
        self.grid = self.fixed_grid()
        self.edge_timed = all(
            all(a[0] != b[0] for a, b in zip(parts, parts[1:]))
            and len(parts) == len(group[0][1])
            and parts[0][0] == group[0][1][0][0]
            and parts[-1][0] == group[0][1][-1][0]
            and (index == len(self.groups) - 1
                 or parts[-1][0] != self.groups[index + 1][0][1][0][0])
            for index, group in enumerate(self.groups) for _, parts, _ in group)

    def fixed_grid(self):
        offsets = []
        start = 0
        for group in self.groups:
            widths = tuple(lo for _, lo, _ in group[0][1])
            if any(tuple(lo for _, lo, _ in parts) != widths
                   or any(lo != hi for _, lo, hi in parts)
                   for _, parts, _ in group):
                return None
            for phase, width in enumerate(widths):
                high = 0
                for guard, parts, _ in group:
                    if parts[phase][0]:
                        high = self.bdd.apply("|", high, guard)
                offsets.append((start, high))
                start += width
        return (*offsets, (start, self.rules["idle"]))

    def wake(self, state, after):
        start, progress = state
        if start is None:
            return self.rules["launch"][1] + 1 if after <= self.rules["launch"][1] else None
        if self.grid:
            index = progress
            if index + 1 < len(self.grid):
                return start + self.grid[index + 1][0]
        elif not self.edge_timed:
            return after + 1
        return None

    def observe(self, state, obs):
        self.check_outputs(obs)
        self.check_push(obs, 0, ())
        self.terminal(obs)
        start, progress = state
        level = equal(self.bdd, obs.level(0, self.bias), 1)
        idle = self.rules["idle"]
        driven = obs.oe & 1
        if start is None:
            if self.bdd.select(level if not idle else self.bdd.invert(level)):
                start = obs.cycle
                self.window(obs, "frame launch", start, self.rules["launch"])
            else:
                self.require(obs, "missing frame launch",
                             not obs.stopped and obs.cycle <= self.rules["launch"][1])
                return state

        if self.grid:
            index = 0 if progress is None else progress
            elapsed = obs.cycle - start
            while index + 1 < len(self.grid) and elapsed >= self.grid[index + 1][0]:
                index += 1
            self.agree(obs, level, self.grid[index][1], f"grid phase {index}")
            if index < len(self.grid) - 1:
                self.require(obs, "frame phase must be driven", driven, 1)
            if obs.stopped:
                self.require(obs, "frame or quiet time incomplete",
                             elapsed >= self.grid[-1][0] + self.rules["quiet"])
            return start, index

        concrete = int(self.bdd.select(level))
        if self.edge_timed:
            return start, self.edges(progress, obs, concrete, driven)
        return start, self.sampled(progress, obs, concrete, driven)

    def agree(self, obs, actual, expected, label):
        bad = self.bdd.apply("&", self.bdd.condition, self.bdd.apply("^", actual, expected))
        if bad:
            raise Violation(bad, obs, label)

    def edges(self, progress, obs, level, driven):
        # Every phase boundary is visible, except the last if it ends in idle.
        t = obs.cycle
        if progress is None:
            progress = (0, 0, t, t, 1)
        group, phase, origin, edge, viable = progress
        if group == len(self.groups):
            self.require(obs, "quiet level", level == self.rules["idle"])
            if obs.stopped:
                self.require(obs, "quiet time incomplete", t - edge >= self.rules["quiet"])
            return progress
        first = self.groups[group][0][1]
        expected = first[phase][0]
        last_group = group == len(self.groups) - 1
        if level != expected or obs.stopped:
            good = 0
            for guard, parts, total in self.groups[group]:
                _, lo, hi = parts[phase]
                last_phase = phase == len(parts) - 1
                if last_phase and total:
                    lo = max(lo, total[0] - (edge - origin))
                    hi = min(hi, total[1] - (edge - origin))
                if obs.stopped and level == expected:
                    matched = (last_group and last_phase and lo <= hi
                               and level == self.rules["idle"]
                               and t - edge >= lo + self.rules["quiet"])
                else:
                    matched = lo <= t - edge <= hi and (
                        last_phase == (phase == len(first) - 1))
                if matched:
                    good = self.bdd.apply("|", good, guard)
            viable = self.bdd.apply("&", viable, good)
            self.agree(obs, viable, 1, f"waveform phase {group}.{phase}")
            if obs.stopped and level == expected:
                return progress
            if phase == len(first) - 1:
                group, phase, origin, viable = group + 1, 0, t, 1
            else:
                phase += 1
            edge = t
        if group == len(self.groups):
            self.require(obs, "quiet level", level == self.rules["idle"])
            if obs.stopped:
                self.require(obs, "quiet time incomplete", self.rules["quiet"] == 0)
        else:
            self.require(obs, "frame phase must be driven", driven, 1)
        return group, phase, origin, edge, viable

    def sampled(self, progress, obs, level, driven):
        # A timed NFA for rules with hidden boundaries or different phase
        # counts. Keep a Boolean guard for each possible segmentation.
        t = obs.cycle
        rows = [(0, -1, 0, t, t, 1)] if progress is None else progress
        work = list(rows)
        next_rows = {}
        accepted = 0
        enabled = equal(self.bdd, driven, 1)
        visited = 0
        while work:
            visited += 1
            if visited > 16384:
                raise Limit("waveform segmentation limit")
            group, choice, phase, origin, edge, guard = work.pop()
            if group == len(self.groups):
                if level == self.rules["idle"]:
                    if t - edge >= self.rules["quiet"]:
                        accepted = self.bdd.apply("|", accepted, guard)
                    key = group, 0, 0, 0, max(edge, t - self.rules["quiet"])
                    next_rows[key] = self.bdd.apply("|", next_rows.get(key, 0), guard)
                continue
            if choice == -1:
                for i, (selector, _, _) in enumerate(self.groups[group]):
                    term = self.bdd.apply("&", guard, selector)
                    if term:
                        work.append((group, i, 0, t, t, term))
                continue
            _, parts, total = self.groups[group][choice]
            want, lo, hi = parts[phase]
            duration = t - edge
            if duration >= lo:
                if phase + 1 < len(parts):
                    work.append((group, choice, phase + 1, origin, t, guard))
                elif not total or total[0] <= t - origin <= total[1]:
                    work.append((group + 1, -1, 0, t, t, guard))
            if duration < hi and level == want and not obs.stopped:
                term = self.bdd.apply("&", guard, enabled)
                if term:
                    key = group, choice, phase, origin, edge
                    next_rows[key] = self.bdd.apply("|", next_rows.get(key, 0), term)
        if obs.stopped:
            self.agree(obs, accepted, 1, "frame or quiet time incomplete")
        else:
            alive = 0
            for guard in next_rows.values():
                alive = self.bdd.apply("|", alive, guard)
            self.agree(obs, alive, 1, "no matching waveform phase")
        return tuple((*key, guard) for key, guard in sorted(next_rows.items()))


JUDGES["waveform_rules_v1"] = RulesJudge


def main():
    import argparse
    import json
    from pathlib import Path

    from plasm import assemble
    from plprove import prove
    from plrules import proof_spec, read_rules

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rules", type=Path)
    parser.add_argument("program", type=Path)
    parser.add_argument("--owner", type=lambda text: int(text, 0), default=1)
    parser.add_argument("--loopback", type=lambda text: int(text, 0), default=0)
    parser.add_argument("--max-cycles", type=int, help="override clock limit for an existing program")
    args = parser.parse_args()
    try:
        rules = read_rules(args.rules)
        words = assemble(args.program.read_text())[0]
        spec = proof_spec(rules, args.owner, args.loopback)
        report = prove(words, spec, max_cycles=args.max_cycles)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))
    return 0 if report["verdict"] == "PROVED" else 1


if __name__ == "__main__":
    raise SystemExit(main())

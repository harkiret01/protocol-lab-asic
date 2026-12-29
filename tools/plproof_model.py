"""Symbolic data adapter for the existing concrete engine cycle semantics."""

from copy import copy

from plmodel import HALF, MASK, Machine
from plproof_bits import Fork, equal, key


class SymbolicMachine(Machine):
    def __init__(self, words, bdd, **options):
        super().__init__(words, **options)
        self.bdd = bdd

    def fork(self):
        other = copy(self)
        other.tx = self.tx.copy()
        other.rx = self.rx.copy()
        other.events = self.events.copy()
        other.pending = self.pending.copy() if self.pending is not None else None
        other.stream = copy(self.stream)
        other.symbol_states = self.symbol_states.copy()
        return other

    def execute(self, pins, rx_full):
        try:
            super().execute(pins, rx_full)
        except Fork:
            # A level WAIT can make a symbolic decision as it enters. Other
            # execution forks are JMP decisions before any architectural write.
            self.pending = None
            raise

    def wait_matches(self, pins):
        # Resolve the branch before updating edge history. A split can retry
        # this clock with the narrower condition, including at the timeout edge.
        pending = self.pending
        level = (pins >> pending["pin"]) & 1
        mode = pending["mode"]
        match = equal(self.bdd, level, mode if mode < 2 else int(mode == 2))
        if mode >= 2:
            old = equal(self.bdd, pending["last"], int(mode == 3))
            match = self.bdd.apply("&", old, match)
        result = self.bdd.select(match)
        pending["last"] = level
        return result

    def next_action(self, observed, input_edge):
        """Earliest clock with a possible change to externally visible state."""
        if not self.running:
            return input_edge
        if self.stream:
            return self.stream.next_symbol
        if not self.pending:
            return self.cycle if self.l1 else self.next_exec
        pending = self.pending
        expires = self.cycle + ((pending["expires"] - self.time) & MASK)
        if pending["kind"] == "WAIT":
            level = (observed >> pending["pin"]) & 1
            if pending["mode"] < 2:
                match = equal(self.bdd, level, pending["mode"])
            else:
                # Stable identical samples cannot be a new edge.
                match = self.bdd.invert(equal(self.bdd, level, pending["last"]))
            if self.bdd.apply("&", self.bdd.condition, match):
                return self.cycle
            return min(expires, input_edge)
        if pending["kind"] == "PULL" and self.tx:
            return self.cycle
        return expires

    def skip(self, cycle):
        # The anchor's sticky expired flag can change during a silent span.
        # Include all skipped clocks, excluding the destination clock.
        if self.cycle < cycle:
            if self.running:
                remaining = (self.anchor + HALF - self.time) & MASK
                if ((self.time - self.anchor) & MASK) >= HALF or remaining < cycle - self.cycle:
                    self.anchor_expired = True
            self.last_event = None
            self.done = False
        self.cycle = cycle

    def signature(self):
        pending = (tuple((name, key(value)) for name, value in self.pending.items())
                   if self.pending else None)
        stream = tuple(vars(self.stream).values()) if self.stream else None
        return (
            self.running, self.done, self.fault, self.pc, self.next_exec,
            self.x, self.y, key(self.isr), key(self.osr), key(self.pins), key(self.oe),
            self.anchor, self.anchor_expired, self.staged, pending, stream,
            self.read_result, tuple(self.symbol_states), self.symbol_period,
            tuple(map(key, self.tx)), len(self.rx),
        )

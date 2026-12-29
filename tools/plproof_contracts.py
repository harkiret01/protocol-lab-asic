"""Pin-waveform judges. This module has no assembler or engine dependency."""

from dataclasses import dataclass

from plproof_bits import equal


def wire(value, pin):
    return (value >> pin) & 1


def order(values, *, lsb=False):
    return tuple(wire(value, i) for value in values
                 for i in (range(8) if lsb else range(7, -1, -1)))


@dataclass(frozen=True)
class Observation:
    cycle: int
    pins: object
    oe: object
    push: object
    fault: int
    done: bool
    stopped: bool
    bus: object = None

    def level(self, pin, bias):
        return wire((self.pins & self.oe) | (bias & ~self.oe), pin)


class Violation(Exception):
    def __init__(self, bad, observation, label):
        self.bad = bad
        self.observation = observation
        self.cycle = observation.cycle
        self.label = label


class Judge:
    initial = ()

    def __init__(self, spec, bdd, tx, peer, scenario):
        self.spec = spec
        self.bdd = bdd
        self.tx = tx
        self.peer = peer
        self.scenario = scenario
        self.outputs = spec["owner"]
        self.scratch = spec.get("scratch", 0)
        self.bias = spec.get("bias", 0)

    def require(self, obs, label, value, expected=True):
        bad = self.bdd.apply("&", self.bdd.condition,
                             self.bdd.invert(equal(self.bdd, value, expected)))
        if bad:
            raise Violation(bad, obs, label)

    def window(self, obs, label, duration, bounds):
        self.require(obs, f"{label}: {duration} clocks outside {bounds}",
                     bounds[0] <= duration <= bounds[1])

    def check_outputs(self, obs):
        self.require(obs, "raw value on unowned pin", obs.pins & ~self.outputs, 0)
        self.require(obs, "enable on unowned pin", obs.oe & ~self.outputs, 0)
        self.require(obs, "nonzero open-drain drive value",
                     obs.pins & self.spec.get("open_drain", 0), 0)
        if obs.stopped:
            self.require(obs, "output enable at termination", obs.oe, 0)

    def check_push(self, obs, position, expected):
        if obs.push is not None:
            self.require(obs, "unexpected RX push", position < len(expected))
            self.require(obs, f"RX push {position}", obs.push, expected[position])
            position += 1
        if obs.stopped:
            self.require(obs, "missing RX pushes", position, len(expected))
        return position

    def terminal(self, obs, fault=0):
        if obs.stopped:
            self.require(obs, "fault code", obs.fault, fault)
            self.require(obs, "HALT completion", obs.done, fault == 0)

    def wake(self, state, after):
        return None

    def complete(self, obs):
        return obs.stopped


class Grid(Judge):
    # state tracks first drive and first active cell, in observed clocks.
    initial = (False, None)

    def __init__(self, spec, bdd, tx, peer, scenario):
        super().__init__(spec, bdd, tx, peer, scenario)
        self.pin = spec["pin"]
        self.period = spec["cell"]
        profile = spec["protocol"]
        if profile == "manchester":
            cells = (0, *order(tx))
            self.cells = tuple(level for bit in cells for level in (bit ^ 1, bit))
        else:
            payload = (peer ^ spec["xor"],) if profile == "heldout" else tx
            data = order(payload, lsb=True)
            parity = spec.get("parity")
            extra = ()
            if parity is not None:
                parity_bit = int(parity == "odd")
                for bit in data:
                    parity_bit ^= bit
                extra = (parity_bit,)
            self.cells = (0, *data, *extra, 1)
        self.expected_fault = scenario.get("fault", 0)

    def wake(self, state, after):
        _, start = state
        if start is not None:
            index = (after - start) // self.period + 1
            if index <= len(self.cells):
                return start + index * self.period
        return None

    def observe(self, state, obs):
        self.check_outputs(obs)
        self.check_push(obs, 0, ())
        self.terminal(obs, self.expected_fault)
        if self.expected_fault:
            self.require(obs, "unexpected response drive in timeout case", obs.oe, 0)
            if obs.stopped:
                self.window(obs, "fault deadline", obs.cycle - self.scenario["last"], self.spec["fault_window"])
            return state

        driven, start = state
        level = obs.level(self.pin, self.bias)
        if start is None:
            active = self.cells[0]
            if self.bdd.select(equal(self.bdd, level, active)):
                start = obs.cycle
                origin = self.scenario.get("last", 0)
                self.window(obs, "first cell launch", start - origin, self.spec["launch"])
            else:
                self.require(obs, "missing first cell", not obs.stopped)
        enabled = self.bdd.select(equal(self.bdd, obs.oe, self.outputs))
        if enabled:
            driven = True
        self.require(obs, "push-pull output enables", obs.oe,
                     self.outputs if driven and not obs.stopped else 0)
        if start is not None:
            elapsed = obs.cycle - start
            index = elapsed // self.period
            stop = len(self.cells) * self.period
            tail = self.spec["tail"]
            if obs.stopped:
                self.window(obs, "completion after frame", elapsed - stop, tail)
            elif index < len(self.cells):
                self.require(obs, f"pin {self.pin} cell {index}", level, self.cells[index])
                self.require(obs, f"pin {self.pin} driven during frame", obs.oe, self.outputs)
            elif not obs.stopped:
                self.require(obs, f"pin {self.pin} idle tail", level, wire(self.bias, self.pin))
        return driven, start


class Pulses(Judge):
    initial = (False, 0, None, 0, 0, None, None)
    # Output enabled, completed marks, current rise, previous fall,
    # previous rise, last carrier rise, last carrier fall.

    def __init__(self, spec, bdd, tx, peer, scenario):
        super().__init__(spec, bdd, tx, peer, scenario)
        self.nec = spec["protocol"] == "nec"
        if self.nec:
            address, command = tx
            self.data = order((address, address ^ 255, command, command ^ 255), lsb=True)
        else:
            self.data = order(tx)
        self.count = len(self.data) + (2 if self.nec else 0)

    def datum_window(self, obs, label, width, datum, ranges):
        allowed = tuple(lo <= width <= hi for lo, hi in ranges)
        if not all(allowed):
            if any(allowed):
                self.require(obs, label, datum, int(allowed[1]))
            else:
                self.require(obs, f"{label}: {width} clocks", False)

    def observe(self, state, obs):
        self.check_outputs(obs)
        self.check_push(obs, 0, ())
        self.terminal(obs)
        enabled, count, rise, fall, previous_rise, carrier_rise, carrier_fall = state
        enabled = enabled or self.bdd.select(equal(self.bdd, obs.oe, self.outputs))
        self.require(obs, "pulse output enables", obs.oe,
                     self.outputs if enabled and not obs.stopped else 0)
        envelope = self.bdd.select(equal(self.bdd, obs.level(0, self.bias), 1))
        carrier = self.nec and self.bdd.select(equal(self.bdd, obs.level(2, self.bias), 1))
        if envelope and rise is None:
            rise = obs.cycle
            self.require(obs, "extra pulse", count < self.count)
            self.require(obs, "pulse outputs undriven", enabled and not obs.stopped)
            if count == 0:
                self.window(obs, "first pulse launch", rise, self.spec["launch"])
            elif self.nec and count == 1:
                self.window(obs, "NEC leader space", rise - fall, self.spec["leader_space"])
            elif self.nec:
                self.datum_window(obs, f"NEC space bit {count - 2}", rise - fall,
                                  self.data[count - 2], self.spec["space"])
            else:
                self.window(obs, "WS2812B cell", rise - previous_rise, self.spec["cell"])
                self.datum_window(obs, f"WS2812B low bit {count - 1}", rise - fall,
                                  self.data[count - 1], self.spec["low"])
            # The previous pulse no longer constrains the rest of this mark.
            fall = previous_rise = 0
            if self.nec:
                self.require(obs, "carrier missing at mark start", carrier)
        if carrier:
            self.require(obs, "carrier outside envelope", envelope)
            if carrier_rise is None or carrier_fall is not None:
                if carrier_rise is not None:
                    self.window(obs, "carrier period", obs.cycle - carrier_rise, self.spec["carrier_period"])
                carrier_rise, carrier_fall = obs.cycle, None
        elif carrier_rise is not None and carrier_fall is None:
            carrier_fall = obs.cycle
            self.window(obs, "carrier high", carrier_fall - carrier_rise, self.spec["carrier_high"])
        if not envelope and rise is not None:
            fall, previous_rise = obs.cycle, rise
            width = fall - rise
            if self.nec:
                self.window(obs, "NEC mark", width, self.spec["leader_mark" if count == 0 else "mark"])
                self.require(obs, "carrier ended too early",
                             carrier_fall is not None and fall - carrier_fall < self.spec["carrier_tail_max"])
                carrier_rise = carrier_fall = None
            else:
                self.datum_window(obs, f"WS2812B high bit {count}", width,
                                  self.data[count], self.spec["high"])
            rise = None
            count += 1
        if obs.stopped:
            self.require(obs, "missing complete pulses", count, self.count)
            self.window(obs, "final idle", obs.cycle - fall, self.spec["tail"])
        return enabled, count, rise, fall, previous_rise, carrier_rise, carrier_fall


class Receiver(Judge):
    initial = 0

    def observe(self, state, obs):
        self.check_outputs(obs)
        self.require(obs, "receiver drives an output", obs.oe, 0)
        self.terminal(obs, self.scenario.get("fault", 0))
        status = self.scenario.get("status", 0)
        expected = () if self.scenario.get("fault") else (0 if status == 2 else self.peer, status)
        if obs.push is not None or obs.stopped:
            self.window(obs, "UART receive result", obs.cycle - self.scenario["last"],
                        self.spec["result_windows"][str(self.scenario.get("fault", status))])
        return self.check_push(obs, state, expected)


JUDGES = {
    "uart_tx": Grid,
    "manchester": Grid,
    "heldout": Grid,
    "ws2812b": Pulses,
    "nec": Pulses,
    "uart_rx": Receiver,
}

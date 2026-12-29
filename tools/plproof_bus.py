"""SPI and I2C peers and pin judgments, independent of the instruction image."""

from itertools import product

from plproof_bits import equal, key
from plproof_contracts import JUDGES, Judge, order, wire
from plproof_peer import BUS_SCENARIOS, PEERS, Peer, inclusive


class SPIPeer(Peer):
    def __init__(self, spec, bdd, tx, data, case):
        super().__init__(spec, bdd, tx, data, case)
        self.polarity, self.phase = spec["mode"] >> 1, spec["mode"] & 1
        self.initial = (1, self.polarity, 0, 0, None, 0)
        self.bits = order((data,))

    def advance(self, state, cycle, pins, oe):
        cs, clock, index, bit, due, next_bit = state
        pad = (pins & oe) | (self.bias & ~oe)
        new_cs, new_clock = wire(pad, 3), wire(pad, 0)
        if due == cycle:
            bit, due = next_bit, None
        select = cs and not new_cs and not self.phase
        shift = not new_cs and new_clock != clock and new_clock == (self.polarity ^ self.phase)
        if (select or shift) and index < 8:
            due = cycle + self.bdd.choose_clock(f"miso_delay{index}")
            next_bit = self.bits[index]
            index += 1
            if due == cycle:
                bit, due = next_bit, None
        return (new_cs, new_clock, index, bit, due, next_bit), (pad & ~4) | (bit << 2)

    def wake(self, state):
        return state[4]


class SPIJudge(Judge):
    initial = (False, None, None, None, 0, 0, 0)

    def __init__(self, spec, bdd, tx, peer, scenario):
        super().__init__(spec, bdd, tx, peer, scenario)
        self.period = spec["half_period"]
        self.phase = spec["mode"] & 1
        self.polarity = spec["mode"] >> 1
        self.bits = order(tx)

    def wake(self, state, after):
        _, selected, first_edge, end, _, _, _ = state
        if selected is None or end is not None:
            return None
        if first_edge is None:
            return selected + self.spec["first_edge"][1] + 1
        launch = (self.phase - 1) * self.period
        times = [i * self.period for i in range(1, 16)]
        times += [launch + i * 2 * self.period + self.spec["settle_max"] for i in range(8)]
        return min((first_edge + t for t in times if first_edge + t > after), default=None)

    def observe(self, state, obs):
        self.check_outputs(obs)
        self.terminal(obs)
        enabled, selected, first_edge, end, pushed, previous, change = state
        enabled = enabled or self.bdd.select(equal(self.bdd, obs.oe, self.outputs))
        self.require(obs, "SPI enables", obs.oe, self.outputs if enabled and not obs.stopped else 0)
        select, clk, mosi = wire(obs.bus, 3), wire(obs.bus, 0), wire(obs.bus, 1)
        if not select:
            self.require(obs, "SPI selected again", end is None)
            self.require(obs, "SPI selected while released", enabled and not obs.stopped)
            if selected is None:
                selected = obs.cycle
                self.window(obs, "SPI select", selected, self.spec["launch"])
            if first_edge is None and clk != self.polarity:
                first_edge = obs.cycle
                self.window(obs, "SPI CS setup to first SCLK edge",
                            first_edge - selected, self.spec["first_edge"])
                if not self.phase:
                    self.require(obs, "SPI MOSI setup at first edge", first_edge - change >= 4)
                    self.require(obs, "SPI MOSI changed at first edge", mosi, previous)
            if first_edge is None:
                self.require(obs, "SPI missing first SCLK edge",
                             obs.cycle - selected <= self.spec["first_edge"][1])
                if self.phase:
                    self.require(obs, "SPI pin 1 pre-launch idle", mosi, 0)
                else:
                    either = self.bdd.apply("|", equal(self.bdd, mosi, 0),
                                            equal(self.bdd, mosi, self.bits[0]))
                    self.require(obs, "SPI pin 1 first-bit launch", self.bdd.select(either))
            else:
                offset = obs.cycle - first_edge
                edge = min(16, offset // self.period + 1)
                self.require(obs, "SPI pin 0 clock grid", clk, self.polarity ^ (edge & 1))
                index, age = divmod(offset + (1 - self.phase) * self.period, 2 * self.period)
                if index >= 8:
                    self.require(obs, "SPI pin 1 final bit hold", mosi, self.bits[-1])
                elif age >= self.spec["settle_max"]:
                    self.require(obs, f"SPI pin 1 bit {index}", mosi, self.bits[index])
                else:
                    before = self.bits[index - 1] if index else 0
                    either = self.bdd.apply("|", equal(self.bdd, mosi, before),
                                            equal(self.bdd, mosi, self.bits[index]))
                    self.require(obs, f"SPI pin 1 bit {index} launch window", self.bdd.select(either))
        else:
            self.require(obs, "SPI pin 0 idle polarity", clk, self.polarity)
            if selected is not None and end is None:
                end = obs.cycle
                self.require(obs, "SPI deselect before first SCLK edge", first_edge is not None)
                self.window(obs, "SPI deselect after final edge",
                            end - first_edge - 15 * self.period, self.spec["deselect"])
                self.require(obs, "SPI deselect without enabled pins", not obs.stopped)
        if obs.push is not None:
            self.require(obs, "SPI push outside transaction", first_edge is not None and end is None)
            self.require(obs, "SPI push before last sampling edge",
                         obs.cycle >= first_edge + (14 + self.phase) * self.period)
        pushed = self.check_push(obs, pushed, (self.peer,))
        if obs.stopped:
            self.require(obs, "SPI missing completed transfer", end is not None)
        if key(mosi) != key(previous):
            change = obs.cycle
        return enabled, selected, first_edge, end, pushed, mosi, change


def spi_cases(spec):
    yield {"name": "full duplex"}


def i2c_cases(spec):
    for stretch, nack in product(inclusive(spec["stretch"]), (None, 0, 1, 2)):
        yield {"name": "ACK all" if nack is None else f"NACK byte {nack + 1}",
               "nack": nack, "stretch": stretch}
    yield {"name": "stuck SCL", "fault": 4, "stretch": 0}
    yield {"name": "empty TX FIFO", "fault": 6, "stretch": 0}


def i2c_tokens(spec, tx, data, case):
    """One entry per observable control edge or nine-bit-frame data clock."""
    tokens = [("start",)]
    if case.get("fault"):
        return tokens
    nack = case["nack"]
    read = spec["protocol"] == "i2c_read"
    for index, byte in enumerate(tx):
        if read and index == 2:
            tokens.append(("restart",))
        tokens.extend(("bit", bit, bit, 1) for bit in order((byte,)))
        ack = int(nack == index)
        tokens.append(("bit", ack, 1, ack))
        if ack:
            break
    if read and nack is None:
        tokens.extend(("bit", bit, 1, bit) for bit in order((data,)))
        tokens.append(("bit", 1, 1, 1))  # controller NACK terminates one-byte read
    tokens.append(("stop",))
    return tokens


class I2CPeer(Peer):
    def __init__(self, spec, bdd, tx, data, case):
        super().__init__(spec, bdd, tx, data, case)
        tokens = i2c_tokens(spec, tx, data, case)
        self.slots = tuple(token[3] if token[0] == "bit" else 1 for token in tokens[1:])
        stuck = case.get("fault") == 4
        self.initial = (int(not stuck), 1, 0, 1, None, 1, None)
        if stuck:
            self.bias &= ~1

    def advance(self, state, cycle, pins, oe):
        scl, released, index, sda, due, next_sda, stretch_end = state
        master_scl = wire(~oe, 0)
        if due == cycle:
            sda, due = next_sda, None
        if master_scl and not released:
            stretch_end = cycle + self.case["stretch"]
        if stretch_end == cycle:
            stretch_end = None
        clock = int(bool(master_scl) and stretch_end is None and self.case.get("fault") != 4)
        if clock and not scl:
            index += 1
        if not clock and scl:
            next_sda = self.slots[index] if index < len(self.slots) else 1
            if index < len(self.slots) and key(next_sda) != key(sda):
                due = cycle + self.bdd.choose_clock(f"sda_delay{index}")
                if due == cycle:
                    sda, due = next_sda, None
        bus = clock | ((wire(~oe, 1) & sda) << 1)
        return (clock, master_scl, index, sda, due, next_sda, stretch_end), bus

    def wake(self, state):
        return min((t for t in (state[4], state[6]) if t is not None), default=None)


class I2CJudge(Judge):
    # previous SCL, SDA, last low/high/SDA change/start, token cursor,
    # high-phase bit index, number of PUSH results.
    def __init__(self, spec, bdd, tx, peer, scenario):
        super().__init__(spec, bdd, tx, peer, scenario)
        self.tokens = i2c_tokens(spec, tx, peer, scenario)
        self.fault = scenario.get("fault", 0)
        self.initial = (int(self.fault != 4), 1, None, None, None, None, 0, None, 0)
        if self.fault:
            self.expected = ()
        elif scenario["nack"] is not None:
            self.expected = (1,)
        elif spec["protocol"] == "i2c_read":
            self.expected = (peer, 0)
        else:
            self.expected = (0,)

    def minimum(self, obs, label, elapsed, minimum):
        self.require(obs, f"I2C {label} {elapsed} clocks (minimum {minimum})", elapsed >= minimum)

    def observe(self, state, obs):
        self.check_outputs(obs)
        self.terminal(obs, self.fault)
        scl, sda, fall, rise, change, start, index, sample, pushed = state
        clock, data = wire(obs.bus, 0), wire(obs.bus, 1)
        t = obs.cycle
        if self.fault == 4:
            self.require(obs, "unexpected drive during stuck-SCL fault case", obs.oe, 0)
            if obs.stopped:
                self.window(obs, "stuck-SCL timeout", t, self.spec["fault_window"])
            self.check_push(obs, 0, ())
            return state
        if self.fault == 6:
            self.check_push(obs, 0, ())
            if obs.stopped:
                self.require(obs, "empty-TX fault before START and SCL low", index == 2)
                self.require(obs, "empty-TX fault fails to release bus", obs.bus & 3, 3)
                self.window(obs, "empty-TX timeout", t, self.spec["empty_window"])
                return state
            if index == 0 and key(data) == 0:
                self.require(obs, "empty-TX START without SCL high", clock)
                start, index = t, 1
            if index == 1 and not clock:
                self.minimum(obs, "empty-TX START hold", t - start, self.spec["delimiter_setup"])
                index = 2
            self.require(obs, "empty-TX bus levels", obs.bus & 3, (3, 1, 0)[index])
            return clock, data, fall, rise, change, start, index, sample, pushed

        changed = key(data) != key(sda)
        if clock and scl and changed and not self.bdd.select(equal(self.bdd, data, sda)):
            token = self.tokens[index][0] if index < len(self.tokens) else None
            event = "stop" if self.bdd.select(equal(self.bdd, data, 1)) else (
                "start" if index == 0 else "restart")
            self.require(obs, f"I2C pin 1 {event}, expected {token}", token == event)
            if event != "start":
                self.require(obs, "missing SCL rise before bus delimiter", rise is not None)
                self.minimum(obs, f"{event} setup", t - rise, self.spec["delimiter_setup"])
            else:
                self.window(obs, "I2C begin", t, self.spec["launch"])
            if event != "stop":
                start = t
            index += 1
            sample = None
        if clock and not scl:
            self.require(obs, "SCL rising outside a transfer", 0 < index < len(self.tokens))
            self.minimum(obs, "SCL low", t - fall, self.spec["low_min"])
            if rise is not None:
                self.minimum(obs, "SCL period", t - rise, self.spec["period_min"])
            if change is not None:
                self.minimum(obs, "SDA setup", t - change, self.spec["data_setup"])
            self.require(obs, "SDA changed on SCL rising", data, sda)
            token = self.tokens[index]
            if token[0] == "bit":
                sample = index
                index += 1
            else:
                self.require(obs, "interleaved SCL pulse before delimiter", sample != -1)
                sample = -1
            rise = t
        elif scl and not clock:
            self.require(obs, "SCL falling outside a transfer", 0 < index < len(self.tokens))
            if start is not None:
                self.minimum(obs, "START hold", t - start, self.spec["delimiter_setup"])
                start = None
            if rise is not None:
                self.minimum(obs, "SCL high", t - rise, self.spec["high_min"])
            self.require(obs, "extra SCL pulse before delimiter", sample != -1)
            fall, sample = t, None
        if clock and sample is not None and sample >= 0:
            _, bit, master_release, _ = self.tokens[sample]
            self.require(obs, f"I2C pin 1 wire slot {sample}", data, bit)
            self.require(obs, f"I2C pin 1 master drive slot {sample}", wire(~obs.oe, 1), master_release)
        if changed:
            change = t
        if obs.push is not None:
            read_data = self.spec["protocol"] == "i2c_read" and pushed == 0 and not self.fault and (
                self.scenario["nack"] is None)
            if read_data:
                self.require(obs, "I2C data PUSH before all read bits", index >= len(self.tokens) - 2)
            else:
                self.require(obs, "I2C status PUSH before STOP", index == len(self.tokens))
        pushed = self.check_push(obs, pushed, self.expected)
        if obs.stopped:
            self.require(obs, "I2C missing control edge or bit", index == len(self.tokens))
            self.require(obs, "I2C idle levels at completion", obs.bus & 3, 3)
            if self.fault:
                self.window(obs, "empty-TX timeout", t, self.spec["empty_window"])
        return clock, data, fall, rise, change, start, index, sample, pushed


BUS_SCENARIOS.update(spi=spi_cases, i2c_write=i2c_cases, i2c_read=i2c_cases)
PEERS.update(spi=SPIPeer, i2c_write=I2CPeer, i2c_read=I2CPeer)
JUDGES.update(spi=SPIJudge, i2c_write=I2CJudge, i2c_read=I2CJudge)

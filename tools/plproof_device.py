"""Finite I2C device scenarios and a pin-only waveform judge."""

from itertools import product

from plproof_contracts import JUDGES, Judge, order, wire
from plproof_peer import BUS_SCENARIOS, PEERS, Peer, inclusive


def device_cases(spec):
    for start, low, high, operation in product(inclusive(spec["start"]), inclusive(spec["low"]),
                                               inclusive(spec["high"]), spec["operations"]):
        yield dict(name=operation, start=start, low=low, high=high)


class Controller:
    """Fast-mode drive schedule and the response expected on open-drain SDA."""

    def __init__(self, spec, case, data):
        self.time = case["start"]
        self.low = case["low"]
        self.high = case["high"]
        self.valid = spec["data_valid_max"]
        self.drive = {}
        self.expect = {}
        self.start(False)
        operation = case["name"]
        address = spec["address"] << 1
        register = spec["register"]
        if operation == "read-reset":
            self.send(address | 1, 0)
            self.read(0)
        elif operation == "wrong-address":
            self.send(address ^ 2, 1)
        else:
            self.send(address, 0)
            if operation == "wrong-register":
                self.send(register ^ 1, 1)
            else:
                self.send(register, 0)
                self.send(data, 0)
                self.stop()
                self.time += spec["bus_free"]
                self.start(False)
                if operation == "write-restart-read":
                    self.send(address, 0)
                    self.send(register, 0)
                    self.start(True)
                self.send(address | 1, 0)
                self.read(data)
        self.stop()
        self.end = self.time + spec["quiet_tail"]

    def start(self, repeated):
        if repeated:
            self.drive[self.time] = 2
            self.expect[self.time] = (None, None)
            self.expect[self.time + self.valid] = (1, 1)
            self.time += self.low
            self.drive[self.time] = 3
            self.time += self.high
        self.drive[self.time] = 1
        self.expect[self.time] = (1, 0)
        self.time += self.high

    def slot(self, drive, response):
        self.drive[self.time] = drive << 1
        self.expect[self.time] = (None, None)
        self.expect[self.time + self.valid] = (response, drive & response)
        self.time += self.low
        self.drive[self.time] = 1 | (drive << 1)
        self.time += self.high

    def send(self, data, ack):
        for bit in order((data,)):
            self.slot(bit, 1)
        self.slot(1, ack)

    def read(self, data):
        for bit in order((data,)):
            self.slot(1, bit)
        self.slot(1, 1)

    def stop(self):
        self.drive[self.time] = 0
        self.expect[self.time] = (None, None)
        self.expect[self.time + self.valid] = (1, 0)
        self.time += self.low
        self.drive[self.time] = 1
        self.time += self.high
        self.drive[self.time] = 3
        self.expect[self.time] = (1, 1)


class DevicePeer(Peer):
    def __init__(self, spec, bdd, tx, data, case):
        self.controller = Controller(spec, case, data)
        super().__init__(spec, bdd, tx, data, case)
        self.initial = (3, 0)
        self.drive_edges = tuple(self.controller.drive.items())

    def waveform(self):
        return {}

    def advance(self, state, cycle, pins, oe):
        drive, cursor = state
        if cursor < len(self.drive_edges) and self.drive_edges[cursor][0] == cycle:
            drive = self.drive_edges[cursor][1]
            cursor += 1
        bus = wire(drive, 0) | ((wire(drive, 1) & wire(~oe, 2)) << 2)
        return (drive, cursor), bus

    def wake(self, state):
        _, cursor = state
        return self.drive_edges[cursor][0] if cursor < len(self.drive_edges) else None


class DeviceJudge(Judge):
    def __init__(self, spec, bdd, tx, peer, scenario):
        super().__init__(spec, bdd, tx, peer, scenario)
        controller = Controller(spec, scenario, peer)
        self.edges = tuple(sorted(controller.expect.items()))
        self.end = controller.end
        self.initial = (0, 1, 1)

    def wake(self, state, after):
        cursor, _, _ = state
        return self.edges[cursor][0] if cursor < len(self.edges) else self.end

    def complete(self, obs):
        return obs.cycle == self.end

    def observe(self, state, obs):
        self.check_outputs(obs)
        self.check_push(obs, 0, ())
        self.require(obs, "I2C device prematurely stopped", not obs.stopped)
        self.require(obs, "I2C device fault", obs.fault, 0)
        cursor, release, sda = state
        if cursor < len(self.edges) and obs.cycle == self.edges[cursor][0]:
            release, sda = self.edges[cursor][1]
            cursor += 1
        if release is not None:
            self.require(obs, "I2C device pin 2 drive", wire(~obs.oe, 2), release)
            self.require(obs, "I2C device pin 2 bus data", wire(obs.bus, 2), sda)
        return cursor, release, sda


BUS_SCENARIOS["i2c_device"] = device_cases
PEERS["i2c_device"] = DevicePeer
JUDGES["i2c_device"] = DeviceJudge

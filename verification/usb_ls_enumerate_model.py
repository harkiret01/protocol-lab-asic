"""Two-engine cycle replay with external USB and sampled SPI pins."""
from copy import deepcopy
from fractions import Fraction
from functools import lru_cache

from plmodel import Machine
from usb_ls_enumerate import ControlEndpoint

HALF_SPI_CLOCKS = 18  # 1 MHz SCLK at a nominal 36 MHz core.
FRAME_CLOCKS = 128 * HALF_SPI_CLOCKS + 24


class PinModel:
    def __init__(self):
        self.lanes = [Machine([], owner=0), Machine([], owner=0)]
        self.now = 0
        self.host_line = 2
        self.pin_sync = self.pin_meta = 2
        self.action = [None, None]
        self.observation = [(0, 2, 0)]
        self.response = 0xa5000000504c0001
        self.spi = 1
        self.spi_count = self.spi_rx = self.spi_tx = 0
        self.spi_active = False
        self.frame_count = 0

    def levels(self):
        a, b = self.lanes
        oe = a.oe | b.oe
        return (a.pins & a.oe) | (b.pins & b.oe) | (self.host_line & ~oe), oe

    @property
    def flags(self):
        a, b = self.lanes
        return (bool(b.rx) << 6 | bool(a.rx) << 5 | bool(b.fault) << 4
                | bool(a.fault) << 3 | b.running << 2 | a.running << 1)

    def advance(self, target):
        while self.now < target:
            physical, _ = self.levels()
            if (physical == self.pin_sync == self.pin_meta
                    and all(action is None for action in self.action)):
                until = target
                for lane in self.lanes:
                    if not lane.running:
                        continue
                    pending = lane.pending
                    if lane.stream:
                        until = min(until, lane.stream.next_symbol)
                    elif pending and (pending["kind"] in ("WAIT_AT", "COMMIT_AT", "DELAY")
                                      or (pending["kind"] == "WAIT" and pending["mode"] < 2
                                          and ((physical >> pending["pin"]) & 1) != pending["mode"])):
                        until = min(until, self.now + ((pending["expires"] - lane.time) & 0xffffff))
                    else:
                        until = self.now
                        break
                if until > self.now:
                    for lane in self.lanes:
                        lane.cycle = until
                    self.now = until
                    continue
            for index, lane in enumerate(self.lanes):
                action = self.action[index]
                lane.step(self.pin_sync, start=action == "start", stop=action == "stop",
                          rx_full=len(lane.rx) == 8)
                self.action[index] = None
            self.pin_sync, self.pin_meta = self.pin_meta, physical
            physical, oe = self.levels()
            sample = (physical & 3, oe & 3)
            if sample != self.observation[-1][1:]:
                self.observation.append((self.now, *sample))
            self.now += 1

    def spi_pins(self, value):
        """Apply a pin transition after the host port's two synchronizer edges."""
        previous = self.spi
        self.spi = value
        if (previous ^ value) & 1:
            if value & 1:
                if self.spi_active and self.spi_count == 64:
                    return self.spi_rx
                self.response = 0xa502000000000000
            else:
                self.spi_active = True
                self.spi_count = self.spi_rx = 0
                self.spi_tx = self.response
        elif not value & 1 and self.spi_active:
            if not previous & 2 and value & 2:
                self.spi_rx = (self.spi_rx << 1) | ((value >> 2) & 1)
                self.spi_count += 1
            elif previous & 2 and not value & 2:
                self.spi_tx = (self.spi_tx << 1) & ((1 << 64) - 1)
        return None

    def frame(self, word):
        start = self.now
        self.advance(start + 2)
        self.spi_pins(0)
        # No core command is visible between CS assertion and release.
        # Replay the stable pin transitions in order, then advance the lanes
        # across their entire elapsed interval before applying the command.
        result = 0
        for bit in range(63, -1, -1):
            value = (word >> bit & 1) << 2
            self.spi_pins(value)
            self.spi_pins(value | 2)
            result = (result << 1) | (self.spi_tx >> 63 & 1)
            self.spi_pins(value)
        self.advance(start + FRAME_CLOCKS - 6)
        decoded = self.spi_pins(1)
        self.spi_active = False
        self.advance(self.now + 2)
        if decoded is not None:
            self.commit(decoded)
        self.advance(start + FRAME_CLOCKS)
        self.frame_count += 1
        return result

    def commit(self, word):
        op = word >> 56
        number = word >> 48 & 255
        address = word >> 32 & 65535
        value = word & 0xffffffff
        lane = self.lanes[number]
        status, info, data = 0, 0, 0
        if op == 0:
            info, data = 0x0200, 0x504c0001
        elif op in (1, 3, 10, 13, 14) and lane.running:
            status = 1
        elif op == 1:
            if address >= 256:
                status = 3
            else:
                lane.words.extend([0] * max(address + 1 - len(lane.words), 0))
                lane.words[address] = value
                lane.valid.add(address)
        elif op == 3:
            if value & self.lanes[1 - number].owner:
                status = 4
            else:
                lane.owner = value
        elif op in (4, 5):
            self.action[number] = "start" if op == 4 else "stop"
        elif op == 6:
            data = lane.fault << 24 | len(lane.rx) << 16 | bool(lane.rx) << 1 | lane.running
        elif op == 8:
            if not lane.rx:
                status = 5
            else:
                time, byte = lane.rx.pop(0)
                data = time << 8 | byte
        elif op == 10:
            lane.rx.clear()
            lane.tx.clear()
        elif op == 13:
            lane.valid.clear()
        elif op == 14:
            lane.l1_config = bool(value & 1)
            lane.shifter_config = bool(value & 2)
        else:
            status = 2
        self.response = 0xa5 << 56 | status << 48 | info << 32 | data

    def drive(self, wire, end, *, on_last_edge=None):
        origin = self.now
        physical, oe = self.levels()
        self.observation = [(origin, physical & 3, oe & 3)]
        for time, level in wire:
            # At an exact rising-edge tie, this ideal model samples the new pad value.
            sample = origin - (-time.numerator // time.denominator)
            self.advance(sample)
            self.host_line = level
        if on_last_edge is not None:
            on_last_edge()
        deadline = origin - (-end.numerator // end.denominator)
        if self.now > deadline:
            raise AssertionError("management host exceeded bus reset recovery interval")
        self.advance(deadline)
        return [(time - origin, line, oe) for time, line, oe in self.observation]


def run_frames(generator, frame):
    raw = None
    while True:
        try:
            word = generator.send(raw)
        except StopIteration:
            return
        raw = frame(word)


@lru_cache(maxsize=1)
def provisioned_endpoint():
    model = PinModel()
    controller = ControlEndpoint()
    run_frames(controller.load(), model.frame)
    return model, controller


class ModelLink:
    def __init__(self, rate=1, phase=0):
        # Every case starts from the same pin-loaded, running endpoint.
        self.model, self.control = deepcopy(provisioned_endpoint())
        self.rate, self.phase = Fraction(rate), Fraction(phase)
        self.turnarounds = []
        self.max_address_frames = 0
        self.max_service_frames = 0
        self.waves = []

    def __call__(self, wire, end):
        is_reset = len(wire) == 3 and wire[1][1] == 0 and wire[2][0] - wire[1][0] >= 360_000
        rate = 1 if is_reset else self.rate
        self.waves.append((wire, is_reset))
        scaled = [(Fraction(time) / rate + self.phase if i else Fraction(0), line)
                  for i, (time, line) in enumerate(wire)]
        frames = self.model.frame_count
        observation = self.model.drive(
            scaled, scaled[-1][0] + end - wire[-1][0],
            on_last_edge=self.reset_session if is_reset else None)
        # Normalize only the host EOP origin for EnumerationHost. Device bit
        # spacing remains exactly 24 clocks in the independent pin judge.
        offset = scaled[-1][0] - wire[-1][0]
        start = next((time for time, _, oe in observation if oe), None)
        if start is not None:
            self.turnarounds.append(start - scaled[-1][0])
        old_address = self.control.address
        if not is_reset:
            run_frames(self.control.service(self.model.flags), self.model.frame)
        self.max_service_frames = max(self.max_service_frames, self.model.frame_count - frames)
        if old_address != self.control.address and not is_reset:
            self.max_address_frames = max(self.max_address_frames, self.model.frame_count - frames)
        if self.model.flags & 0x18:
            raise AssertionError(f"lane fault: {[(lane.fault, lane.pc) for lane in self.model.lanes]}")
        return [(time - offset, line, oe) for time, line, oe in observation]

    def reset_session(self):
        run_frames(self.control.reset(), self.model.frame)

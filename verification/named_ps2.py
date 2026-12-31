"""Digital PS/2 target and pin monitor.

Timing and framing from Adam Chapweske, The PS/2 Mouse/Keyboard Protocol.
https://www.burtonsys.com/ps2_chapweske.htm
"""
from firmware_protocols import require


def parity(byte):
    return 1 ^ (bin(byte).count("1") % 2)


def packet(byte, wrong_parity=False, stop=1):
    return [0]+[(byte >> i) & 1 for i in range(8)]+[parity(byte)^wrong_parity, stop]


class DeviceSender:
    def __init__(self, byte, phase_ns, setup_ns, wrong_parity=False, stop=1):
        self.bits = packet(byte, wrong_parity, stop)
        self.phase = phase_ns//25
        self.setup = setup_ns//25

    def __call__(self, cycle, bus, pins, oe):
        # Start at 100 us. All low levels are open drain.
        index, offset = divmod(cycle-4000, 2*self.phase)
        clock = not (0 <= index < 11 and offset < self.phase)
        next_index = index+(offset >= 2*self.phase-self.setup)
        data = self.bits[next_index] if 0 <= next_index < 11 else 1
        return (int(not clock) | (int(not data) << 1)), 0


class DeviceReceiver:
    def __init__(self, phase_ns, start_ns, permit_ack, minimum_inhibit=4000):
        self.phase = phase_ns//25
        self.start_delay = start_ns//25
        self.permit_ack = permit_ack
        self.minimum_inhibit = minimum_inhibit
        self.inhibit = None
        self.start = None
        self.data = []

    def __call__(self, cycle, bus, pins, oe):
        if self.start is None:
            if not (bus & 1):
                if self.inhibit is None:
                    self.inhibit = cycle
            elif self.inhibit is not None:
                if cycle-self.inhibit >= self.minimum_inhibit and not (bus & 2):
                    self.start = cycle+self.start_delay
                self.inhibit = None
        if self.start is None or cycle < self.start:
            return 0, 0
        index, offset = divmod(cycle-self.start, 2*self.phase)
        if index < 11 and offset == self.phase:
            self.data.append((bus >> 1) & 1)
        valid = (len(self.data) == 11 and self.data[0] == 0 and self.data[-1] == 1
                 and sum(self.data[1:10]) % 2 == 1)
        ack = (self.permit_ack and valid and
               ((index == 10 and offset >= self.phase+400) or (index == 11 and offset < self.phase+400)))
        clock_low = index < 12 and offset < self.phase
        return int(clock_low) | (int(ack) << 1), 0


def number(bits):
    return sum(bit << i for i, bit in enumerate(bits))


def check(pins, role, byte, bad=False, stop=1, ack=True):
    require(all(not (row["pins"] & row["oe"] & 3) for row in pins.rows),
            "PS/2 line actively driven high")
    edges = pins.edges(0)
    require(edges and len(edges) % 2 == 0 and edges[0][1] == 0, "PS/2 clock pairing")
    if role == "host_tx":
        require(len(edges) == 26 and edges[1][0]-edges[0][0] >= 100_000
                and pins.level(1, edges[1][0]) == 0, "PS/2 request-to-send inhibit")
        require(edges[2][0]-edges[1][0] <= 15_000_000, "PS/2 late device clock")
        edges = edges[2:]
    else:
        require(len(edges) == 22, "PS/2 device frame clock count")
    require(all(30_000 <= b[0]-a[0] <= 50_000 for a, b in zip(edges, edges[1:])),
            "PS/2 clock phase duration")
    centers = [time for time, level in edges if level == (role == "host_tx")]
    bits = [pins.level(1, time) for time in centers]
    data_edges = pins.edges(1)
    for center in centers:
        earlier = [t for t, _ in data_edges if t <= center]
        require(earlier and center-earlier[-1] >= 5_000, "PS/2 data setup")
    require(bits[0] == 0 and number(bits[1:9]) == byte and bits[10] == stop,
            "PS/2 start, payload or stop")
    require((sum(bits[1:10]) % 2 == 1) != bad, "PS/2 parity on wire")
    if role == "host_tx":
        require(bits[11] == int(not ack) and pins.rx() == [int(not ack)], "PS/2 link ACK status")
    elif role == "host_rx":
        require(pins.rx() == [byte, 2 if not stop else int(bad)], "PS/2 receive framing/parity status")
    return {"byte": byte, "odd_parity": not bad, "stop": stop,
            "low_ns": edges[1][0]-edges[0][0]}


class HostSender:
    def __init__(self, byte, bad, stop, inhibit_ticks, setup_ticks):
        self.bits = packet(byte, bad, stop)
        self.inhibit = inhibit_ticks
        self.setup = setup_ticks
        self.index = -1
        self.clock = 1
        self.data_low = False
        self.update = None

    def __call__(self, cycle, bus, pins, oe):
        if cycle < 64:
            return 0, 0
        if cycle < 64+self.inhibit:
            return 1 | (2 if cycle >= 64+self.inhibit-240 else 0), 0
        clock = bus & 1
        if self.index == -1:
            self.data_low = True
        if self.clock and not clock:
            self.index += 1
            if self.index <= 10:
                self.update = cycle+self.setup, not self.bits[self.index]
            elif self.index == 11:
                self.data_low = False
        self.clock = clock
        if self.update and self.update[0] == cycle:
            self.data_low = self.update[1]
            self.update = None
        return 2 if self.data_low else 0, 0


def check_command(pins, byte, bad):
    edges = pins.edges(0)
    require(len(edges) == 48 and edges[1][0]-edges[0][0] >= 100_000, "PS/2 keyboard command clock count")
    incoming, outgoing = edges[2:26], edges[26:]
    for sequence in (incoming, outgoing):
        require(all(30_000 <= b[0]-a[0] <= 50_000 for a, b in zip(sequence, sequence[1:])),
                "PS/2 keyboard clock phase duration")
    bits = [pins.level(1, time) for time, level in incoming if level]
    require(bits[:11] == packet(byte, bad) and bits[-1] == 0, "PS/2 keyboard command or link ACK")
    response = [pins.level(1, time) for time, level in outgoing if not level]
    expected = 0xfa if byte == 0xf4 and not bad else 0xfe
    require(response == packet(expected), "PS/2 keyboard ACK/Resend response or parity")
    require(all(not (row["pins"] & row["oe"] & 3) for row in pins.rows),
            "PS/2 keyboard actively drove high")
    return {"command": byte, "parity_error": bad, "response": expected}

"""Classical CAN base data frame oracle, from Bosch CAN 2.0 Part A.

Source: https://www.bosch-semiconductors.com/media/ip_modules/pdf_2/canliteratur/can2spec.pdf
The peer and judge use polynomial division and wire fields. No firmware imports.
"""
from firmware_protocols import require


def value(bits):
    return int("".join(str(bit) for bit in bits), 2)


def remainder(number):
    divisor = 0xc599
    while number.bit_length() >= 16:
        number ^= divisor << (number.bit_length() - 16)
    return number


def frame(identifier, payload):
    """Peer frame through intermission, without a dominant ACK."""
    raw = f"0{identifier:011b}000{len(payload):04b}" + "".join(f"{b:08b}" for b in payload)
    raw += f"{remainder(int(raw, 2) << 15):015b}"
    stream = []
    for digit in raw:
        stream.append(int(digit))
        if len(stream) >= 5 and stream[-5:] == [stream[-1]] * 5:
            stream.append(1-stream[-1])
    return stream + [1]*13


def decode(bits):
    raw = []
    previous = None
    run = 0
    end = 19 + 15
    index = 0
    while len(raw) < end:
        bit = bits[index]
        index += 1
        run = run+1 if bit == previous else 1
        previous = bit
        raw.append(bit)
        if run == 5:
            require(bits[index] != bit, "CAN stuffing")
            previous, run = bits[index], 1
            index += 1
        if len(raw) == 19:
            require(raw[0] == 0 and raw[12:15] == [0, 0, 0], "CAN base data frame")
            dlc = value(raw[15:19])
            require(dlc <= 8, "CAN DLC")
            end += 8*dlc
    require(remainder(value(raw)) == 0, "CAN CRC")
    return value(raw[1:12]), bytes(value(raw[i:i+8]) for i in range(19, end-15, 8)), index


class Peer:
    def __init__(self, rate, identifier, payload, role, scenario, skew):
        self.period = 40_000_000 // rate
        self.expected = frame(identifier, payload)
        self.role = role
        self.scenario = scenario
        self.skew = skew
        self.start = 32 if role == "rx" else None
        self.arbitration_bit = next((i for i, bit in enumerate(self.expected[1:12], 1)
                                     if bit and self.expected[i-5:i] != [0]*5), None)
        if scenario == "corrupt_delimiter":
            self.expected[-13] = 0
        elif scenario == "corrupt_crc":
            self.expected[-14] ^= 1

    def __call__(self, cycle, bus, outputs, oe):
        txd = bus & 1
        if self.role == "tx" and self.start is None and not txd:
            self.start = cycle
        if self.start is None or cycle < self.start+self.skew:
            return 2, 2
        index = (cycle-self.start-self.skew)//self.period
        if self.role == "rx":
            remote = self.expected[index] if index < len(self.expected) else 1
        else:
            dominant = ((self.scenario == "ack" and index == len(self.expected)-12)
                        or (self.scenario == "lost" and index == self.arbitration_bit))
            remote = not dominant
        return 2, int(bool(remote and txd)) << 1


def check(pins, rate, identifier, payload, role, scenario):
    period = 1_000_000_000//rate
    if role == "tx":
        edges = pins.edges(0)
        require(edges and not edges[0][1], "CAN SOF")
        start = edges[0][0]
        require(all((time-start) % period == 0 for time, _ in edges), "CAN TX bit grid")
        if scenario == "lost":
            expected = frame(identifier, payload)
            loss = next(i for i, bit in enumerate(expected[1:12], 1)
                        if bit and expected[i-5:i] != [0]*5)
            onset = start+loss*period
            oe = pins.edges(0, "oe")
            require(pins.level(1, onset+period*3//4) == 0, "CAN arbitration peer")
            require(oe[-1][1] == 0 and onset < oe[-1][0] < onset+period,
                    "CAN arbitration release")
            require(pins.rx() == [2], "CAN arbitration status")
            return {"arbitration_bit": loss}
        length = len(frame(identifier, payload))
        require(pins.end >= start+length*period, "CAN short intermission")
        sample = lambda pin, i: pins.level(pin, start+i*period+period*3//4)
        bits = [sample(0, i) for i in range(length)]
        found_id, data, tail = decode(bits)
        require((found_id, data) == (identifier, payload), "CAN identifier/payload")
        require(bits[tail:] == [1]*13, "CAN delimiter, ACK release, EOF or intermission")
        ack = sample(1, tail+1) == 0
        require(ack == (scenario == "ack") and pins.rx() == [int(not ack)], "CAN ACK status")
        return {"id": found_id, "data": data.hex(), "ack": ack}
    # Measure the incoming frame and ACK exclusively from RXD/TXD.
    peer_edges = pins.edges(1)
    require(peer_edges and not peer_edges[0][1], "CAN RX SOF")
    start = peer_edges[0][0]
    expected = frame(identifier, payload)
    if scenario.startswith("corrupt_"):
        require(not pins.edges(0) and pins.rx() == [1], "CAN invalid frame was ACKed")
        return {"rejected_frame": True}
    ack_start = start+(len(expected)-12)*period
    tx_edges = pins.edges(0)
    require(len(tx_edges) == 2 and [bit for _, bit in tx_edges] == [0, 1]
            and abs(tx_edges[0][0]-ack_start) <= 50
            and tx_edges[1][0]-tx_edges[0][0] == period, "CAN receiver ACK timing")
    bits = [pins.level(1, start+i*period+period*3//4) for i in range(len(expected)-3)]
    found_id, data, tail = decode(bits)
    require((found_id, data) == (identifier, payload), "CAN RX identifier/payload")
    require(bits[tail:] == [1, 0]+[1]*8 and pins.rx() == [0], "CAN RX delimiters or status")
    return {"id": found_id, "data": data.hex(), "ack_skew_ns": tx_edges[0][0]-ack_start}

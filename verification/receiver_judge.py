"""Pin-only reference judges. Input is a timestamped pin-level waveform.

Ethernet and USB rules come from IEEE 802.3 and USB 2.0; the private framing
format is defined by its wire contract. No firmware, transmitter or model is
used by these judges.
"""
from bisect import bisect_right


class Wire:
    def __init__(self, trace):
        self.times, self.values = zip(*trace)
        if any(a >= b for a, b in zip(self.times, self.times[1:])):
            raise ValueError("unordered edges")

    def at(self, t):
        return self.values[bisect_right(self.times, t) - 1]


def byte_lsb(bits):
    return sum(bit << i for i, bit in enumerate(bits))


def ieee8023(trace):
    wire = Wire(trace)
    if wire.values[:2] != (0, 1):
        raise ValueError("Ethernet idle or polarity")
    start = wire.times[1] - 50  # Preamble begins with a low half-cell.
    decoded = []
    for t in range(1535 * 8):
        a = wire.at(start + t * 100 + 25)
        b = wire.at(start + t * 100 + 75)
        if a == b:
            break
        decoded.append(b)
    if len(decoded) % 8 or not 72 <= len(decoded) // 8 <= 1526:
        raise ValueError("Ethernet frame length")
    data = bytes(byte_lsb(decoded[i:i + 8]) for i in range(0, len(decoded), 8))
    if data[:8] != b"\x55" * 7 + b"\xd5":
        raise ValueError("Ethernet preamble or SFD")
    crc = 0xffffffff
    for bit in decoded[64:]:
        carry = (crc >> 31) ^ bit
        crc = ((crc << 1) & 0xffffffff) ^ (0x04c11db7 if carry else 0)
    if crc != 0xc704dd7b:
        raise ValueError("Ethernet FCS")
    return data[8:]


def usb_low_speed(trace):
    wire = Wire(trace)
    if wire.values[:2] != (2, 1):
        raise ValueError("USB low-speed idle or polarity")
    start = wire.times[1]
    period = 2000 / 3
    raw = []
    prior = 2
    for i in range(200):
        time = start + (i + 0.5) * period
        state = wire.at(time)
        if state == 0:
            t = wire.times[bisect_right(wire.times, time) - 1]
            if wire.at(t + 1.5 * period) != 0 or wire.at(t + 2.5 * period) != 2:
                raise ValueError("USB end signaling")
            break
        if state not in (1, 2):
            raise ValueError("USB invalid differential state")
        raw.append(int(state == prior))
        prior = state
    else:
        raise ValueError("USB missing SE0")
    unstuffed = []
    ones = 0
    for bit in raw:
        if ones == 6:
            if bit:
                raise ValueError("USB bad stuffed bit")
            ones = 0
        else:
            unstuffed.append(bit)
            ones = ones + 1 if bit else 0
    if ones == 6 or len(unstuffed) < 16 or byte_lsb(unstuffed[:8]) != 0x80:
        raise ValueError("USB SYNC or truncated stuff")
    pid = byte_lsb(unstuffed[8:16])
    if (pid >> 4) ^ (pid & 15) != 15:
        raise ValueError("USB PID complement")
    body = unstuffed[16:]
    if pid in (0xe1, 0x69, 0x2d):
        if len(body) != 16:
            raise ValueError("USB token length")
        width, poly, residue = 5, 0x05, 0x0c
    elif pid in (0xc3, 0x4b):
        if not 16 <= len(body) <= 80 or len(body) % 8:
            raise ValueError("USB low-speed data length")
        width, poly, residue = 16, 0x8005, 0x800d
    elif pid in (0xd2, 0x5a, 0x1e):
        if body:
            raise ValueError("USB handshake length")
        return pid, body
    else:
        raise ValueError("unsupported USB PID")
    remainder = (1 << width) - 1
    for bit in body:
        carry = (remainder >> (width - 1)) ^ bit
        remainder = ((remainder << 1) & ((1 << width) - 1)) ^ (poly if carry else 0)
    if remainder != residue:
        raise ValueError("USB CRC")
    return pid, body


def private_nrz(trace):
    wire = Wire(trace)
    if wire.values[:2] != (1, 0):
        raise ValueError("private NRZ idle or polarity")
    start = wire.times[1]
    bits = [1 ^ wire.at(start + (i + 0.5) * 125) for i in range(56)]
    if int("".join(map(str, bits[:12])), 2) != 0xd2b:
        raise ValueError("private NRZ sync")
    value = int("".join(map(str, bits[12:])), 2) ^ (0x52 << 37)
    generator = 0xc5
    for shift in range(36, -1, -1):
        if value & (1 << (shift + 7)):
            value ^= generator << shift
    if value:
        raise ValueError("private NRZ CRC")
    return bits[12:]

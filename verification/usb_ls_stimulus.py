"""Host drive fixtures for the ideal low-speed USB digital link."""
from fractions import Fraction

BIT = 24
RATES = (Fraction(197, 200), Fraction(1), Fraction(203, 200))
J, K, SE0 = 2, 1, 0


def crc(body, width, taps):
    """Reflected host-side generation; the judge uses forward residues."""
    mask = (1 << width) - 1
    shift = mask
    for byte, size in body:
        for _ in range(size):
            shift = (shift >> 1) ^ (taps if (byte ^ shift) & 1 else 0)
            byte >>= 1
    return shift ^ mask


def token(pid, address, endpoint=0):
    field = address | (endpoint << 7)
    check = crc(((field, 11),), 5, 0x14)
    return bytes([pid]) + (field | (check << 11)).to_bytes(2, "little")


def data(pid, payload):
    check = crc(((byte, 8) for byte in payload), 16, 0xa001)
    return bytes([pid]) + payload + check.to_bytes(2, "little")


def symbols(packet, *, bad_stuff=False):
    level, ones = J, 0
    result, stuffed = [], []
    for byte in b"\x80" + packet:
        for bit in range(8):
            if (byte >> bit) & 1:
                ones += 1
            else:
                level ^= 3
                ones = 0
            result.append(level)
            if ones == 6:
                stuffed.append(len(result))
                if not bad_stuff or len(stuffed) != 1:
                    level ^= 3
                result.append(level)
                ones = 0
    return result, stuffed


def edges(cells, period=BIT, start=40):
    output = [(0, J)]
    for index, cell in enumerate(cells):
        if cell != output[-1][1]:
            output.append((start + index * period, cell))
    return output


def phases(cells, period):
    """Represent all distinct edge-to-core-clock alignments in [0, 1)."""
    cuts = sorted({Fraction(0)} | {(-time) % 1 for time, _ in edges(cells, period)[1:]})
    return sorted(cuts + [(a + b) / 2 for a, b in zip(cuts, cuts[1:] + [Fraction(1)])])

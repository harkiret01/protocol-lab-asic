"""Pin-only oracles for the additional firmware examples."""
from firmware_protocols import require


def msb(bits):
    result = 0
    for bit in bits:
        result = result*2+bit
    return result


def dshot(pins, throttle, telemetry):
    """Unidirectional DShot, per Betaflight's DShot protocol reference."""
    edges = pins.edges(0)
    require(len(edges) == 32 and [value for _, value in edges] == [1, 0]*16,
            "DShot frame width or polarity")
    starts = [time for time, _ in edges[::2]]
    require(all(1640 <= b-a <= 1700 for a, b in zip(starts, starts[1:])),
            "DShot600 bit period")
    bits = []
    for (start, _), (end, _) in zip(edges[::2], edges[1::2]):
        length = end-start
        require(600 <= length <= 650 or 1225 <= length <= 1275, "DShot600 high width")
        bits.append(int(length > 1000))
    require(starts[0] >= 50_000 and pins.end-edges[-1][0] >= 50_000, "DShot idle guard")
    require(msb(bits[12:]) == msb(bits[:4]) ^ msb(bits[4:8]) ^ msb(bits[8:12]),
            "DShot checksum")
    require(msb(bits[:11]) == throttle and bits[11] == telemetry, "DShot command or telemetry bit")
    return {"throttle": throttle, "telemetry": telemetry}


def i2s(pins, expected):
    """Philips/NXP I2S bus timing, UM11732."""
    edges = pins.edges(0)
    require(len(edges) == 66 and [value for _, value in edges] == [1, 0]*33,
            "I2S clock count or polarity")
    require(all(b[0]-a[0] == 500 for a, b in zip(edges, edges[1:])), "I2S clock spacing")
    samples = [time for time, value in edges if value]
    ws = [pins.level(2, time) for time in samples]
    require(ws == [0]*16 + [1]*16 + [0], "I2S WS one-bit lead")
    transitions = [time for time, _ in pins.edges(2) if samples[0] < time < samples[-1]]
    require(transitions == [samples[16]-500, samples[32]-500], "I2S WS edge timing")
    bits = [pins.level(1, time) for time in samples[1:]]
    values = (msb(bits[:16]), msb(bits[16:]))
    for time in samples:
        require(all(not (time-100 < change <= time) for change, _ in pins.edges(1)),
                "I2S data setup")
    require(values == expected, "I2S stereo data")
    return {"left": values[0], "right": values[1]}


def hc595(pins, expected):
    """TI SN74HC595 shift/storage-register rising edge behavior."""
    shift = pins.edges(0)
    latch = pins.edges(2)
    require(len(shift) == 32 and [value for _, value in shift] == [1, 0]*16,
            "74HC595 shift clock count")
    require(all(b[0]-a[0] == 500 for a, b in zip(shift, shift[1:])) and
            len(latch) == 2 and latch[0][1] == 1 and latch[1][1] == 0,
            "74HC595 clock spacing or storage pulses")
    require(latch[0][0] > shift[-1][0] and latch[1][0]-latch[0][0] == 500,
            "74HC595 premature storage clock")
    data = []
    for time, value in shift:
        if value:
            require(all(not (time-100 < t <= time or time < t < time+25) for t, _ in pins.edges(1)),
                    "74HC595 data setup or hold")
            data.append(pins.level(1, time))
    actual = (msb(data[:8]), msb(data[8:]))
    require(actual == expected, "74HC595 chain shift order")
    return {"far": actual[0], "near": actual[1]}

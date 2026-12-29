"""SPI controller stimulus and pin monitor from Motorola SPI clock formats.

https://www.nxp.com/docs/en/reference-manual/M68HC11E.pdf
"""
from bisect import bisect_right

from firmware_protocols import require


def controller(mode, value, select, half_period):
    """Drive active-low CS with eight clocks and MSB-first MOSI."""
    idle, phase = (mode >> 1) & 1, mode & 1

    def advance(cycle, bus, pins, oe):
        elapsed = cycle-select
        if elapsed < 0 or elapsed >= 17*half_period+half_period:
            return 11, 8+idle
        window = elapsed//half_period
        active = window % 2 if window <= 16 else 0
        bit = min(7, (window-phase)//2)
        mosi = (value >> (7-bit)) & 1 if bit >= 0 else 0
        return 11, idle ^ active | (mosi << 1)
    return advance


def check(pins, mode, mosi, miso, half, phase_ns):
    phase, idle = mode & 1, mode >> 1
    select = pins.edges(3)
    require(len(select) == 2 and [bit for _, bit in select] == [0, 1], "SPI chip select")
    begin, end = select[0][0], select[1][0]
    edges = pins.edges(0)
    require(len(edges) == 16 and all(begin < t < end for t, _ in edges)
            and all(bit == (idle ^ (1-i%2)) for i, (_, bit) in enumerate(edges)), "SPI clock format")
    clocks = [begin, *(t for t, _ in edges)]
    require(all(b-a == half*25 for a, b in zip(clocks, clocks[1:])), "SPI clock spacing")
    sample = [t for t, _ in edges[phase::2]]
    edges_miso = pins.edges(2)
    edges_enable = pins.edges(2, "oe")
    require(len(edges_enable) == 2 and edges_enable[0][1] == 1 and edges_enable[1][1] == 0
            and edges_enable[1][0] >= end and edges_enable[1][0] <= end+200,
            "SPI MISO ownership")
    received = []
    setup_times = []
    for index, time in enumerate(sample):
        row = pins.rows[bisect_right(pins.times, time)-1]
        require(row["oe"] & 4, "SPI MISO late")
        read = pins.level(2, time)
        require(read == ((miso >> (7-index)) & 1), "SPI MISO sampled data")
        changed = [t for t, _ in edges_miso if t <= time]
        setup_times.append(time+phase_ns-max([edges_enable[0][0], *changed]))
        received.append(pins.level(1, time))
    actual_mosi = sum(bit << (7-i) for i, bit in enumerate(received))
    require(actual_mosi == mosi and pins.rx() == [actual_mosi], "SPI MOSI sampled data")
    return {"mode": mode, "sck_hz": 20_000_000/half, "minimum_miso_setup_ns": min(setup_times)}

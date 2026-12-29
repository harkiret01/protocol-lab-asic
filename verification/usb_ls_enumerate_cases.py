"""Pin-only EP0 traffic and expectations from USB 2.0 Chapter 9.

The fixtures own the expected device identity independently of the firmware.
"""
from usb_ls_enumeration_check import CONFIG, DEVICE, transcript
from usb_ls_stimulus import BIT, J, SE0, data, edges, symbols, token

RESET = [(0, J), (BIT, SE0), (BIT + 360_000, J)]
RESET_END = BIT + 720_000
ACK = b"\xd2"
NAK = b"\x5a"
STALL = b"\x1e"
STATUS = data(0x4b, b"")


def transfer_wire(packets):
    cells = []
    for packet in packets:
        cells.extend(symbols(packet)[0] + [SE0, SE0, J, J])
    return edges(cells)


def original_exchanges():
    yield RESET, RESET_END, None
    for packets, expected in transcript():
        # The timed management host makes the first DATA1 available before
        # the next IN, so this schedule has no planned NAK retry.
        if expected != NAK:
            wire = transfer_wire(packets)
            yield wire, wire[-1][0] + 4000, expected


def second_exchanges():
    address = 0
    transactions = []

    def setup(value):
        transactions.append(([token(0x2d, address), data(0xc3, bytes.fromhex(value))], ACK))

    def read_in(packet):
        transactions.append(([token(0x69, address)], packet))
        transactions.append(([ACK], None))

    def descriptor(kind, count, payload):
        setup(f"80 06 00 {kind:02x} 00 00 {count:02x} 00")
        for index in range(0, len(payload), 8):
            read_in(data(0x4b if index % 16 == 0 else 0xc3, payload[index:index + 8]))
        transactions.append(([token(0xe1, address), STATUS], ACK))

    def flush():
        for packets, expected in transactions:
            wire = transfer_wire(packets)
            yield wire, wire[-1][0] + 4000, expected
        transactions.clear()

    yield RESET, RESET_END, None
    setup("80 06 00 01 00 00 40 00")
    read_in(data(0x4b, DEVICE[:8]))
    yield from flush()
    yield RESET, RESET_END, None
    # A reset during descriptor service clears its queued DATA0 packet.
    transactions.append(([token(0x69, 0)], NAK))
    setup("00 05 06 00 00 00 00 00")
    read_in(STATUS)
    transactions.append(([token(0x69, 0)], None))
    address = 6
    descriptor(1, 64, DEVICE)
    descriptor(2, 9, CONFIG[:9])
    descriptor(2, len(CONFIG), CONFIG)
    setup("80 06 01 03 09 04 20 00")
    transactions.append(([token(0x69, address)], STALL))
    setup("80 0c 00 00 00 00 02 00")
    transactions.append(([token(0x69, address)], STALL))
    setup("00 09 01 00 00 00 00 00")
    read_in(STATUS)
    yield from flush()

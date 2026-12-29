"""Chapter 9 enumeration host for an ideal low-speed D+/D- link.

The link accepts a timed host waveform and returns the observed device pin/OE
trace for that interval. Host requests and observed device packets use separate
encoding and judgment. This host exercises a fixed eight-byte EP0 profile.
"""
from usb_ls_stimulus import BIT, J, SE0, data, edges, symbols, token
from usb_ls_wire import driven_packets, reply, require

CLOCKS_PER_MS = 36_000
ACK = b"\xd2"
NAK = b"\x5a"


class EnumerationHost:
    def __init__(self, link, address=42):
        self.link = link
        self.address = 0
        self.new_address = address

    def reset(self):
        reset = [(0, J), (BIT, SE0), (BIT + 10 * CLOCKS_PER_MS, J)]
        observation = self.link(reset, BIT + 20 * CLOCKS_PER_MS)
        reply(observation, BIT, None, None)

    def transfer(self, packets):
        cells = []
        for packet in packets:
            cells.extend(symbols(packet)[0] + [SE0, SE0, J, J])
        wire = edges(cells)
        host_eop = wire[-1][0]
        return self.link(wire, host_eop + 4000), host_eop

    def expect(self, packets, expected):
        trace, host_eop = self.transfer(packets)
        reply(trace, BIT, host_eop, expected)

    def setup(self, request):
        self.expect([token(0x2d, self.address), data(0xc3, request)], ACK)

    def read_data(self, pid, payload, *, lose_ack=False):
        transaction = [token(0x69, self.address)]
        expected = data(pid, payload)
        for _ in range(3):
            trace, host_eop = self.transfer(transaction)
            decoded = list(driven_packets(trace, BIT))
            if len(decoded) == 1 and decoded[0][0] == NAK:
                reply(trace, BIT, host_eop, NAK)
                continue
            reply(trace, BIT, host_eop, expected)
            if lose_ack:
                # Run the same IN again without ACKing. The retransmission
                # must repeat the entire CRC-valid DATA packet and its toggle.
                self.expect(transaction, expected)
            self.expect([ACK], None)
            return
        require(False, "NAK retry limit reached")

    def get_descriptor(self, kind, descriptor, *, lose_ack=False):
        self.setup(bytes([0x80, 6, 0, kind, 0, 0, len(descriptor), 0]))
        for offset in range(0, len(descriptor), 8):
            pid = 0x4b if offset % 16 == 0 else 0xc3
            self.read_data(pid, descriptor[offset:offset + 8],
                           lose_ack=lose_ack and offset == 0)
        self.expect([token(0xe1, self.address), data(0x4b, b"")], ACK)

    def enumerate(self, device, configuration):
        self.reset()
        self.get_descriptor(1, device[:8], lose_ack=True)
        self.setup(bytes([0, 5, self.new_address, 0, 0, 0, 0, 0]))
        self.read_data(0x4b, b"")
        self.expect([token(0x69, self.address)], None)
        self.address = self.new_address
        self.get_descriptor(1, device)
        self.get_descriptor(2, configuration)
        self.setup(bytes([0, 9, 1, 0, 0, 0, 0, 0]))
        self.read_data(0x4b, b"")

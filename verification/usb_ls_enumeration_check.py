"""Validate the enumeration host with a scripted pin peer and defective peers."""
from collections import deque

from plasm import assemble
from usb_ls_host import EnumerationHost
from usb_ls_rx import ROOT, run
from usb_ls_stimulus import data, symbols, token
from usb_ls_wire import Rejected, packet_on_wire, require

DEVICE = bytes.fromhex("12 01 00 02 00 00 00 08 fe ca 01 00 00 01 00 00 00 01")
CONFIG = bytes.fromhex("09 02 19 00 01 01 00 80 32 09 04 00 00 01 ff 00 00 00 07 05 81 03 08 00 0a")


def transcript():
    """Expected peer exchanges, including an IN NAK and a lost DATA1 ACK."""
    ack, nak = b"\xd2", b"\x5a"
    dev, cfg = DEVICE, CONFIG
    zero_status = data(0x4b, b"")
    zlp_ack = ([token(0xe1, 42), zero_status], ack)
    return [
        ([token(0x2d, 0), data(0xc3, bytes.fromhex("80 06 00 01 00 00 08 00"))], ack),
        ([token(0x69, 0)], nak),
        ([token(0x69, 0)], data(0x4b, dev[:8])),
        ([token(0x69, 0)], data(0x4b, dev[:8])),
        ([ack], None),
        ([token(0xe1, 0), zero_status], ack),
        ([token(0x2d, 0), data(0xc3, bytes.fromhex("00 05 2a 00 00 00 00 00"))], ack),
        ([token(0x69, 0)], zero_status),
        ([ack], None),
        ([token(0x69, 0)], None),
        ([token(0x2d, 42), data(0xc3, bytes.fromhex("80 06 00 01 00 00 12 00"))], ack),
        ([token(0x69, 42)], data(0x4b, dev[:8])),
        ([ack], None),
        ([token(0x69, 42)], data(0xc3, dev[8:16])),
        ([ack], None),
        ([token(0x69, 42)], data(0x4b, dev[16:])),
        ([ack], None),
        zlp_ack,
        ([token(0x2d, 42), data(0xc3, bytes.fromhex("80 06 00 02 00 00 19 00"))], ack),
        ([token(0x69, 42)], data(0x4b, cfg[:8])),
        ([ack], None),
        ([token(0x69, 42)], data(0xc3, cfg[8:16])),
        ([ack], None),
        ([token(0x69, 42)], data(0x4b, cfg[16:24])),
        ([ack], None),
        ([token(0x69, 42)], data(0xc3, cfg[24:])),
        ([ack], None),
        zlp_ack,
        ([token(0x2d, 42), data(0xc3, bytes.fromhex("00 09 01 00 00 00 00 00"))], ack),
        ([token(0x69, 42)], zero_status),
        ([ack], None),
    ]


def host_packets(wire):
    """Split driven host requests at their EOP J transitions and decode."""
    packets, pending = [], [wire[0]]
    for edge in wire[1:]:
        pending.append(edge)
        if pending[-2][1] == 0:
            packet, _ = packet_on_wire(pending, 24)
            packets.append(packet)
            pending = [edge]
    assert len(pending) == 1
    return packets


class ScriptedPeer:
    def __init__(self, defect=None):
        self.defect = defect
        self.script = deque(transcript())
        self.reset_seen = False

    def __call__(self, wire, end):
        silent = [(0, 2, 0)]
        if not self.reset_seen:
            assert [line for _, line in wire] == [2, 0, 2]
            assert wire[-1][0] - wire[-2][0] >= 360_000
            assert end - wire[-1][0] >= 360_000
            self.reset_seen = True
            return silent

        index = len(transcript()) - len(self.script)
        packets, response = self.script.popleft()
        assert host_packets(wire) == packets
        if response is None:
            return silent
        delay = 65
        if index == 3:
            if self.defect == "bad CRC16":
                response = response[:-1] + bytes([response[-1] ^ 1])
            elif self.defect == "wrong toggle":
                response = data(0xc3, DEVICE[:8])
            elif self.defect == "advanced after lost ACK":
                response = data(0x4b, DEVICE[8:16])
            elif self.defect == "late reply":
                delay = 157
        waveform = symbols(response)[0] + [0, 0, 2]
        start = wire[-1][0] + delay
        for i, level in enumerate(waveform):
            if silent[-1][1:] != (level, 3):
                silent.append((start + i * 24, level, 3))
        silent.append((start + len(waveform) * 24, 2, 0))
        return silent


def main():
    peer = ScriptedPeer()
    EnumerationHost(peer).enumerate(DEVICE, CONFIG)
    assert peer.reset_seen and not peer.script
    print("Enumeration host accepted 31 scripted exchanges and reset")
    for defect, issue in (("bad CRC16", "bad CRC16"), ("wrong toggle", "wrong reply packet"),
                          ("advanced after lost ACK", "wrong reply packet"),
                          ("late reply", "bad turnaround")):
        try:
            EnumerationHost(ScriptedPeer(defect)).enumerate(DEVICE, CONFIG)
        except Rejected as exc:
            assert str(exc) == issue, str(exc)
        else:
            raise AssertionError(f"accepted {defect}")
    print("Enumeration host rejected CRC16, toggle, lost-ACK and turnaround defects")

    # This separate source-bound check stops at the first missing device ACK.
    words, _ = assemble((ROOT / "programs/usb_ls_nak_36mhz.plasm").read_text())

    def firmware(wire, end):
        machine, _, trace = run(words, wire, end, owner=3, shifter=True)
        require(machine.fault == 0, "responder fault")
        return trace

    try:
        EnumerationHost(firmware).get_descriptor(1, DEVICE[:8])
    except Rejected as exc:
        assert str(exc) == "expected one reply", str(exc)
    else:
        raise AssertionError("restricted responder unexpectedly acknowledged EP0 SETUP")
    print("Firmware enumeration PENDING: address-zero GET_DESCRIPTOR SETUP received no ACK")


if __name__ == "__main__":
    main()

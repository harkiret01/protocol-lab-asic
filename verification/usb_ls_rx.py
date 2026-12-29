"""Source-bound replay of low-speed raw RX and the independent wire judge."""
from bisect import bisect_right
from hashlib import sha256
from fractions import Fraction
from math import ceil
from pathlib import Path

from plasm import assemble
from plmodel import Machine
from usb_ls_stimulus import BIT, J, K, SE0, RATES, data, edges, phases, symbols, token
from usb_ls_wire import Rejected, bytes_on_wire, packet_on_wire

ROOT = Path(__file__).resolve().parents[1]
TAIL = [SE0, SE0, J]


def run(words, wire, end, *, drain=True, owner=0, shifter=False, margins=None):
    machine = Machine(words, owner=owner, l1=True, shifter=shifter)
    received, output = [], [(0, J, 0)]
    edge_times, levels = zip(*wire)
    sampled_times = [ceil(time) for time in edge_times]
    clock = 0
    while clock < end:
        input_index = bisect_right(sampled_times, clock) - 1
        sync_index = max(0, bisect_right(sampled_times, clock - 2) - 1)
        pin_sync = levels[sync_index]
        if (margins is not None and machine.next_exec == clock and
                machine.pending is None and words[machine.pc] >> 28 == 4):
            prior = clock - 2 - edge_times[sync_index]
            after = edge_times[sync_index + 1] - (clock - 2)
            margins.append(min(prior, after))
        machine.step(pin_sync, start=clock == 0, rx_full=len(machine.rx) == 8)
        if drain and machine.rx:
            received.append(machine.rx.pop(0)[1])
        bus = (machine.pins & machine.oe) | (levels[input_index] & ~machine.oe)
        if machine.oe or output[-1][2]:
            if output[-1][1:] != (bus, machine.oe):
                output.append((clock, bus, machine.oe))
        if not machine.running:
            break
        clock += 1
        pending = machine.pending
        if pending and pending["kind"] in ("WAIT_AT", "DELAY"):
            # Neither instruction reads the pins while waiting. The external
            # synchronizer samples are reconstructed directly above.
            clock = max(clock, pending["expires"])
            machine.cycle = clock
    return machine, bytes(received), output


def check(words, cells, packet, margins=None, rates=RATES):
    count = 0
    for rate in rates:
        period = BIT / rate
        for phase in phases(cells, period):
            wire = edges(cells, period, start=40 + phase)
            expected, _ = bytes_on_wire(wire, period)
            assert expected == packet
            machine, received, _ = run(words, wire, int(200 + len(cells) * period), margins=margins)
            assert received == expected and machine.running and machine.fault == 0, (
                packet.hex(), rate, phase, received.hex(), machine.pc, machine.fault)
            count += 1
    return count


def reject(judge, wire, issue):
    try:
        judge(wire, BIT)
    except Rejected as exc:
        assert str(exc) == issue, str(exc)
    else:
        raise AssertionError(f"wire judge accepted {issue}")


def main():
    source = (ROOT / "programs/usb_ls_rx_36mhz.plasm").read_bytes()
    words, _ = assemble(source.decode())
    print(f"RX source SHA-256 {sha256(source).hexdigest()}, {len(words)} words")

    packets = {bytes([kind | ((kind ^ 15) << 4)]) for kind in range(16)}
    packets.update(token(pid, address, endpoint)
                   for pid in (0x2d, 0x69, 0xe1)
                   for address, endpoint in ((0, 0), (42, 0), (127, 15)))
    packets.update(data(pid, payload)
                   for pid in (0xc3, 0x4b)
                   for payload in (b"", b"\xff" * 8, b"\xaa" * 8, b"\0" * 8))
    # Put a run of six ones starting at every possible payload bit offset.
    for offset in range(59):
        packet = data(0x4b, (0x3f << offset).to_bytes(8, "little"))
        _, stuffed = symbols(packet)
        assert offset + 22 in [bit - prior for prior, bit in enumerate(stuffed)]
        packets.add(packet)

    packets.add(b"\xd2\xfc")  # Final stuffed zero immediately before EOP.
    count = 0
    for packet in sorted(packets):
        cells, _ = symbols(packet)
        count += check(words, cells + TAIL, packet)
    print(f"RX {len(packets)} packets, {count} rate/alignment cases")
    margins = []
    extra = 0
    for packet in (data(0xc3, bytes(8)), data(0x4b, b"\xff" * 8)):
        check(words, symbols(packet)[0] + TAIL, packet, margins=margins)
        extra += check(words, symbols(packet)[0] + TAIL, packet, margins=margins,
                       rates=(Fraction(399, 400), Fraction(401, 400)))
    print(f"RX {extra} additional maximum packet cases at ±0.25%")
    print(f"RX nearest pin transition at an IN on two maximum packets: {float(min(margins)):.6f} clocks")

    back_to_back = 0
    for rate in RATES:
        period = BIT / rate
        first = symbols(b"\x69")[0]
        second = symbols(b"\xd2")[0]
        combined = first + [SE0, SE0, J, J] + second + TAIL
        for phase in phases(combined, period):
            machine, received, _ = run(words, edges(combined, period, 40 + phase), 1200)
            assert machine.running and machine.fault == 0 and received == b"\x69\xd2"
            back_to_back += 1
    print(f"RX {back_to_back} back-to-back cases across rates and edge alignments")

    good = data(0xc3, b"\xff\x7e")
    cells, stuffed = symbols(good)
    invalid = [
        (symbols(good, bad_stuff=True)[0] + TAIL, "nonzero stuffed bit"),
        (cells, "missing EOP"),
        (cells + [SE0, J], "bad EOP width"),
    ]
    for broken, issue in invalid:
        wire = edges(broken)
        reject(bytes_on_wire, wire, issue)
        machine, received, _ = run(words, wire, 1800)
        assert machine.done and received == good[:len(received)], (issue, machine.pc, received)

    truncated = 0
    for cut in range(16, len(cells)):
        prefix = cells[:cut]
        raw_size = cut - sum(bit < cut for bit in stuffed) - 8
        if cut in stuffed or raw_size % 8 == 0:
            continue  # Covered by the final-stuff and length rules, respectively.
        wire = edges(prefix + TAIL)
        reject(bytes_on_wire, wire, "partial byte")
        machine, received, _ = run(words, wire, 1800)
        assert machine.done and received == good[:raw_size // 8]
        truncated += 1
    print(f"RX short/missing EOP, bad stuffing and {truncated} mid-byte cuts halted")

    for packet, issue in (
        (bytes([0x2d, 0, token(0x2d, 0)[-1] ^ 0x80]), "bad CRC5"),
        (good[:-1] + bytes([good[-1] ^ 1]), "bad CRC16"),
        (bytes([0xd3]), "bad PID complement"),
    ):
        wire = edges(symbols(packet)[0] + TAIL)
        reject(packet_on_wire, wire, issue)
        machine, received, _ = run(words, wire, 1800)
        assert machine.running and received == packet

    bad_sync = cells.copy()
    bad_sync[4] ^= 3
    wire = edges(bad_sync + TAIL)
    reject(bytes_on_wire, wire, "bad SYNC")
    machine, received, _ = run(words, wire, 1800)
    assert machine.done and not received
    no_final_stuff = symbols(b"\xd2\xfc")[0][:-1] + TAIL
    wire = edges(no_final_stuff)
    reject(bytes_on_wire, wire, "missing final stuffed bit")
    machine, received, _ = run(words, wire, 1800)
    assert machine.done and received == b"\xd2\xfc"

    longest = data(0xc3, b"\xaa" * 8)
    wire = edges(symbols(longest)[0] + TAIL)
    eagerly_drained, _, _ = run(words, wire, 4000)
    pushes = [event.cycle for event in eagerly_drained.events if event.kind == 3]
    assert len(pushes) == 11 and pushes[-1] - pushes[0] == 1920
    machine, _, _ = run(words, wire, 4000, drain=False)
    assert machine.fault == 5 and bytes(byte for _, byte in machine.rx) == longest[:8]
    print("RX bad SYNC and missing terminal stuff halted; bad CRC/PID bytes reach the host")
    print("RX FIFO: 11 pushes in 1920 clocks with eager drain; ninth undrained byte faults 5")


if __name__ == "__main__":
    main()

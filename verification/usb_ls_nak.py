"""Exercise the fixed-address responder with packet-level USB pin judgments."""
from hashlib import sha256

from plasm import assemble
from usb_ls_rx import ROOT, TAIL, run
from usb_ls_stimulus import BIT, J, RATES, data, edges, phases, symbols, token
from usb_ls_wire import Rejected, packet_on_wire, reply


def cells(packet):
    return symbols(packet)[0] + TAIL


def response(words, drive, period=BIT, phase=0):
    wire = edges(drive, period, 40 + phase)
    machine, received, output = run(words, wire, int(len(drive) * period + 800),
                                    owner=3, shifter=True)
    assert machine.running and machine.fault == 0, (machine.pc, machine.fault)
    return wire[-1][0], received, output


def reject_reply(trace, host_eop, expected, issue):
    try:
        reply(trace, BIT, host_eop, expected)
    except Rejected as exc:
        assert str(exc) == issue, str(exc)
    else:
        raise AssertionError(f"accepted {issue}")


def main():
    source = (ROOT / "programs/usb_ls_nak_36mhz.plasm").read_bytes()
    words, _ = assemble(source.decode())
    print(f"Responder SHA-256 {sha256(source).hexdigest()}, {len(words)} words")
    out = token(0xe1, 42)
    setup = token(0x2d, 42)
    request = token(0x69, 42)
    zlp = [data(pid, b"") for pid in (0xc3, 0x4b)]
    for packet in (out, setup, request, *zlp):
        assert packet_on_wire(edges(cells(packet)), BIT)[0] == packet

    delays = []
    count = 0
    for drive, expected, reported in (
        (cells(request), b"\x5a", b""),
        (cells(out) + [J] + cells(zlp[0]), b"\x5a", b""),
        (cells(out) + [J] + cells(zlp[1]), b"\x5a", b""),
        (cells(setup), None, b"\x2d"),
        (cells(out), None, b""),
    ):
        for rate in RATES:
            period = BIT / rate
            for phase in phases(drive, period):
                host_eop, received, trace = response(words, drive, period, phase)
                assert received == reported
                delay = reply(trace, BIT, host_eop, expected)
                if delay is not None:
                    delays.append(delay)
                count += 1
    print(f"Responder {count} positive/control rate/alignment cases")
    print(f"Observed turnarounds over {len(delays)} replies: "
          f"{float(min(delays)):.6f}–{float(max(delays)):.6f} clocks, "
          f"{float(min(delays) / BIT):.6f}–{float(max(delays) / BIT):.6f} bits")

    invalid = []
    for pid in (0x69, 0xe1, 0x2d):
        for address in range(128):
            if address != 42:
                invalid.append(cells(token(pid, address)))
        for endpoint in range(1, 16):
            invalid.append(cells(token(pid, 42, endpoint)))
        exact = token(pid, 42)
        for bit in range(3, 8):
            invalid.append(cells(exact[:-1] + bytes([exact[-1] ^ (1 << bit)])))
    invalid.extend((
        cells(out) + [J] + cells(zlp[0][:-1] + b"\x01"),
        cells(out) + [J] + cells(data(0xc3, b"\x00")),
        cells(zlp[0]),
    ))
    for drive in invalid:
        host_eop, received, trace = response(words, drive)
        assert not received
        reply(trace, BIT, host_eop, None)
    print(f"Responder {len(invalid)} nominal silence cases")

    host_eop, _, trace = response(words, cells(request))
    reject_reply(trace, host_eop, None, "unexpected reply")
    reject_reply([(t + 100 if t else t, line, oe) for t, line, oe in trace],
                 host_eop, b"\x5a", "bad turnaround")
    reject_reply(trace[:-1], host_eop, b"\x5a", "missing bus release")
    reject_reply(trace, host_eop, b"\xd2", "wrong reply packet")
    print("Pin judge rejects unsolicited reply, late SOP, missing release and wrong handshake")


if __name__ == "__main__":
    main()

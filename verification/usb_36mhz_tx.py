"""Replay the exact-rate DATA0 firmware through the USB pin decoder."""
from fractions import Fraction
from pathlib import Path

from plasm import assemble
from plmodel import Machine
from symbol_pin_checks import Rejected, usb

ROOT = Path(__file__).resolve().parents[1]
CLOCK_NS = Fraction(250, 9)


def trace(source):
    words, _ = assemble(source)
    machine = Machine(words, owner=3, shifter=True)
    machine.step(start=True)
    edges = [(0, 2, 0)]
    for cycle in range(1, 1600):
        machine.step(2)
        state = ((machine.pins & machine.oe) | (2 & ~machine.oe), machine.oe)
        if edges[-1][1:] != state:
            edges.append((cycle * CLOCK_NS, *state))
        if not machine.running:
            assert machine.done and machine.fault == 0
            return edges
    raise AssertionError("exceeded TX replay bound")


def main():
    source = (ROOT / "programs/usb_ls_data0_tx_36mhz.plasm").read_text()
    edges = trace(source)
    assert usb(edges) == (0xc3, b"\xff\x7e", 24 * CLOCK_NS, 3, 48 * CLOCK_NS, 24 * CLOCK_NS)
    # Corrupt a data-cell run, the source rate, or the SE0 width at the pins.
    bad_crc = list(edges)
    # Flip the isolated final data bit by adding a transition one cell ahead of EOP.
    at, line, oe = bad_crc[-4]
    se0_at = bad_crc[-3][0]
    assert se0_at - at >= 48 * CLOCK_NS
    bad_crc.insert(-3, (se0_at - 24 * CLOCK_NS, line ^ 3, oe))
    bad_eop = list(edges)
    for index in (-2, -1):
        time, line, oe = bad_eop[index]
        bad_eop[index] = (time - 24 * CLOCK_NS, line, oe)
    for defect, expected in ((bad_crc, "USB bad CRC16 residue"),
                             (trace(source.replace("SYMDIV 24", "SYMDIV 27")), "USB source bit rate"),
                             (bad_eop, "USB SE0 outside source width")):
        try:
            usb(defect)
        except Rejected as exc:
            assert str(exc) == expected, str(exc)
        else:
            raise AssertionError(f"did not reject {expected}")
    print("Exact-rate DATA0 passed; CRC16, rate and SE0 defects rejected")


if __name__ == "__main__":
    main()

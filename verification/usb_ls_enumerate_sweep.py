"""Replay both enumeration orders over the digital rate and phase partition."""
from argparse import ArgumentParser
from concurrent.futures import ProcessPoolExecutor
from fractions import Fraction

from usb_ls_enumerate_cases import CONFIG, DEVICE, NAK, STALL, second_exchanges, transfer_wire
from usb_ls_enumerate_model import FRAME_CLOCKS, ModelLink
from usb_ls_host import EnumerationHost
from usb_ls_stimulus import BIT, K, data, token
from usb_ls_wire import Rejected, reply

RATES = (Fraction(1), Fraction(399, 400), Fraction(401, 400),
         Fraction(197, 200), Fraction(203, 200))


def exercise(case):
    order, rate, phase = case
    link = ModelLink(rate, phase)
    if order == 1:
        EnumerationHost(link).enumerate(DEVICE, CONFIG)
    else:
        for wire, end, expected in second_exchanges():
            reply(link(wire, end), BIT, wire[-1][0], expected)
    assert link.control.configured and link.control.address == {1: 42, 2: 6}[order]
    return (min(link.turnarounds), max(link.turnarounds), len(link.turnarounds),
            link.max_address_frames, link.max_service_frames, link.waves)


def phase_cases(waves, rate):
    cuts = {Fraction(0)}
    for wire, reset in waves:
        for time, _ in wire[1:]:
            cuts.add((-Fraction(time) / (1 if reset else rate)) % 1)
    cuts = sorted(cuts)
    # ceil(edge + phase) is constant on (left, right] for every edge.
    # At phase zero exercise the tie separately. Phase one is outside
    # the partition, so replay the final open interval at its midpoint.
    return [(Fraction(0), Fraction(0), Fraction(0))] + [
        (right if right < 1 else (left + right) / 2, left, right)
        for left, right in zip(cuts, cuts[1:] + [Fraction(1)])]


def checked_case(case):
    order, rate, phase, left, right = case
    try:
        lower, upper, replies, address_frames, service_frames, _ = exercise((order, rate, phase))
        # The device edges stayed on the same core ticks over this interval.
        # Only the continuous host EOP origin shifts, moving turnaround by
        # the negative phase delta without affecting the decoded packet.
        assert lower + phase - right >= 2 * BIT
        assert upper + phase - left <= Fraction(13, 2) * BIT
    except (Rejected, AssertionError, ValueError) as error:
        raise AssertionError(f"order/rate/phase {case}: {error}") from error
    return (lower, upper, replies, address_frames, service_frames,
            lower + phase - right, upper + phase - left)


def negative_tokens():
    address = 0
    good = token(0x69, address)
    wrong_crc = good[:-1] + bytes([good[-1] ^ 8])
    cases = [token(0x69, 42), token(0x69, address, endpoint=1), wrong_crc]
    link = ModelLink()
    for packet in cases:
        wire = transfer_wire([packet])
        reply(link(wire, wire[-1][0] + 4000), BIT, wire[-1][0], None)
    status = data(0x4b, b"")
    malformed = status[:-1] + bytes([status[-1] ^ 4])
    for packet in (malformed, data(0xc3, b"")):
        wire = transfer_wire([token(0xe1, address), packet])
        reply(link(wire, wire[-1][0] + 4000), BIT, wire[-1][0], None)
    lost_eop = transfer_wire([token(0x2d, address)])
    # Wrong differential state at the end of SE0.
    lost_eop[-1] = (lost_eop[-1][0], K)
    reply(link(lost_eop, lost_eop[-1][0] + 4000), BIT, lost_eop[-1][0], None)
    EnumerationHost(link).reset()
    EnumerationHost(link).setup(bytes.fromhex("80 06 00 01 00 00 08 00"))
    return len(cases) + 3


def second_order_defects():
    exchanges = list(second_exchanges())
    tests = (
        ("first IN after second reset", NAK, "wrong reply packet"),
        ("unsupported request", STALL, "expected one reply"),
    )
    for name, target, rejection in tests:
        link = ModelLink()
        for wire, end, expected in exchanges:
            trace = link(wire, end)
            if expected != target:
                reply(trace, BIT, wire[-1][0], expected)
                if expected and expected[0] == 0x4b:
                    previous_data = trace
                continue
            if target == NAK:
                # Replay the previous descriptor's driven waveform at the
                # new transaction's valid turnaround, simulating stale state.
                start = next(time for time, _, oe in trace if oe)
                old_start = next(time for time, _, oe in previous_data if oe)
                trace = [(0, 2, 0)] + [(time - old_start + start, line, oe)
                                        for time, line, oe in previous_data if time >= old_start]
            else:
                trace = [(0, 2, 0)]
            try:
                reply(trace, BIT, wire[-1][0], expected)
            except Rejected as error:
                assert str(error) == rejection, (name, error)
            else:
                raise AssertionError(f"judge accepted {name} defect")
            break
        else:
            raise AssertionError(f"missing fixture: {name}")
    return len(tests)


def demonstrate_setup_crc_limit():
    link = ModelLink()
    request = bytes.fromhex("80 06 00 01 00 00 08 00")
    packet = data(0xc3, request)
    corrupt = packet[:-1] + bytes([packet[-1] ^ 1])
    wire = transfer_wire([token(0x2d, 0), corrupt])
    reply(link(wire, wire[-1][0] + 4000), BIT, wire[-1][0], b"\xd2")


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--nominal-only", action="store_true")
    args = parser.parse_args()
    cases = []
    rates = RATES[:1] if args.nominal_only else RATES
    for order in (1, 2):
        waves = exercise((order, Fraction(1), Fraction(0)))[-1]
        for rate in rates:
            phases = phase_cases(waves, rate)
            print(f"order {order}, rate {rate}: {len(phases)} phases", flush=True)
            cases.extend((order, rate, *phase) for phase in phases)
    if args.jobs == 1:
        results = list(map(checked_case, cases))
    else:
        with ProcessPoolExecutor(max_workers=args.jobs) as pool:
            results = list(pool.map(checked_case, cases, chunksize=4))
    address_frames = max(result[3] for result in results)
    assert address_frames * FRAME_CLOCKS <= 72_000
    print(f"{len(results)} sessions, {sum(result[2] for result in results)} replies")
    print(f"turnaround {float(min(result[0] for result in results)):.6f} to "
          f"{float(max(result[1] for result in results)):.6f} clocks")
    print(f"turnaround across continuous phase intervals "
          f"{float(min(result[5] for result in results)):.6f} to "
          f"{float(max(result[6] for result in results)):.6f} clocks")
    print(f"address update {address_frames} frames, {address_frames * FRAME_CLOCKS} clocks")
    print(f"largest service interval {max(result[4] for result in results)} frames")
    print(f"{negative_tokens()} malformed or mismatched packet cases rejected")
    print(f"{second_order_defects()} second-order output defects rejected")
    demonstrate_setup_crc_limit()
    print("Known limit reproduced: corrupt SETUP CRC16 was acknowledged")


if __name__ == "__main__":
    main()

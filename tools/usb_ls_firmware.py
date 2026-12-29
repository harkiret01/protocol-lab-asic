"""Build the 36 MHz low-speed USB receiver for the fixed instruction set."""


def rx_program():
    source = ["""
; Pins: D+ = 0, D- = 1. Idle J is externally biased. L1 required.
; WAIT anchors the first K; check all eight SYNC cells.
idle:
    WAIT HIGH, 1, 0x7fffff
    WAIT HIGH, 0, 0x7fffff
    LDI X, 3
    WAIT_AT 9
sync_k:
    JMP PINLOW, 0, reject
    JMP PINHIGH, 1, reject
    WAIT_AT 24
    JMP PINLOW, 1, reject
    JMP PINHIGH, 0, reject
    WAIT_AT 24
    JMP LOOP, sync_k
    JMP PINLOW, 0, reject
    JMP PINHIGH, 1, reject
    WAIT_AT 24
    JMP PINLOW, 0, reject
    JMP PINHIGH, 1, reject
    LDI X, 8
    LDI Y, 5
    LDI ISR, 0
    WAIT_AT 9
    JMP k_poll

reject:
    HALT
"""]
    for state, high, low, opposite in (("j", 1, 0, "k"), ("k", 0, 1, "j")):
        source.append(f"""
; {state.upper()} previous. Each poll slot is one cycle when its branch falls through.
{state}_next:
    WAIT_AT 24
{state}_poll:
""" + f"    JMP PINLOW, {high}, {state}_edge\n" * 10 + f"""    JMP PINHIGH, {low}, reject
    IN LSB, {high}
    JMP YLOOP, {state}_one
    JMP LOOP, {state}_stuff_next
    PUSH
    LDI X, 8
    JMP {state}_stuff_next
{state}_one:
    JMP LOOP, {state}_next
    PUSH
    LDI X, 8
    JMP {state}_next

{state}_edge:
    MARK
    JMP PINLOW, {low}, eop
    IN LSB, {high}
    LDI Y, 6
    JMP LOOP, {opposite}_shifted
    PUSH
    LDI X, 8
{opposite}_shifted:
    WAIT_AT 16
    JMP {opposite}_poll

; Skip the mandatory transition after six ones. X and ISR are untouched.
{state}_stuff_next:
    WAIT_AT 24
""" + f"    JMP PINLOW, {high}, {state}_stuff_edge\n" * 10 + f"""    JMP reject
{state}_stuff_edge:
    MARK
    JMP PINLOW, {low}, reject
    LDI Y, 6
    JMP {opposite}_shifted
""")

    source.append("""
; Observe SE0 in its second cell and J in its third, then verify alignment.
eop:
    WAIT_AT 31
    JMP PINHIGH, 0, reject
    JMP PINHIGH, 1, reject
    WAIT_AT 24
    JMP PINHIGH, 0, reject
    JMP PINLOW, 1, reject
""")
    for count in range(1, 8):
        source.append(f"""    JMP LOOP, eop_{count}
    JMP reject
eop_{count}:
""")
    source.append("    JMP idle\n")
    return "".join(source)


def wire_levels(octets, previous, *, ones=0):
    """Generate constant vectors for the firmware's comparisons and replies."""
    for octet in octets:
        for bit in range(8):
            if octet & (1 << bit):
                ones += 1
            else:
                previous ^= 3
                ones = 0
            yield previous
            if ones == 6:
                previous ^= 3
                yield previous
                ones = 0


def token_suffix(address):
    check = 31
    for bit in range(11):  # Endpoint zero.
        feedback = (check ^ (address >> bit)) & 1
        check = (check >> 1) ^ (0x14 if feedback else 0)
    return bytes([address, (check ^ 31) << 3])


def sync_and_pid(prefix, recovery):
    source = f"""
    LDI ISR, 0
    WAIT HIGH, 0, 0x7fffff
    LDI X, 3
    WAIT_AT 6
{prefix}_sync:
    JMP PINLOW, 0, {recovery}
    JMP PINHIGH, 1, {recovery}
    WAIT_AT 24
    JMP PINLOW, 1, {recovery}
    JMP PINHIGH, 0, {recovery}
    WAIT_AT 24
    JMP LOOP, {prefix}_sync
    JMP PINLOW, 0, {recovery}
    JMP PINHIGH, 1, {recovery}
    WAIT_AT 24
    JMP PINLOW, 0, {recovery}
    JMP PINHIGH, 1, {recovery}
    LDI X, 8
{prefix}_pid:
    WAIT_AT 24
    JMP PINLOW, 0, {prefix}_pid_j
    JMP PINHIGH, 1, {recovery}
    JMP {prefix}_pid_sample
{prefix}_pid_j:
    JMP PINLOW, 1, {recovery}
{prefix}_pid_sample:
    IN LSB, 0
    JMP LOOP, {prefix}_pid
"""
    return source


def select_pid(prefix, choices, join, recovery):
    source = []
    previous = 0
    for index, (pid, selection) in enumerate(choices):
        levels = list(wire_levels(bytes([pid]), 1, ones=1))
        assert len(levels) == 8 and levels[-1] == 1
        expected = sum((line & 1) << bit for bit, line in enumerate(levels))
        source.extend((f"    XOR ISR, {previous ^ expected}", f"    JMP ZERO, {prefix}_{index}"))
        previous = expected
    source.append(f"    JMP {recovery}")
    for index, (_, selection) in enumerate(choices):
        source.extend((f"{prefix}_{index}:", f"    LDI Y, {selection}", f"    JMP {join}"))
    return "\n".join(source) + "\n"


def responder_program():
    """Recognise address 42 EP0 tokens and serve a restricted NAK endpoint."""
    source = """
; Pin 0 D+, pin 1 D-. L1 and Shifter together.
    SYMCFG 0, 3, 2, 3
    SYMCFG 1, 3, 1, 3
    SYMCFG 2, 3, 0, 3
    SYMCFG 3, 3, 0, 0
    SYMDIV 24
listen:
    WAIT HIGH, 1, 0x7fffff
"""
    source += sync_and_pid("token", "discard")
    source += select_pid("token", ((0x69, 1), (0xe1, 2), (0x2d, 3)), "address", "discard")
    # Budget the shared dispatch within the first address bit. Its known K→J
    # transition establishes a new edge reference after the PID's drift.
    source += "address:\n"
    source += "    JMP PINLOW, 0, address_edge\n" * 20
    source += "    JMP discard\naddress_edge:\n    MARK\n    JMP PINLOW, 1, discard\n"
    expected = list(wire_levels(token_suffix(42), 1))
    assert expected[0] == 2
    source += "    WAIT_AT 5\n"
    for index, line in enumerate(expected):
        if index:
            source += "    WAIT_AT 24\n"
        high, low = (1, 0) if line == 2 else (0, 1)
        source += f"    JMP PINLOW, {high}, discard\n    JMP PINHIGH, {low}, discard\n"
    source += """
    WAIT_AT 24
    JMP PINHIGH, 0, discard
    JMP PINHIGH, 1, discard
    WAIT_AT 24
    JMP PINHIGH, 0, discard
    JMP PINHIGH, 1, discard
    WAIT HIGH, 1, 48
    JMP PINHIGH, 0, discard
    JMP YLOOP, host_to_device
    JMP nak

host_to_device:
    JMP YLOOP, setup_seen
"""
    source += sync_and_pid("zlp", "discard")
    source += select_pid("zlp", ((0xc3, 1), (0x4b, 1)), "fcs", "discard")
    # A ZLP has exactly sixteen zero FCS bits, i.e. eight J/K pairs.
    # Correct drift at the first FCS transition, as for the token address.
    source += "fcs:\n"
    source += "    JMP PINLOW, 0, fcs_edge\n" * 20
    source += """
    JMP discard
fcs_edge:
    MARK
    LDI X, 8
    WAIT_AT 5
fcs_pair:
    JMP PINLOW, 1, discard
    JMP PINHIGH, 0, discard
    WAIT_AT 24
    JMP PINLOW, 0, discard
    JMP PINHIGH, 1, discard
    JMP LOOP, more_fcs
    JMP zlp_eop
more_fcs:
    WAIT_AT 24
    JMP fcs_pair
zlp_eop:
    WAIT_AT 24
    JMP PINHIGH, 0, discard
    JMP PINHIGH, 1, discard
    WAIT_AT 24
    JMP PINHIGH, 0, discard
    JMP PINHIGH, 1, discard
    WAIT HIGH, 1, 48
    JMP PINHIGH, 0, discard
nak:
    WAIT_AT 59
"""
    reply = list(wire_levels(b"\x80\x5a", 2)) + [0, 0, 2, 3]
    cfg_index = {2: 0, 1: 1, 0: 2, 3: 3}
    source += f"    SYMOUT {len(reply)}\n"
    for start in range(0, len(reply), 16):
        word = sum(cfg_index[line] << (2 * bit) for bit, line in enumerate(reply[start:start + 16]))
        source += f"    .word 0x{word:08x}\n"
    source += """
    JMP listen
setup_seen:
    LDI ISR, 0x2d
    PUSH
    JMP listen

; Ignore the remainder of an unrecognised packet until a low interval.
discard:
    JMP PINHIGH, 0, discard
    JMP PINHIGH, 1, discard
    DELAY 25
    JMP PINHIGH, 0, discard
    JMP PINHIGH, 1, discard
    WAIT HIGH, 1, 0x7fffff
    JMP PINHIGH, 0, discard
    JMP listen
"""
    return source

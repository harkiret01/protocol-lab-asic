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

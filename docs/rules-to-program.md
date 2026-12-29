# Rules to proved senders

`plsynth.py` searches for assembly whose sampled pin waveform satisfies a JSON
description. A proof covers every bit assignment to the stated, preloaded
FIFO bytes, one START, and normal HALT in the digital ISA model.

## Worked example

```sh
python3 tools/plsynth.py rules/uart_tx.json --output uart.plasm
python3 tools/plrules_judge.py rules/uart_tx.json uart.plasm
```

The rules put pin 0 at idle high, then send constant 0, one LSB-first byte,
and constant 1. A 0 holds low for 347 clocks and a 1 holds high for 347
clocks. The 17-word result schedules its boundaries with `WAIT_AT` and shifts
the byte directly onto pin 0. The rules proof covers all 256 bytes. The
existing UART contract adds a separate empty-FIFO timeout case.

A file declares `clock_hz` of 40,000,000, `units` of `clocks`, binary `idle`,
an inclusive `launch` window for the first visible edge, and a minimum
`quiet` after the frame. Each `cells` entry (0 and 1) contains ordered
`segments` with `level` and inclusive `clocks` ranges. An optional `total`
constrains their sum. Optional `leader` and `trailer` are literal segments.
The ordered `frame` mixes `bits` strings and byte groups with `bytes` and
`order` (`lsb` or `msb`). A group may append per-byte `parity` (`even` or
`odd`) and an 8-bit `complement`, in that order.

The search builds one section per frame component. It tries direct OUT where
applicable, readback and branch, and staged pin updates with `COMMIT_AT`.
Candidates use midpoint, lower or upper segment widths adjusted to cell
totals, three points in the launch window, and setup leads from 2 to 32
clocks. It replays failing concrete inputs before spending another symbolic
proof. The judge sees the pin observations and stimulus independently.
`PROVED` includes assembly, input domain, and proof counts. `NONE FOUND`
means that finite search grid was exhausted. `UNKNOWN` records exhausted
candidate, proof, clock, state or segmentation budgets.

## Results on files it had not seen

Two seeded sets of 100 random files were each run once. The first gave 40
proved programs. After two limits of the search were fixed, the second, with
a seed taken from the fixed commit, gave 71. Eighteen of the other 29 were a
control that asks for a pin change on every clock. Every proved program
decoded correctly in the ordinary model, and all 71 from the second set ran
correctly on the engine RTL with four inputs each.

## Reproduce

```sh
python3 -m unittest discover -s verification -p test_rules_to_program.py
python3 verification/rules_compatibility.py
python3 verification/rules_examples.py uart_tx uart-result.json
```

Use the last command with `manchester_tx`, `ws2812b_tx`, and `nec_tx` as
well. It generates assembly, checks the existing contract, and decodes 16
ordinary model traces. The NEC example uses a separately configured carrier
pin that the existing contract verifies. Its rules judge checks the envelope.

The development seed is 2201. The experiment samples level cells (12–64
clocks), two-phase cells (15–47 clocks per phase), and pulses (15–22-clock
short mark, long mark 10–22 clocks longer, 1–3 clocks tolerance).
The skewed-pulse family draws low phases independently in 14–61 clocks.
Stress cases use one-clock phases or eight bytes with four phases per bit,
parity and complement. Other files preload one to three bytes.

## Limits

- One push-pull protocol pin with external idle bias and visible launch.
  Branching can consume a readback pin and parity can use a second helper.
- A byte loop is used only when the straight program would not fit.
- 256 instruction words, eight preloaded bytes, finite frame, 40 MHz and
  legacy cadence. L1 (early fetch) and Shifter (USB and Ethernet send) are
  outside the synthesis search.
- The search samples durations and emits a limited set of code structures.
  The separate concrete decoder covers the tested exact-grid and alternating
  run families. General rules may require more waveform segmentation states.
- A receiver needs timed stimuli, input and timeout rules, and a result
  contract. Multi-pin transmission needs per-pin ownership, simultaneous
  update semantics and setup/hold rules. Bidirectional buses also need
  release, contention, turnaround and reactive peer models.

[Recorded results, failure causes, and RTL replay commands](../evidence/rules-to-program/README.md)

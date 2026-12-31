# Receiver design and verification notes

Receiver uses the existing synchronous instruction store for packed captures.
The engine is the only writer during capture, and the store's validity register
uses the same write pulse for host and Receiver writes. The wide resume sum
must fit before arming. The write enable independently checks the live PC and
resume address on each beat. This preserves the instruction fetch and write
ordering under STOP and reset. The previous Shifter (USB and Ethernet send)
port reuse and L1 (early fetch) response tag were the local design references.
The phase loop starts from the coordinator's two-sample integer loop and adds
a registered cell observation and a programmable correction shift.

- **IEEE 802.3.** Clauses 3 and 14 define the wire bit order, minimum MAC frame,
  FCS and Manchester mapping used in the fixtures. The input model starts at
  logic-level Manchester after an analog receiver. The bench checks both a
  minimum frame and a 98-byte IPv4 ICMP echo request, including the IPv4
  and ICMP checksums for the latter. Its FCS judge uses an
  independent serial normal-order remainder while the stimulus uses
  `binascii.crc32`. An FCS bit flip, a cut and reversed polarity falsify
  acceptance. Link pulses, TP_IDL waveform shaping, magnetics and link
  negotiation are outside the digital fixtures.
  [IEEE 802.3-2022](https://standards.ieee.org/ieee/802.3/10422/) · [RFC 791](https://www.rfc-editor.org/rfc/rfc791) · [RFC 792](https://www.rfc-editor.org/rfc/rfc792)
- **USB 2.0.** Chapters 7 and 8 supply the low-speed J/K mapping, NRZI
  transition convention, six-ones insertion rule, PID complement and CRC5/
  CRC16. The independent judge checks the two-cell SE0 and return to J.
  Receiver hardware uses one recovered SE0 observation for framing, and
  firmware selects the expected PID as part of sync. Tests corrupt the CRC,
  truncate the body, continue transitions without SE0, suppress inserted
  stuff bits, expand the payload past the low-speed limit and swap the pair.
  [USB 2.0 specification](https://www.usb.org/document-library/usb-20-specification)
- **CAN 2.0.** The generic equal-bit mode can de-stuff a known region and
  include its CRC field in a residue check. Full frame receive needs a
  data-dependent end of the stuffed region from frame type and DLC, then
  separate delimiter, ACK and EOF rules. The static Receiver configuration
  cannot make that transition mid-frame, so this branch does not offer
  `can_frame_rx`. The equal-bit model test exercises a correct and an
  incorrect inserted bit. [Bosch CAN 2.0 Part A](https://www.bosch-semiconductors.com/media/ip_modules/pdf_2/canliteratur/can2spec.pdf)
- **Invented format.** A 12-bit sync `0xd2b` is followed by nine
  three-bit data symbols mapped to four wire bits each and a one-bit marker
  of 1. Symbols 0–7 map to nibbles 9, 6, A, 5, C, 3, B and 4, in that order.
  Seven CRC bits follow the coded body. The wire is negative-logic NRZ at
  8 Mbit/s with idle high, no stuffing and MSB-first packing. CRC-7 uses
  `x^7 + x^5 + x^3 + x + 1`, initial state `0x52` and expected zero residue.
  The judge divides the full bit polynomial and rejects a CRC bit flip, a
  cut and reversed polarity. The final partial byte exercises length and
  packing independently of the CRC flag.
- **CDC and timing.** The falling capture flop feeds a rising synchronizer
  through a half-cycle path. At 40 MHz and 60% high duty, that path gets 10 ns
  before setup, clock skew and uncertainty. The longest anticipated
  rising-domain path applies two dependent phase corrections and phase-center
  tests before the observation register. Clock recovery leaves CRC and
  packing on the other side of that register. Physical verification needs
  corresponding STA path reports and confirmation that both synchronizer
  stages survive mapping. The ideal pin samples in Python do not give an
  MTBF or pad-slew estimate. [Synchronizer references](BIBLIOGRAPHY.md#14-fourteen-ways-to-fool-your-synchronizer)

## Reproduction and coverage

Run `python3 verification/receiver_checks.py` for the packet, defect,
reservation, cancellation and compatibility scenarios. The disabled-model
check compares 256 generated cases, 128 clocks each, with the base interpreter
from `3c1e9a1`. The geometry check exercises all 65,536 eight-bit PC/window
pairs at RXIN. The geometry result covers acceptance and computed endpoints
in the Python model.

For the finite timing sweep, run
`python3 verification/receiver_checks.py --sweep eth --duty 0.5 --seed-base 230000`
and repeat with `usb` and `nrz`, duty values 0.4, 0.5 and 0.6, and the second
seed base 470000. Each run prints source, program and constraint hashes,
Python version, exact error counts per point and a first failing input.
Each group tests 16 equally spaced phases across one 25 ns core clock
(one-eighth of a nominal half-clock sample). The transmitter moves each
data edge independently within the stated jitter interval. The Ethernet
idle return and USB SE0 are deterministic fixture end markers.

| Digital protocol | Clock errors tested | Clean across all phases, duties and seeds | First failing jitter tested |
|---|---:|---:|---:|
| 10BASE-T, 64- and 98-byte frames | −200, 0, +200 ppm | ±12 ns | ±14 ns, 196 / 576 failed |
| USB low-speed OUT, DATA0, ACK | −15,000, 0, +15,000 ppm | ±125 ns | ±150 ns, 9 / 864 failed |
| Invented NRZ, 44 accepted bits | −20,000, 0, +20,000 ppm | ±20 ns | ±30 ns, 10 / 288 failed |

The table is a finite model result at 40 MHz with Python 3.9.6. Closely spaced
jitter magnitudes may have different results. The model also accepted
configurably reversed Manchester polarity and a configurably swapped USB
pair. No clock-recovery gain improvement is claimed against the coordinator's
different test population.

The CI stage runs the whole chip beside the Python model through the public
pins, once with the portable store and once with the IHP functional SRAM
model. Program counter, fault, ISR, X, Y, pins, output enables, active state
and every stored word are compared on every clock. Five tests cover:

- the shipped programs on good packets and one bad CRC;
- 88 captures of jittered, cut, overlong, reversed, short-sync, stuffing-error,
  random-noise and silent inputs, reusing the words the last capture left;
- 150 captures with random legal Receiver settings and random signals;
- host access refusal and STOP during a capture;
- reset with a stored word still queued.

All five pass on both memories (Icarus Verilog 13.0, cocotb 2.1.0, Python
3.13, macOS, 2026-12-30). Twenty single defects planted in the Receiver RTL
were run against the tests: 18 are caught. The other two do not change what
the chip does: one moves the correction target and the sampling point by the
same amount, and one removes a write limit that the engine's address check
enforces again. The 17 original whole-chip tests pass with the Receiver
present but off. So does the 777-case held-out program with every option off,
with pin traces identical to `rtl-freeze-1`, and with the Shifter on.
With L1 on it misses its window by one clock, as it did before the Receiver.
These are simulations, not measurements of a manufactured chip.

`verification/formal_receiver.py` proves two properties for any number of
clocks by one-step induction, with the Receiver leaf replaced by arbitrary
outputs. With Receiver disabled, the engine's registers and outputs equal
those of the `3c1e9a1` engine. With it enabled, a capture never writes outside
its reserved window. Both start from one sampled reset edge. A reachable write
and four seeded-defect searches guard against empty proofs. The properties say
nothing about whether packets are recovered correctly; the tests above do.

The source count is 940 added register bits for the default two-engine
build. Existing rising synchronizers are reused and there is no new memory
macro. Mapped with one generic Yosys gate set, the chip grows from about
150,000 to 204,000 transistors excluding the memory macros. The same flow
gives 123,000, 126,000 and 150,000 for the three hardware versions already
routed at 373,968, 384,745 and 468,259 µm² (3.0–3.1 µm² per transistor, or
3.4 for the Shifter's increment). On that basis the Receiver should add about
165,000–185,000 µm². The routed increase was 197,555 µm² (below).

The longest generic logic path, with the memory macro removed, grows from 37
to 44 gates, in the Receiver's clock tracking. In the routed chip it is not
the limit: the slowest paths still run from the instruction memory into the
engine.

## Full chip build

Tiny Tapeout flow, commit `2b14267`, run 52867646089, compared with the
Shifter build (`c106649`, run 52413754861). Both at 40 MHz.

| | Shifter | With Receiver |
|---|---:|---:|
| Setup slack, worst corner | +6.562 ns | +4.273 ns |
| Hold slack, worst corner | +0.094 ns | +0.111 ns |
| Setup, hold, slew, capacitance violations | 0 | 0 |
| Routing DRC, antenna, LVS errors | 0 | 0 |
| Precheck | 10/10 | 10/10 |
| Standard cells | 468,259 µm² | 665,814 µm² |
| Core area used, with memories | 46.9% | 63.3% |
| Flip-flops and other sequential cells | 2,989 | 3,919 |
| Estimated power (tool default activity) | 10.6 mW | 14.0 mW |

The separate power-connectivity check passes (run 52894048780): no
disconnected shapes, and only the 34 known false shorts inside the memory
macros.

That build's gate-level run passed 17 of 17 tests, but none of them turned the
Receiver on. `test/test_receiver_pins.py` adds three that do, using only the
chip's pins: Ethernet, USB (with the sender 1.2% fast and slow) and the
invented protocol, on both engines, with a bad-CRC packet for Ethernet and
USB. Expected data comes from the independent judges. All three pass on the
RTL, and each of eight defects planted in the Receiver fails at least one.
All three also pass on
the finished layout of that build (run 52894674380, `gate-level-replay`). Gate-level simulation has no wire
delays; timing is covered by the slack figures above.

Two build settings changed. The placement density target went from 45% to 55%,
because the Receiver design would not fit under the old one. The first build
(run 52864212540) stopped at placement because synthesis had mapped three
internal nets to `sg13cmos5l_IOPadOut16mA`, a chip pad cell that cannot be
placed in a tile. `EXTRA_EXCLUDED_CELLS` now rules the pad cells out.
[Mapped-area basis](../../evidence/ppa/two256_sram_mapped/statistics.json)

# Firmware-only protocol extensions

The branch starts at `4336fe95c977cd80b0e7e4a62cd93d1c54b3b489`.
The engine runs at 40 MHz, so one clock is 25 ns and an ordinary FETCH/EXEC
instruction is 50 ns. DELAY completes its requested clocks after EXEC and the
next instruction executes two clocks later. WAIT_AT uses an absolute deadline
relative to the current anchor. Each program fits the 256-word store. All four
use the driven pin 1 as shift-register readback through the pad input path.
The same input path synchronizes external DQ. The tests use the resolved digital
bus plus a two-flop input synchronizer as in the top level. The branch programs,
bench and interpreter are identified by the checkout and by hashes in the
replay reports. [ISA v0 and clock-edge contract](../architecture.md)

## Sources and timing

- **1-Wire.** The DS18B20 Rev. 6 AC table and figures 15–17 give a reset low
  and reset recovery of at least 480 µs, a 15–60 µs presence wait and 60–240 µs
  presence low, 60–120 µs slots with at least 1 µs recovery, and 1–15 µs and
  60–120 µs write-one and write-zero low times. The read sample must fall
  within 15 µs of slot initiation. A reset delay of 19,996 clocks plus two
  instruction intervals gives 20,000 clocks low. The presence sample executes
  2,800 clocks after release, inside the common 60–75 µs presence window even
  after the two-flop synchronizer latency. The first slot starts 20,008 clocks
  after reset release. The slot loop takes 2,800 clocks. One and zero use
  200 and 2,560 clocks low, respectively. A read releases at 200 clocks and
  samples at 480 clocks. The reactive slave drives a read zero from 7 µs
  through the 15 µs validity boundary to expose delayed read samples. It
  accepts the Read ROM command
  (0x33), and the demo takes its first byte. This leaves the remaining seven
  bytes and CRC outside the demo. [Analog Devices DS18B20 Rev. 6, pp. 3 and 11–16](https://www.analog.com/media/en/technical-documentation/data-sheets/ds18b20.pdf)
- **WS2812B.** The original Worldsemi pulse table specifies 400/800 ns high
  and 850/450 ns low with ±150 ns per pulse, GRB byte order with MSB first,
  and latch low greater than 50 µs. The handoff requires 1.25 µs ±150 ns
  total, tighter than the period printed in the original table. The
  monitor enforces all five bounds. MARK places the rising edge at anchor
  +2. The zero and one paths clear at +18 and +34, giving 16/32 clocks
  high (400/800 ns). The low paths share a target at +44. Even on a
  one-to-next-byte path, the nonstalling FIFO pull and LDI leave WAIT_AT
  executing exactly at +44. The next rising edge is at +52, giving a
  50-clock period and 34/18 low clocks regardless of bit value or byte
  boundary. The final low extends directly into the latch interval. Another
  published WS2812B sheet lists different high and low nominals, so the
  example explicitly targets the original table and uses the project
  period tolerance. [Worldsemi original WS2812B sheet, pp. 3–4](https://cdn.sparkfun.com/datasheets/BreakoutBoards/WS2812B.pdf), [alternate Worldsemi sheet, p. 4](https://www.pololu.com/file/download/WS2812B_datasheet.pdf?file_id=0J705)
- **NEC.** Use the standard initial frame described by Renesas and Infineon.
  The leader is 360,000 clocks high plus 180,000 low. All 33 following marks
  last 22,500 clocks and gaps are nominally 22,500 or 67,500 clocks depending
  on the bit. The two bit paths reconverge on a YLOOP at the same offset
  relative to those nominals. Byte changes add 4 or 6 clocks for byte
  preparation and the transition to the final mark omits OUT (2 clocks).
  The full range is therefore −50 to +150 ns around each nominal. The
  carrier loop runs for 351 clocks high and 702 low, giving a 26.325 µs
  period, approximately 37.987 kHz and 1/3 duty. Two periods per leader
  iteration let X count 170 iterations, followed by two final pulses.
  The final low before the leader envelope drops is shortened to 576
  clocks. Data bursts fit 21 full periods and another pulse with a
  shortened low tail (351 high + 36 low). The cited tables provide
  nominal timings. The monitor applies a ±5% lab window to the envelope
  and carrier widths and checks the carrier covers each mark. It also
  validates all 32 LSB-first bits and both inverse bytes. [Renesas AN-CM-418, section 3](https://www.renesas.com/en/document/apn/cm-418-nec-protocol-implementation-using-slg47011), [Infineon AN2023-03, section 1.3.1](https://www.infineon.com/assets/row/public/documents/60/42/infineon-an2023-03-infrared-remote-control-and-saving-last-speed-setting-applicationnotes-en.pdf)
- **Manchester.** AN2371 section 2.2 specifies a rising transition for a
  one and falling for a zero, and equal-length halves. The demo uses
  40 clocks per bit with 20 clocks per half. MARK, a pin branch, and a
  scheduled midpoint align the two data-dependent paths. The fixture
  uses a zero start cell and checks both halves, every midpoint and the
  grid of all pin edges before idle. [Microchip AN2371 Rev. B, section 2.2](https://www.microchip.com/content/dam/mchp/documents/OTH/ApplicationNotes/ApplicationNotes/00002371B.pdf)

All four requested candidates fit. A dynamically encoded 10 Mbit/s
Manchester stream would have a 2-clock half-cell, leaving one ordinary
instruction slot per output symbol. This readback method needs four clocks
from OUT to branch alone. Even a pre-expanded pair-per-bit stream shifted by a
single OUT per symbol would use all eight instruction slots per eight symbols,
with at least one additional PULL before shifting the ninth. This demo uses
1 Mbit/s and the polarity convention. Servo PWM and quadrature were optional
and were not pursued.

## Replay and falsification

```sh
python tools/build_programs.py
python -m unittest discover -s tools -p test_toolchain.py
python verification/firmware_protocols.py
python verification/run.py --suite firmware
```

The first three commands use only Python. The fourth compiles
`tb_firmware_protocols.sv` with Icarus Verilog. It decodes the resolved pins and
compares the reference model and RTL on every clock using the observation
comparison from `tools/differential.py`. Every clock is sampled. Identical
consecutive observations are stored as one row with the cycle of their first
occurrence, preserving the exact cycle of each transition. Observables
include the resolved pins, pad drivers/enables, synchronized input,
FIFO handshakes/data and run/stop/fault status through HALT.
The test workflow runs the suite as part of `--suite all` and retains
the report and pin traces with the simulator version in `report-all.json`.
The assurance workflow also runs the existing ISA differential and proof
and mutation suites.

The following controls were rejected by the model-driven pin monitors on
Python 3.14.7. Test CI runs the same controls on RTL. Temporary mutated
programs are assembled in the build directory.

| Program | Control | Observed rejection |
|---|---|---|
| `onewire_read_byte` | Suppress slave presence | Presence missing. The firmware returned RX `[1]`. |
| `onewire_read_byte` | Move the read sample from 12 to 16 µs | RX FIFO disagreed with the byte decoded from DQ inside the 15 µs window. |
| `ws2812b_tx` | Increase zero-path DELAY from 10 to 18 ticks | 600 ns high pulse outside both valid high windows. |
| `nec_tx` | Reduce leader space delay by 20,000 ticks | 4.000 ms leader space, below the bench's 4.275 ms floor. |
| `manchester_tx` | Add four clocks to the zero-path midpoint deadline | Edge at 2,600 ns after frame start, off the 500 ns grid. |

These checks cover 40 MHz digital behavior at the engine I/O boundary.
The fixture abstracts the host/SRAM loader and physical pads. Board bias,
signal integrity, real peripherals, optical carrier reception and
fabricated silicon require separate measurements.

# Protocol Lab

_Owner review draft_

Protocol Lab is a reprogrammable digital protocol emulator for Tiny Tapeout’s IHP SG13CMOS5L shuttle. Two engines run independently from programs loaded over SPI. A program decides when to drive or sample a pin, how to recognize a request, and when to send a reply. UART, all four SPI modes, and I2C use the same instruction set. To test whether that instruction set could handle an unfamiliar request, a reviewer withheld a pulse-width protocol from the implementers until the RTL was frozen. A 20-word program decoded that request and sent a transformed UART reply on the earlier `rtl-freeze-1` design in whole-chip RTL simulation.

A new protocol is a new program, and a program can be checked before it is loaded. `tools/plprove.py` takes the program and a contract that states the input set and the required waveform. It either proves that every input in the set produces the right bits at the right clock, or returns an input that does not. Twelve of the checked-in programs are proved this way.
<!-- src: README.md, .github/workflows/gds.yaml, docs/review/HELDOUT_CONTRACT.md, docs/review/FUNCTIONAL_ACCEPTANCE.md -->

## Architecture

Each engine fetches from its own synchronous 256 × 32-bit SRAM. A validity bit tracks each loaded word. The host writes and reads back programs while an engine is stopped, and an invalid fetch faults before the instruction can run. Reset clears validity, so the host reloads the program after reset. Separate receive and transmit shift registers let a program send and receive in the same SPI byte transfer. Two loop counters let a bit loop sit inside a byte loop.
<!-- src: docs/architecture.md, docs/host.md, programs/spi_mode0.plasm, programs/i2c_write_100k.plasm, src/pl_ihp_sram.v -->

The engines share a 24-bit counter that advances every core clock. A program can mark the current count or use the count at which it observes an input edge as its timing reference. It can then stage a pin update and commit it on a specific counter tick. A missed commit deadline raises a fault and releases the pins. Because each engine has its own instruction datapath, it can wait or run on its own schedule while the other runs a separate program.
<!-- src: docs/architecture.md, src/pl_engine.v, src/project.v, verification/tb_top.sv -->

```mermaid
flowchart LR
    H["SPI management host"] --> M0["256 × 32 SRAM and validity"]
    H --> M1["256 × 32 SRAM and validity"]
    M0 --> E0["Engine 0"]
    M1 --> E1["Engine 1"]
    T["Shared 24-bit timebase"] --> E0
    T --> E1
    I["Synchronized pin inputs"] --> E0
    I --> E1
    E0 --> O["Output ownership and open-drain control"]
    E1 --> O
    O --> P["8 bidirectional protocol pins"]
    P --> I
    E0 <--> Q0["Engine 0 TX, RX and trace queues"]
    E1 <--> Q1["Engine 1 TX, RX and trace queues"]
    H <--> Q0
    H <--> Q1
```
<!-- src: README.md (diagram adapted), src/project.v, docs/host.md -->

Both engines can observe the eight shared protocol pins. Each driven pin has one configured owner, and the host rejects overlapping ownership masks. One engine can therefore handle a serial stream while the other runs a separately timed transaction on other pins. On a pin configured as open drain, a request for high releases the pin so an external pull-up can supply the high level. HALT, STOP and faults release an engine’s outputs.
<!-- src: docs/architecture.md, docs/OPERATING_ENVELOPE.md, src/project.v, verification/tb_top.sv -->

The management port is a separate SPI mode 0 interface with dedicated CS, SCLK, MOSI and MISO pins. Each chip-select interval carries exactly 64 bits and shifts out the preceding command’s reply. The host uses this interface to load and verify code, configure pins, start and stop execution, and move data. Each engine has an eight-byte TX queue, an eight-byte timestamped RX queue and a four-record event queue. A full event queue drops new records and sets a loss flag so collecting traces cannot stall a transaction.
<!-- src: docs/host.md, info.yaml, src/pl_host.v, src/project.v -->

L1 (early fetch) overlaps the next sequential SRAM read with execution. Eligible instructions can retire one per clock. Taken branches and blocking instructions still refetch. An external-pin RTL benchmark ran in 35 clocks with L1 (early fetch) and 67 clocks with both options off. The host enables each option per stopped engine. Timing-sensitive existing programs need the [compatibility checks](../examples.md#compatibility-with-l1-early-fetch). [Benchmark and evidence](../proposals/HW_UPGRADE_PROPOSAL.md#l1-speculative-sequential-fetch)

The Shifter (USB and Ethernet send) reads packed symbols from the engine's SRAM and applies pin values and drive enables at a fixed divider. Firmware supplies the symbol stream, including packet framing and checksums. Both examples support sending only.
<!-- src: docs/architecture.md, docs/host.md, programs/usb_ls_data0_tx.plasm, programs/eth10_tx_frame.plasm -->

## The instruction set in one program

Each instruction is one 32-bit word. `PINS` updates pin values and enables under a mask, while `IN` and `OUT` shift one bit and `SAMPLE` reads all eight synchronized inputs. `LDI`, `JMP`, `MOV` and `XOR` provide loops, conditional branches and simple byte transformations. `PULL` and `PUSH` move bytes between the shifters and the TX and RX queues. `DELAY` waits a relative interval, `WAIT` waits for a level or edge with a timeout, and `MARK`, `WAIT_AT`, `STAGE` and `COMMIT_AT` let firmware schedule against the counter.
<!-- src: docs/architecture.md -->

With both options off, the UART transmitter drives one 8N1 frame on protocol pin 0 using one TX queue byte. Give the engine ownership of that pin and preload the byte before starting. The 12 instruction words use 347 clocks per bit, about 115.27 kbaud at the configured 40 MHz core clock.
<!-- src: programs/uart_tx.plasm, programs/uart_tx.json, docs/examples.md -->

```text
; One 8N1 byte from TX FIFO. TX pin0 needs external idle pull-up after HALT.
.equ BIT 347
PULL 400000
LDI X, 8
PINS 1, 1, 1
MARK
PINS 1, 0, 1
bits:
WAIT_AT BIT
OUT LSB, 0
JMP LOOP, bits
WAIT_AT BIT
PINS 1, 1, 1
WAIT_AT BIT
HALT
```
<!-- src: programs/uart_tx.plasm -->

| Source line | Effect |
| --- | --- |
| 1 · comment | An external pull-up holds TX high after the engine releases it. |
| 2 · `.equ BIT 347` | Name the bit interval. The directive emits no instruction. |
| 3 · `PULL 400000` | Load the TX byte into the output shifter. Fault if it fails to arrive within the wait limit. |
| 4 · `LDI X, 8` | Set the loop count to eight data bits. |
| 5 · `PINS 1, 1, 1` | Drive only pin 0 high to establish idle. |
| 6 · `MARK` | Save the current counter tick. |
| 7 · `PINS 1, 0, 1` | Drive the start bit low two clocks after the mark. |
| 8 · `bits:` | Name the loop entry for the assembler. The label emits no instruction. |
| 9 · `WAIT_AT BIT` | Wait one bit interval from the current anchor and advance the anchor to that deadline. |
| 10 · `OUT LSB, 0` | Drive the low bit of the output shifter on pin 0 and shift it out. |
| 11 · `JMP LOOP, bits` | Branch back while more data bits remain. After the eighth iteration, fall through. |
| 12 · `WAIT_AT BIT` | Advance to the deadline preceding the stop bit. |
| 13 · `PINS 1, 1, 1` | Drive the stop bit high. |
| 14 · `WAIT_AT BIT` | Advance the anchor through the stop cell. |
| 15 · `HALT` | Release pin 0 at the end of the stop bit. |
<!-- src: programs/uart_tx.plasm (lines 1–15), programs/uart_tx.json (assembly listing), docs/architecture.md (execution and branch semantics) -->

The start bit, each data bit, the stop bit and the release all occur two core clocks after their respective reference ticks. The branch executes between ticks, so its instruction cost does not accumulate in the UART bit period.
<!-- src: programs/uart_tx.plasm, docs/architecture.md (clock-edge semantics), verification/tb_protocols.sv -->

## Checking a program before loading it

A timing check alone can accept a program that sends the wrong data. Change `OUT LSB, 0` to `OUT MSB, 0` in the UART transmitter above and every edge stays on its 347-clock grid. The checker rejects it: with input `0x80`, the first data cell should be low, and at clock 357 the pin is high.
<!-- src: docs/firmware-proof.md, verification/firmware_proof_cases.py -->

The checker runs the assembled words through the project's cycle model with a Boolean variable for each input bit, so one run covers all values. It checks pins, output enables, received bytes and faults against the contract, and confirms at the end that the completed paths cover the whole input set.
<!-- src: docs/firmware-proof.md, tools/plprove.py -->

| Proved programs | Input set |
| --- | --- |
| UART transmit | All 256 bytes, and the empty-queue timeout |
| SPI controller, modes 0–3 | All 65,536 byte pairs in each mode, with target reply delays of 0–4 clocks on each bit |
| WS2812B | All 48 bits of two pixels |
| Manchester, NEC | All data bytes |
| I2C write and read, 400 kHz | Every permitted byte, each first-NACK position, target data delays, and one clock-stretch setting per transaction |
| UART receive | Bit lengths of 340–354 clocks at any phase in the stated launch range |
| Held-out pulse program | Its pulse train and three timeouts at the stated launch clocks |
<!-- src: docs/firmware-proof.md, evidence/firmware-proof/proofs.json, contracts/ -->

Twenty-seven deliberate program defects are all rejected. The proofs cover the cycle model with both options off and the digital inputs each contract states. They do not cover pads, analog timing or silicon. Simulation, not proof, links the model to the engine RTL: 200 test cases agree over 273,488 clocks. The two-engine I2C device stays undecided, because its controller can talk forever, and it relies on simulation.
<!-- src: evidence/firmware-proof/proofs.json, evidence/firmware-proof/differential.json, evidence/firmware-proof/rtl-differential.json, docs/firmware-proof.md -->

A browser page in [demo/](../../demo/README.md) runs the same Python files. A reader can break a program, press Prove, and see the failing input on the waveform.
<!-- src: demo/README.md, demo/build.py, demo/test_demo.py -->

## Protocols demonstrated

| Firmware | Demonstrated behavior | Digital evidence |
| --- | --- | --- |
| UART | 8N1 transmit and receive, echo, XOR and addressed replies, plus repeated half-duplex echo under a specified request gap. | Independent RTL wire peers in `verification/tb_protocols.sv` check all 256 transmit bytes, receive phase and framing cases, and all 256 payloads for each one-request responder. `tools/differential.py` compares UART examples cycle by cycle. `verification/tb_uart_service.sv` exercises 258 exchanges, including 256 on one START, with a behavioral program store. <!-- src: verification/README.md, verification/tb_protocols.sv, tools/differential.py, evidence/functional/verification/report-all.json, evidence/functional/service/report.json --> |
| SPI modes 0–3 | Controller, one full-duplex MSB-first byte per transaction. Clock polarity and phase are set by the loaded program. | The independent RTL peer in `verification/tb_protocols.sv` checks eight representative bytes per mode and the wire timing. The differential run checks all four firmware modes against the cycle model. <!-- src: docs/examples.md, verification/README.md, verification/tb_protocols.sv, evidence/functional/verification/report-all.json, evidence/functional/differential/report.json --> |
| I2C | Single controller with open-drain SCL and SDA, Standard- and Fast-mode timing profiles, ACK/NACK, bounded clock stretching and a one-byte repeated-START read. | An independent resolved-bus RTL peer in `verification/tb_protocols.sv` checks SCL timing, ACK/NACK, stretching, repeated START, final controller NACK, STOP and a stuck-clock timeout. <!-- src: docs/examples.md, verification/README.md, verification/tb_protocols.sv, evidence/functional/verification/report-all.json --> |
| I2C device | One stored byte at address `0x50`, register `0x10`, with address match, ACK/NACK and repeated START. It runs without the host, alongside the unchanged controller programs on the other engine. 84 instruction words. | `test_i2c_controller_and_device` runs both engines on one bus in RTL and on the signed-off netlist (gate-level replay run `51954528097` of the netlist from run `50982884270`, 6/6). In the cycle model, `verification/i2c_device.py` adds randomized controllers and writes cut short after every bit, and rejects 11 broken devices. |
| 1-Wire | Reset with presence detection, then one byte written and one read in 70 µs slots, using open-drain output. 500 µs reset low; 5 µs and 64 µs write lows; read sampled 12 µs into the slot. 38 instruction words. | `verification/firmware_protocols.py` decodes DQ from the pins against the 1-Wire timing windows, with a reacting slave model at nominal, minimum and maximum presence timing. It rejects a missing presence pulse and a read sampled too late. <!-- src: programs/onewire_read_byte.plasm, verification/firmware_protocols.py, verification/tb_firmware_protocols.sv, docs/research/protocol_firmware_extensions.md --> |
| WS2812B (NeoPixel) | Two 24-bit GRB pixels: 400/800 ns highs, 850/450 ns lows, 1,250 ns cells (spec ±150 ns), then a latch low over 50 µs. 22 instruction words. | The pin monitor decodes every cell, checks each high, low and period against the datasheet windows, and rejects a 600 ns high. <!-- src: programs/ws2812b_tx.plasm, verification/firmware_protocols.py, docs/research/protocol_firmware_extensions.md --> |
| NEC infrared | 9 ms leader mark, 4.5 ms space, 32 pulse-distance bits with inverse address and command bytes, and a stop mark, with a 38 kHz carrier on a second pin. 118 instruction words. | The monitor decodes all 32 bits, checks both inverse bytes, measures the carrier inside every mark, and rejects a 4.0 ms leader space. <!-- src: programs/nec_tx.plasm, verification/firmware_protocols.py, docs/research/protocol_firmware_extensions.md --> |
| Manchester (IEEE 802.3) | 1 Mbit/s transmit with 500 ns half-cells and mid-bit transitions. 26 instruction words. | The monitor decodes `0x96` and `0x69` and checks every transition against the half-cell grid. It rejects a transition placed off the grid. <!-- src: programs/manchester_tx.plasm, verification/firmware_protocols.py, docs/research/protocol_firmware_extensions.md --> |
| USB low-speed send | One DATA0 packet with a 675 ns bit cell at 40 MHz. The rate is 1.23% slow against the ±1.5% allowance. The demo board's clock accuracy is unconfirmed. | The digital pin decoder checked SYNC, PID, the payload, CRC16, three stuffed bits and end-of-packet timing. |
| 10BASE-T send | One minimum 64-byte frame, with 50 ns Manchester half-cells. An external line driver and transformer are required. | The digital pin decoder checked preamble, start delimiter, payload, FCS and the 300 ns positive end hold. Both transmit examples ran in RTL simulation in run `50911279667`. |
| Withheld extension | Eight pulse-width request bits on one pin, followed by request XOR `0xA5` as UART on another. | `verification/reviewer_heldout.py` and `verification/tb_heldout.sv` load and read back the image over SPI and check the external pins on the full RTL top with the IHP SRAM functional models. The archived run covers 768 replies and nine timeout cases. <!-- src: docs/review/HELDOUT_CONTRACT.md, docs/review/FUNCTIONAL_ACCEPTANCE.md, evidence/functional/heldout-complete/report.json --> |

The reviewer selected the pulse-width request before freeze and shared it with the coordinator. The implementers received the contract after the `rtl-freeze-1` tag. Their program waited for each rising edge, sampled between the two legal pulse widths, and used a bounded wait to detect a stuck-high input. After eight bits it transformed the byte and ran the anchored UART transmit loop. All six RTL files used in the complete run matched the freeze tag.
<!-- src: docs/review/HELDOUT_CONTRACT.md, docs/review/FUNCTIONAL_ACCEPTANCE.md, programs/pulse_uart_heldout.plasm, evidence/functional/heldout-complete/report.json -->

The independent monitor checked every possible request byte at three launch phases, then checked missing-first-pulse, missing-next-pulse and stuck-high cases. Across the normal cases, the first UART edge arrived 38.24–62.88 core clocks after the final request edge, within the specified 20–128-clock window. The UART bit cells were exactly 80 clocks. In the timeout cases the reviewer verified fresh faults, pin release within 512 clocks and a further 1,024 clocks without a stale reply. The monitor observes external pins and retrieves status through SPI without consulting the instruction model.
<!-- src: docs/review/HELDOUT_CONTRACT.md, docs/review/FUNCTIONAL_ACCEPTANCE.md, evidence/functional/heldout-complete/report.json -->

We repeated all 777 cases on the final hardware candidate in whole-chip RTL simulation. With both options off, and again with the Shifter (USB and Ethernet send) on, all 777 pass, and every recorded pin change, request edge and final status matches the `rtl-freeze-1` recording at the same time within its case. L1 (early fetch) is different. The withheld program counts clocks at the normal instruction cadence, so with L1 on its reply bits land one clock off the required 80-clock grid. All 768 replies then fail the exact-grid check and the nine timeout cases still pass. This program runs with L1 off, which is the default. [Compatibility table](../examples.md#compatibility-with-l1-early-fetch)
<!-- src: evidence/functional/heldout-candidate/report.json, verification/candidate_heldout.py -->

![Digital simulation trace of the pulse-width request and UART reply](../figures/heldout_response.png)

_One simulated exchange. The incoming byte is `0x3C`, the returned byte is `0x99`, and the shaded interval marks the allowed response-start window._
<!-- src: docs/DEMONSTRATION.md, docs/figures/manifest.json, evidence/functional/heldout-complete/external_pins.csv -->

### Added as firmware on the final hardware

These programs need no hardware change. Each has a wire monitor written from the protocol's rules, and each monitor must also reject deliberately wrong waveforms.

| Group | Programs |
| --- | --- |
| Named in the contest | CAN transmit and match-and-acknowledge at 125 and 500 kbit/s, JTAG host, SWD host, PS/2 host and keyboard |
| Buses and devices | SPI device modes 0–3, I²S transmit, 74HC595 chain, HD44780 display, LIN master, Modbus RTU request |
| Signalling | DShot600, servo PWM, Wiegand, DALI, SENT, DMX512, MIDI |
<!-- src: docs/protocols.md, verification/named_protocols.py -->

All 1,892 cases pass on the engine RTL, half of them with L1 on, and match the model over 39,806,478 clocks. Each program handles a bounded transaction. For example, the CAN receiver matches one precompiled frame, and it has no resynchronization or retry. The [protocol table](../protocols.md) gives the limits of each.
<!-- src: docs/protocols.md, .github/workflows/firmware.yaml -->

**Low-speed USB device.** At a 36 MHz core clock a low-speed bit is exactly 24 clocks. One engine listens for tokens while the other captures SETUP data and sends replies. In whole-chip RTL simulation, an idealized host resets the device, reads its descriptors, assigns an address and selects its configuration, in two request orders. All 45 replies are correct and start 67–71 clocks after the host's packet ends, about 1.9 µs. The management host prepares descriptor data and address changes over SPI. This is not a compliant device: a corrupted SETUP CRC16 can still be acknowledged, addresses are limited, no interrupt endpoint is served, and it has not met a real USB host or transceiver.
<!-- src: docs/usb-device.md, test/test.py (test_usb_36mhz_enumerate), verification/usb_ls_enumerate_sweep.py -->

## What a new protocol needs

Write the pin and timing sequence in assembly, assemble it to instruction words, and upload it over SPI. The host configures the pins and preloads any data the program needs. A peer or wire monitor can then judge the new behavior using that protocol’s own timing and framing rules. The withheld extension used that workflow on the same engines, instruction set, memory and pin interface.
<!-- src: docs/toolchain.md, docs/host.md, docs/review/HELDOUT_CONTRACT.md, docs/review/FUNCTIONAL_ACCEPTANCE.md -->

| Resource | Limit |
| --- | --- |
| Program storage | 256 words per engine, 32 bits per word. Reload while stopped. <!-- src: docs/OPERATING_ENVELOPE.md --> |
| Timing resolution | Sequential instructions normally take two clocks. Eligible successors can execute after one clock with L1 (early fetch). Armed waits check every clock and scheduled updates can land on a 25 ns tick at 40 MHz. <!-- src: docs/OPERATING_ENVELOPE.md, docs/architecture.md --> |
| Timing horizon | The 24-bit counter wraps after about 419 ms at 40 MHz. A single scheduled interval is at most 8,388,607 clocks, about 210 ms at that target. <!-- src: docs/OPERATING_ENVELOPE.md --> |
| Pins | Eight shared digital protocol pins, with disjoint ownership for driven pins. The management SPI uses separate pins. <!-- src: docs/OPERATING_ENVELOPE.md, docs/host.md, info.yaml --> |
| Host service | Finite TX, RX and trace queues share the bandwidth of the 64-bit SPI frames. A sustained stream must fit the host’s drain rate. <!-- src: docs/OPERATING_ENVELOPE.md, docs/host.md --> |

Timing is defined at the internal counter and synchronized inputs. An asynchronous edge has phase-dependent observation latency, and independently synchronized pins require firmware to sample in a stable-data window. External pull-ups, level shifting and any required transceivers are board responsibilities. The demonstrated I2C firmware covers a single controller and specific transactions. New link rates or roles need their own digital tests and physical validation.
<!-- src: docs/OPERATING_ENVELOPE.md, docs/examples.md -->

## Verification

**RTL simulation.** Directed tests check instruction timing, timeout precedence, FIFO boundaries, cancellation, ownership and a complete counter wrap. Whole-top tests cover host framing, program readback and invalidation, lane isolation and trace loss with both the register-store backend and the IHP SRAM functional model. The I2C peer caught a concrete firmware error. The high and low phases met their individual minima, yet their sum allowed an SCL frequency above the mode limit. The corrected program budgets a full nominal period, and the monitor checks rise-to-rise timing.
<!-- src: verification/README.md, evidence/functional/verification/report-all.json, docs/review/FUNCTIONAL_ACCEPTANCE.md -->

**An outside decoder.** The programs and our monitors share authors, so a shared misreading of a rule could pass both. sigrok's packaged decoders were written by other people. They read 43 RTL waveforms across 18 protocol families and match the expected fields in all of them, and they reject a damaged copy of each. The first run also showed that our simulated 1-Wire sensor released the line in the middle of a read slot. The program was correct and the simulated sensor was fixed. PS/2 host-to-device frames, SENT and six other programs have no suitable packaged decoder.
<!-- src: docs/research/sigrok_pin_decode.md, .github/workflows/sigrok.yaml, verification/sigrok_vectors.py -->

**Differential simulation.** A separate Python model implements the instruction contract. The archived run compares pins and enables, events, faults and queue handshakes against RTL across 88 test cases and 131,280 cycles of synchronized digital stimulus. The wire peers independently check protocol timing and transaction semantics.

The four protocols added after the freeze (1-Wire, WS2812B, NEC and Manchester) are firmware only. They run on the frozen RTL in a separate suite of 12 cases, five of them deliberate defects that the monitors must reject. Across those cases, 5,922,878 cycles of RTL output matched the model cycle by cycle.
<!-- src: verification/firmware_protocols.py, verification/run.py (suite firmware), harkiret01/protocol-lab-asic test run 51026436933 log (all 12 firmware cases pass, 5 of them rejections); cycle total from wandrew002/protocol-lab-asic Actions run 50154157465 test-results/build/verification/firmware/report.json -->
<!-- src: docs/toolchain.md, verification/tb_model_trace.sv, evidence/functional/differential/report.json, docs/review/FUNCTIONAL_ACCEPTANCE.md -->

**Formal checks.** The bounded FIFO proof checks occupancy, boundary behavior, data stability and watched-item ordering at depths 1, 3, 4 and 8 over 20 modeled edges with reset on the first edge. A reachability witness exercises the watched-item check. Separate temporal induction covers FIFO control and occupancy at those depths with payload data fixed to zero. The proofs apply to the stated FIFO properties. The formal gate adds induction for 14 engine properties and three two-lane properties. It checks ownership, safe release, fetch validity and FIFO handshakes. Archived run `52402463937` passed on the candidate engine and top source hashes and rejected 19 engine mutants. The proof uses a 256-word engine and modeled digital inputs after reset. Full ISA behavior, progress, SRAM behavior and physical timing are outside its scope. [Formal gate report](../../evidence/functional/formal-engine/report-shifter.json)
<!-- src: verification/README.md, verification/fifo_formal.sv, verification/fifo_control_formal.sv, evidence/functional/formal/report.json, evidence/functional/formal-control/report.json -->

**Mutation tests.** The author-selected suite detected ten injected defects. The reviewer separately chose two fault concepts after the tests existed. One substituted live data for the latched trace high word and the other preserved validity bits after program invalidation. Applying the validity fault to both memory backends gave three reviewer-selected mutant instances. Each compiled and triggered a functional checker failure with an unmodified baseline that completed successfully.
<!-- src: verification/README.md, evidence/functional/mutations/report.json, evidence/functional/reviewer-mutations/first-run.json, docs/review/FUNCTIONAL_ACCEPTANCE.md -->

**Synthesis estimates.** Generic synthesis counts each opaque SRAM as one cell. In a separate Yosys/ABC experiment using the pinned typical IHP library and SRAM macro area, the two-engine design with 256 words per engine mapped to about 0.338 mm². The mapped comparison also held capacity constant at 64 words per engine. At that capacity, switching from flip-flop stores to SRAM reduced mapped area by 42.69%. These estimates use summed mapped cell and macro area before placement and routing.
<!-- src: physical/ppa_results.md, evidence/ppa/comparison.json, evidence/ppa/two256_sram_mapped/manifest.json -->

## Physical design status

The final hardware candidate, with L1 (early fetch) and the Shifter (USB and Ethernet send), passes the official Tiny Tapeout flow on this repository. [Run `52413754861`](https://github.com/harkiret01/protocol-lab-asic/actions/runs/52413754861) built commit `c106649` with pinned LibreLane `3.1.0.dev8`. The layout, precheck and gate-level jobs all passed. A [manifest](../../evidence/release/gds-52413754861.json) ties the final GDS, LEF, netlist and DEF hashes to the hardware sources. Nothing has been measured on silicon.
<!-- src: https://github.com/harkiret01/protocol-lab-asic/actions/runs/52413754861, evidence/release/gds-52413754861.json, physical/source_artifact_manifest.py -->

| Item | Final hardware result |
| --- | --- |
| Area / tiles | 8 × 4 tile allocation. The die measures 1,225,260 µm². Standard cells take 468,259 µm². Reported utilization is 0.469 overall and 0.422 for standard cells. <!-- src: info.yaml, run 52413754861/GDS_logs/runs/wokwi/final/metrics.json --> |
| Clock | Post-route timing closed at 40 MHz in all three corners with a 25 ns clock constraint. <!-- src: info.yaml, run 52413754861/GDS_logs/runs/wokwi/58-openroad-stapostpnr/summary.rpt --> |
| Setup slack | Worst slack +6.562 ns at `nom_slow_1p08V_125C`. 0 violations in all three corners. <!-- src: run 52413754861/GDS_logs/runs/wokwi/58-openroad-stapostpnr/summary.rpt --> |
| Hold slack | Worst slack +0.094 ns at `nom_fast_1p32V_m40C`. 0 violations in all three corners. <!-- src: run 52413754861/GDS_logs/runs/wokwi/58-openroad-stapostpnr/summary.rpt --> |
| Slew, capacitance, routing DRC and antenna | 0 violations of each. <!-- src: run 52413754861/GDS_logs/runs/wokwi/final/metrics.json --> |
| LVS | 0 errors and 0 net, device or pin differences. Netgen reports a unique match. <!-- src: run 52413754861/GDS_logs/runs/wokwi/66-netgen-lvs/reports/lvs.netgen.rpt --> |
| Tiny Tapeout precheck | All 10 checks passed, including SG13CMOS5L DRC. <!-- src: run 52413754861/precheck_reports/results.md --> |
| Gate-level test | 12 of 12 tests pass on the routed netlist: UART end-to-end, SPI modes 0 and 3, I2C write and read, the two-engine I2C controller/device test, the L1 (early fetch) benchmark, USB low-speed and 10BASE-T sending, and three Shifter tests. 31,372,387 ns of simulated time, using functional cell and SRAM models. <!-- src: https://github.com/harkiret01/protocol-lab-asic/actions/runs/52413754861 (gl_test job log, TESTS=12 PASS=12) --> |
| Power connectivity | Final-ODB check passed in [run `52437859108`](https://github.com/harkiret01/protocol-lab-asic/actions/runs/52437859108). VGND is fully connected. VPWR had 0 unconnected shapes or instances and only the 34 known SRAM-gap short markers. <!-- src: run 52437859108 power-connectivity.json, physical/power_connectivity_verdict.py --> |
| Input synchronizers | The final-ODB audit found all 12 two-flop input synchronizer chains intact in [run `52435562501`](https://github.com/harkiret01/protocol-lab-asic/actions/runs/52435562501). It checks connectivity and placement. It does not estimate metastability. <!-- src: run 52435562501 synchronizer-audit/report.json --> |
| Reported power | 10.6 mW from the flow's own estimate, without a simulated workload. <!-- src: run 52413754861/GDS_logs/runs/wokwi/final/metrics.json (power__total) --> |
| Silicon measurements | PENDING fabricated-silicon measurements. The results above are pre-silicon. <!-- src: docs/OPERATING_ENVELOPE.md, docs/review/RELEASE_READINESS.md --> |

**Cost of the two options.** The earlier design without them had 373,968 µm² of standard cells, +7.096 ns worst setup slack and +0.071 ns worst hold slack. L1 (early fetch) added 10,777 µm² and the Shifter (USB and Ethernet send) added 83,514 µm². The earlier design also passed this flow, in [run `50982884270`](https://github.com/harkiret01/protocol-lab-asic/actions/runs/50982884270).
<!-- src: docs/proposals/HW_UPGRADE_PROPOSAL.md, run 50132740761/GDS_logs/runs/wokwi/final/metrics.json, https://github.com/harkiret01/protocol-lab-asic/actions/runs/51151931168 (L1) -->

**SRAM power check.** The build disables `RUN_IRDROP_REPORT`. OpenROAD commit `6cb748e66` added a check for shorts against instance obstructions. It reports 34 false short markers where VPWR Metal4 stripes cross a gap between the SRAM's `VDD!` and `VDDARRAY!` columns. The LEF abstract marks the gap as obstructed, and the macro GDS shows the gap is empty of Metal4. Tiny Tapeout's SRAM example passed the IR-drop step on LibreLane `3.1.0.dev4`, which predates the OpenROAD check. Tiny Tapeout's ROM example disables the same step and relies on LVS. Here the clean LVS and the standalone final-ODB check establish VPWR and VGND connectivity. The standalone check tests for opens independently of shorts and accepts only the known gap markers. The build omits quantitative voltage-drop analysis.
<!-- src: src/config.json, https://github.com/harkiret01/protocol-lab-asic/pull/1, run 50132740761/GDS_logs/runs/wokwi/final/metrics.json, run 50132740761/power/power-connectivity/power-connectivity.json, physical/power_connectivity_verdict.py -->

## How we used AI

The project used AI specialist agents for architecture and RTL, the assembler and example firmware, verification, physical integration, and top-level integration. An independent AI reviewer was assigned to examine evidence and could block acceptance or require a rerun. The project’s working rules ask for traceable tool and source versions and prohibit the reviewer from approving work they implemented. The history records the initial implementation and verification baseline, the SRAM integration, the frozen-hardware firmware exercise, and the separate physical audit and review. The review records describe concrete checks, including independent waveform decoding and deliberately injected defects.
<!-- src: README.md (Attribution and license), AGENTS.md, docs/review/REVIEW_GATES.md, docs/review/FUNCTIONAL_ACCEPTANCE.md, docs/review/POWER_REPLAY_REVIEW.md, commits f5a5b62, f257ae5, acce6df, 5bc7437 and 7cac81a -->

> **OWNER TO CONFIRM**
>
> - AI products and model versions used, and the tasks each handled.
> - Human authorship and substantive human edits or design decisions by component.
> - Human review and validation performed, including what people inspected or reran, remaining review, and who approved the final claims and artifacts.

## How to reproduce

Run from a Git checkout with Python 3.11 or later. Install Icarus Verilog (`iverilog` and `vvp`) for the RTL simulations and Yosys for the FIFO proofs. The SRAM-model fetch verifies its inputs by checksum and requires network access on the first run.
<!-- src: docs/toolchain.md, verification/README.md, physical/fetch_sram_views.py, physical/sram_views.lock.json -->

```sh
python tools/test_toolchain.py
python -c "from pathlib import Path; Path('build').mkdir(exist_ok=True)"
python tools/plasm.py asm programs/uart_tx.plasm -o build/uart_tx.hex --pad 256
python tools/timing_check.py programs/uart_tx.plasm --owner 1 --tx-ready-max 0

python physical/fetch_sram_views.py --models-only
python verification/run.py --suite all --timeout 300
python tools/differential.py
python verification/service.py

python tools/plprove.py programs/uart_tx.plasm contracts/uart_tx.json
python verification/firmware_proof_cases.py
python verification/named_protocols.py --run-rtl
python verification/sigrok_check.py   # needs sigrok-cli
```
<!-- src: docs/toolchain.md (rebuild and check), README.md (reproduce), verification/README.md -->

The timing command assumes the TX byte is ready when PULL executes. The frozen test uses a detached checkout of `rtl-freeze-1`. The candidate regression uses the current checkout. The first archived attempt hit the simulator wall-time limit. The complete run used the same image and monitor with a 600-second allowance.
<!-- src: docs/toolchain.md, docs/review/HELDOUT_CONTRACT.md, evidence/functional/heldout/report.json, evidence/functional/heldout-complete/report.json -->

```sh
git worktree add --detach build/rtl-freeze-1 rtl-freeze-1
mkdir -p build/rtl-freeze-1/build/pdk
cp -R build/pdk/sram build/rtl-freeze-1/build/pdk/
python verification/reviewer_heldout.py programs/pulse_uart_heldout.hex \
  --root build/rtl-freeze-1 --timeout 600 --build-dir "$PWD/build/heldout-complete"
python verification/candidate_heldout.py
python verification/run.py --suite formal-engine
python verification/formal.py
python verification/formal_control.py
python verification/mutate.py --timeout 300
python verification/reviewer_mutations.py
```
<!-- src: docs/review/HELDOUT_CONTRACT.md, verification/README.md -->

The verification runners write fresh reports under `build/`. The archived [digital evidence](../../evidence/functional/README.md) preserves the earlier source, program and tool records. The [physical flow guide](../../physical/README.md) identifies the pinned implementation tools and the reports to retain with the final GDS.
<!-- src: verification/README.md, evidence/functional/README.md, physical/README.md, physical/toolchain.lock.json -->

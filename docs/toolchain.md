# Toolchain and host tools

The tools use the Python standard library. They are intentionally small enough to audit. The model was written from the architecture contract, not translated from RTL. Protocol waveform checking is a separate verification responsibility.

## Rebuild and check

From the repository root:

```text
python tools/build_programs.py
python tools/test_toolchain.py
python tools/differential.py
python tools/plasm.py asm programs/uart_tx.plasm -o uart.hex --pad 256 --listing uart.json
python tools/plasm.py dis uart.hex
python tools/timing_check.py programs/uart_tx.plasm --owner 1 --tx-ready-max 0
```

Generated program JSON files contain source listings, unpadded word counts, pin ownership, payload examples and assumptions. HEX files are padded to 256 words with HALT only to make simulator loading deterministic. The host loader should load the unpadded instruction count from JSON. Padded words are not evidence of program capacity use. `build_programs.py --aw 6` can regenerate 64-word fixtures for the smaller library configuration; final hardware and default outputs use AW8.

## Assembly language

Instructions are one 32-bit word. Labels use `name:` and constants use `.equ NAME expression`. Operands are comma separated; comments start with `;` or `#`. Integer expressions support arithmetic and bitwise operators, with no calls, attribute access or executable Python. Forward label references are supported; constants must be defined before other constants that depend on them.

Examples:

```text
.equ HALF_PERIOD 20
LDI X, 8
MARK
bit:
OUT MSB, 1
STAGE 1, 1, 1
COMMIT_AT HALF_PERIOD
IN MSB, 2
STAGE 1, 0, 1
COMMIT_AT HALF_PERIOD
JMP LOOP, bit
HALT
```

The complete opcode contract is in [architecture.md](architecture.md). `LDI` accepts OSR, X, ISR and Y. Branches accept ALWAYS, LOOP, PINLOW, PINHIGH, ZERO, NONZERO and YLOOP. `JMP label` abbreviates ALWAYS. Pin branches include the pin before the target. `WAIT` modes are LOW, HIGH, RISE and FALL. OUT/IN use LSB or MSB explicitly. `MOV OSR, ISR` copies a received byte into the transmit shifter without clearing ISR; `XOR ISR, immediate` transforms or compares that byte. Both take two cycles, have strict reserved-bit checks, and emit no trace event.

The assembler rejects invalid operands, reserved encodings produced through ordinary mnemonics, duplicate symbols and images exceeding the selected address width. `.word` deliberately permits raw 32-bit encodings for fault tests; such an image may be rejected by disassembly, analysis or hardware. Default address width is eight, matching the 256-word store. Explicit AW6 support remains for smaller engine library tests. Address-width changes in a command do not change the actual hardware.

The final physical word may contain HALT or a taken branch. A noncontrol operation or fallthrough at that address faults before side effects. Put HALT at the end of a bounded program; loading a larger HEX file cannot extend the store.

## Timing analyzer

`timing_check.py` explores bounded control flow with concrete X/Y counters. Unknown pin and input-register conditions fork into both outcomes. It tracks intervals for instruction time and time since the current anchor. It rejects paths that can reach scheduled operations late, stage twice, commit without staging, write unowned pins, fetch outside the image, or fall off the physical store.

Results have three statuses:

- `bounded_under_assumptions`: every explored path terminates within the reported internal-cycle interval under the supplied assumptions.
- `unproven`: an external event/service bound is absent, or an exploration limit prevents a conclusion.
- `error`: at least one explored path violates a checked requirement.

For example, `--tx-ready-max 0` asserts that every PULL already has a byte available. `--wait-ready-max 1000` asserts that each awaited pin condition occurs within 1000 internal cycles; for an edge WAIT the minimum is one. `--rx-space` asserts capacity at every PUSH. These are assumptions the environment or another proof must justify. The analyzer does not manufacture them from observed happy-path behavior.

No result certifies protocol compliance, analog sampling, setup/hold at pads, metastability, or external clock accuracy. Interval propagation can conservatively reject a feasible correlated path. Unconditional loops eventually hit an exploration limit and remain unproven; the checker is not a general WCET solver.

## Cycle interpreter

`plmodel.Machine` accepts numeric instruction words and already synchronized pin inputs. Each `step` is one internal clock edge. `run` supplies a convenient bounded execution wrapper. Events record cycle, 24-bit time, kind, data, output values and enables. At most one final event is observable on an edge. The model implements reset/stop, output ownership/open-drain normalization, finite wait outcomes, nested counters and anchor expiration.

The model is one oracle, not the sole oracle. Tests independently compare UART bit positions, clock windows and peer transactions. A shared ISA misunderstanding can make model and RTL agree while both violate a wire protocol.

`tools/differential.py` compiles the independent verification agent's generic stimulus adapter and compares RTL against the interpreter every cycle. The corpus includes AW6/AW8 address boundaries, reserved F-suboperations, received-byte transforms, seeded programs, UART responders and all SPI modes. It checks pin values/enables, fault/running/done, timestamped events and FIFO acceptances. Generated programs, stimuli, raw RTL traces and a source-hashed report are retained in build/differential. This corpus is a finite differential test, not an equivalence proof. Event fields are compared when event-valid is asserted; stale values on an inactive event port are intentionally ignored.

## Host software

[host.md](host.md) defines the actual wire protocol. `host/protocol_lab.py` provides framing, response decoding, readback-verified program loading, FIFO traffic, status polling and trace retrieval. Pass it a transport callable that performs an entire eight-byte CS-framed SPI exchange. `batch` uses N+1 transactions for N commands; `request` uses two. A trace retrieval through the simple `trace()` helper therefore uses four transactions, not the two-command theoretical lower bound.

`host/rp2350_micropython.py` is a separate minimal MicroPython adapter with `SpiTransport`, `transact`, and `load`. It requires explicit SPI and GPIO pin numbers matching the actual board wiring. It does not import the CPython dataclass-based library. Its default SCLK is 1 MHz and it inserts conservative CS gaps. The device core clock, selection/reset controls and physical wiring must already be configured; the adapter does not guess board revision pin mappings.

Loading follows STOP, FLUSH, INVALIDATE, WRITE, READBACK, CONFIG. Preload bounded payloads, START, then poll and drain results. A successful START reply means command acceptance, not program success. Inspect the engine fault field. Hardware reset invalidates program memory, so reload afterward.

Both host libraries read capacity from PING rather than assuming 64 words. The capacity field is one byte: values 1..255 represent that many words and zero encodes 256. Address fields remain 16-bit; word255 is loaded and read back normally. The autonomous UART examples require no preload: arm the engine, send the peer request, then read the response or diagnostic result.

The bus has one host owner. Concurrent clients can disrupt the response pipeline or trace snapshot. The first revision has no transport CRC or sequence number: command framing errors are detected, while arbitrary bit corruption is not. Readback protects loaded instructions against many transfer errors but is not an end-to-end packet-integrity guarantee.

## Frozen-hardware firmware challenge

`programs/pulse_uart_heldout.plasm` was authored after the implementation specialist received the reviewer’s pulse-request/UART-response contract and after `rtl-freeze-1` was published. It uses 20 existing instructions. The independent runner checks the frozen six RTL files, real SRAM models, host loading/readback, external pins and exact UART transition times. Neither its benchmark nor its acceptance checker is changed by the firmware generator.

The first complete-run attempt used the runner’s default 180-second wall timeout and failed with `simulation timeout`; its report and partial trace are preserved in `build/heldout`. A second attempt uses identical firmware bytes, hardware and monitor with a 600-second wall allowance in a separate directory:

```text
python verification/reviewer_heldout.py programs/pulse_uart_heldout.hex --timeout 600 --build-dir build/heldout-complete
```

This is a resource-limit change, not an acceptance relaxation. A result is valid only if the report says PASS, `complete_case_count` is true, all 777 cases are present, and all frozen-RTL checks match. The source program and generator retain their 20-word implementation; HEX padding is solely for consistent simulator loading.

The second complete run passed all 777 cases and all six frozen-source comparisons. Both attempts used the same input image (raw runner-image SHA256 `52152b7def9effc69c4fed9aa1b34988dccb9d197d3d32384304b6321a4bcdea`); there was no instruction revision between them. The first provisional artifact name was renamed to the contract’s `pulse_uart_heldout` name. The runner writes its copied HEX with native line endings; the repository keeps LF, so normalized image hashes are the relevant comparison to the source HEX. Measured response-start delays ranged from 38.24 to 62.88 core clocks after the final asynchronous request edge, within the required 20..128-clock interval. This result is whole-chip digital RTL simulation with actual SRAM functional models, not physical or silicon qualification.

## Review-driven fixes

The independent reviewer found and caused correction of a raw-image capacity hole in the timing analyzer, an unhandled bare JMP input, and ambiguity in last-word side effects. The independent I2C monitor found a maximum-frequency violation despite individually acceptable high/low minima; the generator now allocates a full nominal period in its delay pair before instruction overhead. These failures are covered by regressions or the wire-level monitor, rather than hidden as successful initial results.

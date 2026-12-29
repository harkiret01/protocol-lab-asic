# Verification decisions and source grounding

This note records inspected sources and decisions. It is not a claim of completed verification. Current results belong in generated reports with commands, tool versions and source hashes.

## Sources inspected

1. Huang et al., *Instruction-Level Abstraction (ILA): A Uniform Specification for System-on-Chip (SoC) Verification*, ACM TODAES 24(1), 2019, DOI [10.1145/3282444](https://doi.org/10.1145/3282444). Inspected the introduction, model decomposition and equivalence discussion in the [author manuscript](https://cse.iitk.ac.in/users/spramod/papers/toades18.pdf). Adopt instruction-state contracts and implementation-independent state updates. Reject hiding time: pin output, output-enable and sampled-input timing are observable architectural behavior here. Falsification: equal final registers but a one-cycle shifted output must fail.
2. Laeufer et al., *RFUZZ: Coverage-Directed Fuzz Testing of RTL on FPGAs*, ICCAD 2018, [author paper](https://kevinlaeufer.com/pdfs/rfuzz_kevin_laeufer_iccad2018.pdf), Sections 3.1-3.4. Adopt reproducible stimulus spanning inputs and time, saved seeds and deterministic replay. Reject importing its FIRRTL/FPGA platform as a prerequisite, and reject using test-only reset machinery to hide missing silicon reset behavior. Falsification: replaying a seed from independently randomized uninitialized memory must retain the promised observations after a valid program load.
3. Lisherness, Lesperance and Cheng, *Mutation Analysis with Coverage Discounting*, DATE 2013, [official paper](https://past.date-conference.com/proceedings-archive/2013/PDFFILES/IP1_02.PDF), all four pages, especially Sections III-IV. Adopt checker-sensitivity experiments: a reached behavior is not necessarily checked. Reject interpreting a mutation percentage as a proof. Falsification: introduce off-by-one timing, wrong sampling edge, ignored stretching and OE faults; compilation failures do not count as detected functional faults. Classify surviving/equivalent mutants.
4. Kande et al., *TheHuzz*, USENIX Security 2022, [official paper](https://www.usenix.org/system/files/sec22-kande.pdf), Sections 4.2-4.5 and 5. Adopt executable-reference comparison and malformed-encoding tests. Reject dependency on its commercial simulator/optimizer and transfer of its CPU speedup numbers to this engine. The reference and RTL may share a mistaken interpretation, so independent wire monitors remain necessary.
5. NXP, [UM10204 I2C-bus specification and user manual, Rev. 7.0](https://www.nxp.com/docs/en/user-guide/UM10204.pdf), Sections 3.1.1-3.1.9 and timing tables. Monitor resolved SDA/SCL, START/STOP, byte ordering, ACK slots and target clock stretching. A released SCL output is not evidence that the physical bus is high. Digital testbench pull-ups do not model analog rise time or electrical compliance.
6. Microchip, [SPI Transfer Modes](https://onlinedocs.microchip.com/oxy/GUID-DDF2C9BC-07FB-4ABF-938A-774B157B4519-en-US-11/GUID-0E901CC4-8D8D-458D-8FF5-8898F0C41259.html), mode table; [USART Frame Formats](https://onlinedocs.microchip.com/oxy/GUID-80B1922D-872B-40C8-A8A5-0CBE009FD908-en-US-3/GUID-FF93E240-2F3F-4EB9-AC89-9F8C22F65782.html), frame description. SPI monitors select sampling edges from CPOL/CPHA independently of firmware generation. UART monitors sample the actual line at bit centers and check start/stop and LSB-first ordering. These are vendor interface references, not universal SPI electrical timing guarantees.
7. The public [table-driven protocol-emulator project](https://github.com/mrnathanhumphrey-droid/protocol-emulator-asic), README inspected. Its advertised timing and mutation work motivates comparison and cautious novelty claims. Its results have not been reproduced here; no code has been copied from it.

## Independent observations

The testbench must observe cycle-stamped outputs and enables, resolved open-drain buses, committed samples and explicit error flags. Protocol expected values are decoded from wires using the interface rules above; they are not calculated by invoking the same program generator or instruction model under test. Directed core tests may use literal instruction words to avoid an assembler bug masking an RTL bug.

Expected precedence must be tested at boundaries: reset versus scheduled commit; halt versus commit; event versus timeout; simultaneous FIFO push/pop; past versus future deadline; timer wrap; forbidden fetch and reload. Covers should establish that important assertion antecedents occur. Environment assumptions are listed rather than silently constraining away hostile inputs.

## Evidence scope

Native Icarus simulation is the first execution path. Python's standard library orchestrates compilation and gathers hashes and transcripts. Tiny Tapeout cocotb integration is retained separately for the official flow. Test simulation does not establish gate-level, physical, FPGA or fabricated-silicon performance. Asynchronous input behavior in a two-state digital simulator cannot prove metastability resolution or analog timing margins.

## Engine fetch preflight

- The ILA distinction between architectural behavior and implementation details led to observing the request address at the engine interface. L1 can request its sequential successor and the shifter can request a stream word. Comparing against a particular internal PC would hard-code a fetch strategy. [ILA author manuscript](https://arxiv.org/abs/1801.01114)
- The RFUZZ coverage and replay approach led to separate reachability queries and saved traces. A reachable authorized address change shows that the rule exercises a real transition. A one-line RTL mutation would test whether the assertion rejects an unauthorized transition after initialization. A failure of the real implementation takes precedence over a mutant result. [RFUZZ paper](https://people.eecs.berkeley.edu/~ksen/papers/rfuzz.pdf)
- Exercise reset twice to challenge the checker. The first edge establishes initialized state, so a comparison involving its arbitrary pre-edge address is spurious. A later reset while idle with a nonzero address is inside the contract. Keep that trace if the literal rule fails. [Yosys SAT command reference](https://yosys.readthedocs.io/projects/yosys/en/latest/cmd/sat.html)

## Running the engine gate

Run `python3 verification/run.py --suite formal-engine` with Yosys on PATH. The suite runs independently of the RTL simulation suites. Run `python3 verification/formal_engine.py --rtl path/to/src` to check a different engine. The runner enables all capabilities declared by the engine and leaves the per-START feature controls free. CI records the original RTL and harness hashes, solver version, induction depth or bounded horizon, and named cover and mutation outcomes under `build/formal-engine/`.

The suite also proves the two-lane top level (`--check-top`): gated pads stay at zero, and the two engines never enable the same pin. This needs Icarus for the SPI replay. The proofs replace the completed transaction and store responses with free inputs in the formal copy and leave the transaction decoder and ownership logic intact. The replay exercises the unmodified top through SPI to show that a stopped engine can keep a stale owner mask after its pin is handed to the other lane. That is harmless: its output enables are zero, START reloads the mask, and the contention proof does not rely on the masks being disjoint.

Archived results: [current engine](../../evidence/functional/formal-engine/report.json), [L1, early fetch](../../evidence/functional/formal-engine/report-l1.json) at `4c0c592`, and [the symbol shifter](../../evidence/functional/formal-engine/report-shifter.json) at `fe49b10`. Each one proves 14 engine rules and 3 two-lane rules by induction, reaches every cover, and rejects every one-line defect.

## Attribution

Verification code written for this project is original. The Tiny Tapeout harness retains its Apache-2.0 attribution. The links above cite reviewed ideas and standards; they are not redistributed paper copies or incorporated source code.

## Packed symbol TX

The ILA transition comparison includes pin values, enables and the completion
event on each edge. The USB and Ethernet monitors decode captured external
pins using the proposal's protocol checks. Those checks derive CRC residues
from the received bits independently of firmware generation. Following the
mutation method above, the shifter tests exercise an added divider tick,
refill deferred to the word boundary, and missing symbol ownership checks.
Gate-level and physical evidence use the separate chip workflow.


## Candidate evidence at the second hardware freeze

The frozen peer and monitor define the held-out case roster and wire limits.
The candidate runner uses the same recorder with a build-only host mode
command and readback. Omitting that command must fail the readback test.
Removing one case from the archived trace also makes the candidate case-roster
check fail.

The L1 (early fetch) compatibility checks use the existing independent
protocol decoders and the published execution cadence. The Python replay
exercises the digital examples with unchanged timings. A one-clock UART
boundary shift, reversed SPI bit order, shortened I2C low time and a slower
USB divider each trigger the corresponding wire check.

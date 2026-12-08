# Protocol-emulator ASIC: research-backed project plan

Build a compact programmable protocol instrument with a small, precise execution model, useful target/controller behavior, and independently checkable timing evidence. Select its microarchitecture through workload and physical-design experiments. The intended advantage is a strong combination of programmability, bounded reaction time, understandable failure behavior, and reproducibility.

This document preserves the initial proposal and its decision gates. Implementation and measured evidence now live in [the project repository](../README.md). Frequencies, buffer sizes, instruction widths, and protocol rates below were experimental targets when the plan was written; consult the repository for the selected design and current verification status. Research citations refer to the numbered entries in [the annotated reading set](research/BIBLIOGRAPHY.md). No calendar schedule is imposed; progress depends on completing the gates.

## 1. What the competition actually rewards

The current rules specify an open-source, reprogrammable design in IHP 130 nm CMOS5L, at most 8×4 tiles, roughly 1 mm². There are eight input, eight output, and eight bidirectional digital pins, plus clock/reset. Flexibility leads the judging; architecture, demonstrations, verification, and writing also matter, without fixed weights. The required submission includes a public repository, RTL/tests, passing GDS/precheck, architecture/toolchain documentation, and example programs. The demo board can supply 60 MHz, but that does not establish our timing closure. Pad/mux timing estimates are not characterized guarantees. [Competition rules and FAQ](https://blog.janestreet.com/protocol-emulator-asic-competition/).

Our interpretation: the most persuasive entry will make a reviewer comfortable both using the chip and believing its claims. We should optimize useful, verified behavior per physical resource, rather than maximize opcode count, nominal clock frequency, or the number of protocol names in a README.

### A necessary competitive correction

Public entries already describe much of the obvious feature set:

| Public project | Claimed direction | Consequence for our positioning |
|---|---|---|
| [Rishadd/protocol_emulator](https://github.com/Rishadd/protocol_emulator) | Two engines, programmable CRC, line coding, logic analysis | Multiple engines and many protocol examples alone are not a distinctive pitch. |
| [mrnathanhumphrey-droid/protocol-emulator-asic](https://github.com/mrnathanhumphrey-droid/protocol-emulator-asic) | Shared scheduling, response-time analysis, mutation tests, formal work, recorded hardware evidence | “We use formal verification” and “we analyze timing” are already crowded claims. |
| [dishishshawn/protocol-emulator-asic](https://github.com/dishishshawn/protocol-emulator-asic) | Timed faults, capture, receiver fingerprinting | Fault injection or capture alone is insufficient differentiation. |
| [PRISM](https://kdp1965.github.io/ihp-um-janestreet-prism/) | Configurable machines alongside a CPU and memory system | A programmable state-machine architecture is established competition territory. |

These are repository descriptions, not independently reproduced results or a ranking. Some public pages contain stale constraints or differing status statements. Use the official rules and our own measurements. This research does not establish that our proposed combination is unprecedented.

## 2. The product we should demonstrate

An engineer loads a short program, sees its timing assumptions, connects an ordinary device, and can reproduce both normal transactions and precisely controlled unusual behavior. The tool reports what it can support, detects documented failure conditions, and preserves enough evidence to explain a failure.

The proposed signature demonstration has four connected parts:

1. Emulate a real target and vary a response boundary, such as ACK delay or clock stretching. Capture the connected controller's behavior while the host sweeps the parameter.
2. Run a second disjoint protocol concurrently. Demonstrate that the first program preserves its promised timing under the defined traffic and buffer conditions.
3. Freeze the hardware and instruction set, then implement an independently chosen protocol or substantial timing variation through software alone. Show exactly what changed.
4. Attempt a configuration outside the supported envelope. The tool must reject an unprovable timing claim, or the hardware must take its documented timeout/overflow/late-event path. Explain the limiting resource.

An independently chosen held-out task could be a pulse-width sensor interface, a turnaround-sensitive debug transaction, or a custom handshake. Choose it after freeze from requirements prepared by someone who did not tune the architecture to it. A protocol already used to design the ISA is not genuinely held out. If the held-out test requires RTL changes, report that result honestly and repeat the freeze process.

The differentiator must be demonstrated usefulness and a measured tradeoff. The design cannot guarantee detection of every violated assumption: for example, a pulse too short to be sampled may be invisible. Such cases belong explicitly outside the guaranteed operating envelope.

## 3. Architecture hypothesis and the alternatives

The leading candidate is two small independent timed instruction engines, each with private instruction storage, sharing a clock and a simple pin interface. This is a hypothesis to test, not an early commitment to a two-core chip.

| Candidate | Reason to build a small comparison | Principal risk |
|---|---|---|
| A: one straightforward programmable engine | Establish minimum complexity, a reference ISA, and a real physical baseline | Concurrent tasks must share execution time. |
| B: two replicated small engines | Isolation and reactive latency may justify duplicated state | Decoder, storage, and timer duplication may dominate. |
| C: fixed-slot shared datapath with two contexts | May share expensive logic while keeping scheduling deterministic | A channel waits for its next slot; shared routing and fetch can reduce the gain. |

Run the same UART, SPI, I2C, and response-latency microbenchmarks on all three. Synthesize the small versions, route the two plausible leaders, then refine widths and buffering on the winner. Do not start with an enormous factorial sweep. Explore four engines only if workload concurrency, pins, and routed area make the benefit concrete. Papers 2–4 and 17 motivate this experiment.

### Leading candidate block diagram

```mermaid
flowchart LR
    H[Host loader and data link] --> C[Configuration and data FIFOs]
    C --> A[Timed engine A]
    C --> B[Timed engine B]
    MA[Private instruction memory A] --> A
    MB[Private instruction memory B] --> B
    T[Shared cycle timebase] --> A
    T --> B
    I[Input synchronizers and event observation] --> A
    I --> B
    A --> P[Registered outputs, ownership and open-drain control]
    B --> P
    P --> W[External protocol pins]
    W --> I
    A --> R[Bounded event capture and status]
    B --> R
    R --> H
```

**Clocking:** Use one internal clock and clock enables initially. Treat external protocol clocks as sampled inputs where the declared speed envelope permits. A separate input clock domain is a justified extension, not a default. Synchronizers and filters add observation delay; a filter's configuration is part of the program's timing assumptions. For sampled SPI, preserve the relationship between observed clock, data and chip select: independently synchronized pins can acquire different observation delays. Derive the external setup/hold, minimum pulse widths and oversampling requirements explicitly, then test across phases. Synchronizing each pin does not make a coherent instantaneous bus sample.

**Execution:** Start with a small shifter, bit/byte manipulation, counters, branches, pin sampling and output operations. Avoid caches, speculative execution, a general operating system, and a large register file. Evaluate instruction width from real assembled programs, including immediate/extension overhead. Fixed 16-bit or 32-bit words are candidates, not requirements.

**Memory:** Use actual supported SRAM interfaces in the feasibility prototype. Compare a small flip-flop store against a macro-backed store when useful. Private single-port stores avoid runtime instruction arbitration, but macro fetch latency still affects issue and branches. Never promise one instruction per clock because the RTL uses an array. Start with explicit fetch/execute timing and optimize it only where it constrains a useful workload. [Official CMOS5L SRAM example](https://github.com/TinyTapeout/ttihp-cmos5l-sram-example).

**Time:** Evaluate a modest-width shared cycle counter, with per-engine deadlines. Define modular comparisons and require scheduled intervals to be less than half the counter range. Test wraparound. Absolute schedule points should prevent cumulative drift; fractional-rate schemes must report their bounded cycle quantization rather than claim zero jitter.

**Timed operations:** Explore a staged pin-value/output-enable update committed at a specified cycle, plus an input-match wait with timeout. Start with at most one pending timed output per engine, not a general event queue. These are semantic candidates, not final opcodes. Specify whether an event already high satisfies a wait, how edge detection is armed, whether pre-arm edges are retained, and whether an event at the timeout boundary succeeds or times out. Store the observed event time so a response can be scheduled relative to it. A late commit must have a defined outcome; it must not silently emit a protocol-breaking pulse. Halt, reset and reload must cancel pending actions so an old program cannot drive pins after restart.

**Pins:** Give each driven pin one configured owner. Other engines may observe it. Register output value and direction together. Enforce open-drain operation as drive-low or release. Reject illegal configurations. Define a safe stopped/reset/fault state per output mode; releasing all lines is appropriate for open-drain, but other interfaces may need a documented idle level. Reconfiguration occurs only through an explicit stopped/idle boundary.

**Host:** A simple documented SPI management interface is a reasonable initial choice. A provisional allocation is three input-only pins for CS/SCLK/MOSI and one output-only pin for MISO, preserving the eight bidirectional pins for protocols. Validate management-port timing independently, including maximum SCLK rate, minimum SCLK/CS pulse widths, data timing and MISO response. Boot, halt, load, readback/check, configure, start, status, and reset/reload must work before adding convenience commands. Load executable memory only while the affected engine is stopped; runtime payload traffic uses separate FIFOs.

**Capture:** Start with a small event record carrying time, event type, relevant pins, and a discontinuity indicator. Trace fullness must never stall protocol execution. Use a defined drop policy and sticky overflow status; records after a loss must not be presented as a complete trace. Count simultaneous events and trace arbitration in the capture budget.

**Generic accelerators:** Add configurable shifts, bit reversal, CRC or line coding only when an actual program demonstrates a bottleneck and the gain survives synthesis/routing. Prefer primitives reusable across protocols. Defer a full crossbar, large logic analyzer, PLL, general CPU, or custom SRAM development unless a measured need justifies it.

## 4. What the timing claim means

A useful program report states the clock configuration, input pulse and arrival-rate limits, pin assignments, buffering requirements, host-service assumptions, bounded loops, and output timing obligations. It provides a witness or clear unsupported result when analysis fails. The first analyzer handles straight-line regions and statically bounded loops. Input waits and FIFO waits require declared bounds or become explicitly unproven boundaries; it does not analyze arbitrary software.

Separate three types of evidence:

| Claim | Appropriate evidence | What it does not establish |
|---|---|---|
| An instruction updates specified state/pins on a specified internal edge | Executable semantics, RTL comparison, scoped formal proofs | External electrical behavior |
| A program meets a digital timing contract under input/service assumptions | Bounded-path analysis, independent monitors, phase and traffic sweeps | A guarantee when assumptions are violated or metastability persists |
| The built circuit meets implementation and external timing requirements | Post-route setup/hold analysis, stated pad/board model, bench measurement | Analog guarantees unavailable from the supplied characterization |

For an externally triggered response, budget input pad delay, sampling phase, synchronization/filter latency, instruction dispatch, branch/fetch cost, output registration, and output pad delay. Clock tolerance and jitter also belong in the external budget. Do not add guessed values and label the sum “proved.” A two-flop synchronizer is a reliability mechanism with uncertain observation timing, not an exact timestamp converter. Papers 1, 8, 11 and 14 guide these distinctions.

A hypothetical analyzer failure should be understandable: “This response must occur within eight internal cycles after observation; this path can require ten, before external uncertainty.” These numbers illustrate the diagnostic, not our measured engine latency.

## 5. Workload and performance targets

Begin physical experiments at 40 MHz and evaluate 60 MHz as a second target. These are engineering choices to test. Choose the final frequency from routed timing and useful protocol headroom.

| Workload | First acceptance target | Evidence beyond a happy-path transaction |
|---|---|---|
| UART | 115,200 baud, 8N1 transmit and receive; then evaluate higher rates | Every byte value, back-to-back frames, start/stop boundaries, receiver clock mismatch, framing errors and recovery |
| SPI | All four modes, full-duplex controller at 1 MHz; then target role and rate sweep | CS interruption, first/last bit, bit order, direction release, input phase, duty-cycle limits |
| I2C | Controller at 100/400 kHz; then a target implementation | ACK/NACK, repeated START, reads/writes, clock stretching, stuck lines, timeout recovery, open-drain behavior |
| Concurrent protocols | Two disjoint streams on the selected architecture | Other-engine activity and host/trace traffic do not violate declared timing guarantees |
| Generality | Independently selected post-freeze program | No RTL or ISA changes; record program size, speed, assumptions, and awkward limitations |

For I2C, characterize or explicitly exclude multi-controller arbitration rather than implying complete support from a basic transaction demo. Derive timing and electrical acceptance from [NXP UM10204](https://www.nxp.com/docs/en/user-guide/UM10204.pdf), including rise time and pull-up/bus loading; a digital baud setting alone is insufficient.

At a hypothetical 60 MHz clock, 1 MHz SPI offers 60 clocks per bit, 400 kHz I2C offers 150, and 115,200-baud UART offers about 520.83. USB low-speed at 1.5 Mbit/s offers 40; 10 Mbit/s Ethernet offers six, or three per Manchester half-bit. These are arithmetic budgets, not achievable-performance claims. Scheduling, memory, synchronization, line coding, and electrical requirements consume the budget.

Prefer one ambitious extension after the core passes. USB low-speed is worth a feasibility study because its budget is less severe, but it still requires packet reception/transmission, stuffing, CRC, turnaround, reset and an actual host exchange; producing a waveform is insufficient. Use the [USB-IF specification](https://www.usb.org/document-library/usb-20-specification) before claiming support. Ethernet should require a compelling measured architecture advantage and an explicit physical-interface plan before becoming a commitment.

### Metrics used to choose the winner among our candidates

Measure worst-case input-to-output latency, output scheduling granularity, observed jitter envelope, sustainable event/byte rate, program bytes, FIFO capacity, maximum host pause, concurrent workload limits, mapped area, routed area/utilization, worst setup/hold paths, and available timing margin. Add workload-based power estimates if supported, labeled as estimates with stated activity.

Compare architectures at the same process/library, workload, constraints, buffering assumptions and usable program capacity; disclose unavoidable capacity differences. Do not compare FPGA LUT counts to ASIC cells. RP2040 PIO is a functional/timing baseline, not a fair whole-chip area comparator.

The [RP2040 PIO chapter](https://datasheets.raspberrypi.com/rp2040/rp2040-datasheet.pdf) is essential because side-set, stalls and synchronizers have specific observable behavior. The [TI PRU latency note](https://www.ti.com/lit/an/sprace8a/sprace8a.pdf) illustrates why instruction timing alone does not guarantee memory-access timing. These manuals are outside the research-paper count.

## 6. Project stages and exit gates

### Stage 1 — Define the contract and benchmark suite

Create a requirement-to-evidence table, a pin budget, a protocol feature matrix, and a short list of architecture hypotheses. Record which features are supported, deliberately excluded, or undecided. Establish independent external waveform specifications from standards and actual target datasheets. Estimate host payload and trace bandwidth, including framing overhead, before selecting engine count or sustained rates. Identify the local or template-CI route for running the official flow; record versions before comparing results.

**Exit:** Each promised behavior has an observable pass/fail criterion. Rates and roles are unambiguous. The first workload set can distinguish architectures instead of merely confirming them.

### Stage 2 — Prove the physical and memory path with a tiny programmable slice

Load a short program, fetch it using the supported memory timing, emit UART or a diagnostic waveform, read back status, reset, and reload. Include SRAM validity state: reset must prevent execution of uninitialized memory without pretending all SRAM bits reset. Use the [current template](https://github.com/TinyTapeout/ttihp-verilog-template) and supported macro models.

Run the official implementation flow. For SRAM, inspect power connectivity, matching physical views, and the example's power-stripe extension; verify LVS and reported connected supply shapes. The example itself notes the integration scheme is not yet silicon-proven. [SRAM integration reference](https://github.com/TinyTapeout/ttihp-cmos5l-sram-example).

**Exit:** A reproducible small GDS/precheck run, correct macro-interface simulation, known reset/reload behavior, and a realistic measured cost for storage and fetch. Resolve this before designing a large instruction set.

### Stage 3 — Compare the three architecture candidates

Build only enough of A/B/C to run the common workloads and latency tests. Compare area, memory service, reactive latency, code size, and independent progress. Include preliminary host-service and FIFO limits so a fast engine is not selected on an impossible sustained data supply. Route the two leaders. If sharing saves area but breaks target-response timing, count that as a loss for the affected workload. If replication buys no practical benefit, choose the simpler alternative.

**Exit:** An architecture decision record with comparable numbers, constraints, rejected alternatives and reasons. Instruction width, engine count and memory organization now have evidence behind them.

### Stage 4 — Freeze executable semantics and the initial toolchain

Write a small assembler, disassembler, independent reference interpreter and loader. Define every instruction's cycle effects, malformed encodings, branches, FIFO interactions, reset and halt behavior. Specify all simultaneous-event priorities. Implement the first bounded timing analysis and readable diagnostics. Keep an escape hatch for ordinary assembly; the analyzer must explicitly mark unproven regions.

**Exit:** Every opcode and boundary case has an executable semantic test. A program image can be assembled, loaded, read back, run and traced without manual edits. Compiler success is never confused with proven timing.

### Stage 5 — Complete core protocols and hostile cases

Finish UART, SPI and I2C in firmware, then add roles and concurrency in the workload table. Use peers and monitors authored from external specifications rather than translated from the DUT. Sweep edge phase, clock mismatch, duty cycle, bursts, host pauses, malformed transactions and reset during activity. Record real limiting rates rather than only nominal targets.

**Exit:** The feature matrix is backed by actual passing evidence. Missing functionality is labeled. Peer behavior does not rely on ideal delays that conveniently match our engine.

### Stage 6 — Establish the verification argument

Prove small invariants: exclusive output ownership, legal open-drain drive, valid program fetch, FIFO bounds and data ordering, reset behavior, and defined timer outcomes. Compare model and RTL using timestamped input/output/OE events. Test assumptions for reachability and avoid vacuous proofs. Record whether each result is bounded, inductive or simulation-based.

Add structured fuzzing and save minimized reproducers. Seed faults into timers, branching, sampling edges, FIFOs, output direction and reset. Each important checker should detect a relevant wrong design. Explain surviving mutations and use additional held-out mutations rather than tuning solely to a published score.

**Exit:** Reproducible proofs and regressions, explicit assumptions, a mutation-to-checker table, and a common bug corpus. A passing test count alone does not satisfy this stage. Papers 8–13 provide the methods.

### Stage 7 — Close the host, buffering and observability contracts

Measure sustained payload and trace rates separately from instruction execution. Derive queue depth from worst-case backlog over intervals, not average throughput. A useful form is depth at least the maximum of arrivals minus service over the specified burst/stall window, plus implementation margin. No finite FIFO fixes a sustained arrival rate above service.

State what happens on TX underflow, RX overflow, trace loss, malformed host frames and host disappearance. Some protocols can pause at legal boundaries; others must abort or report loss. Trace collection must not change protocol timing. Exercise atomic configuration/start and simultaneous two-engine events.

**Exit:** Published host-stall tolerance and data-rate limits, deterministic failure behavior, and no silent corruption within the supported envelope.

### Stage 8 — Optimize the implementation with controlled experiments

Use routed critical paths to decide whether to simplify decode, narrow timers, change state encoding, place memory differently, add local registers or share logic. A feature must justify its area, delay and verification cost. Run equivalence or the appropriate semantic checks after each transformation; preserve timestamped pin behavior.

Use the actual flow's synthesis output, not only a convenient standalone synthesis. Review synchronizer preservation, high-fanout nets, clock-tree overhead, macro connections, setup and hold, congestion, and constraints. Custom constraints must cover clocks and I/O completely; they do not characterize the external shuttle path. [Tiny Tapeout constraint guidance](https://tinytapeout.com/faq/).

**Exit:** A physical implementation meeting its declared frequency and relevant flow checks, with measured margin and a configuration that can be reproduced. Unexplained violations or broad false-path exceptions are not acceptable closure.

### Stage 9 — Freeze hardware and test real generality

Tag the RTL/ISA version and record hashes of programs, constraints and tools. Have an independent reviewer select the held-out task. Implement it using only the documented programming interface. Include an impossible or unsupported configuration and show a useful diagnostic or a documented operating-limit explanation.

**Exit:** A transparent generality report, including failures. If hardware changes, restart the freeze claim and retest affected guarantees. Do not label an ordinary preplanned fourth demo “unseen.”

### Stage 10 — Demonstrate the useful surprise

Build the response-boundary experiment described earlier. Start with deterministic modeled peers, then reproduce it with a real controller or device on an FPGA prototype if available. Store raw captures, programs, clock conditions, target identity, wiring and run instructions. Sweep a meaningful boundary and explain the observed transition; do not infer a physical device's behavior from simulation alone.

Add one ambitious protocol extension only if it improves the entry without weakening closure or the core evidence. Drop it when it consumes disproportionate effort or requires a large protocol-specific bypass around the programmable architecture.

**Exit:** A concise, repeatable demonstration with raw evidence and accurately labeled simulation, FPGA and future-silicon status.

### Stage 11 — Validate the exact submission and package the argument

Run the required flow/precheck on the frozen submission. Include gate-level testing, and timing-annotated checks where supported, especially reset, macro access, output enables and critical protocol paths. Tie every report to the exact source, program and constraint versions. FPGA success supports functional confidence but does not validate ASIC pad timing or the memory power grid.

Have a fresh reviewer reproduce the basic demo and interpret the limits from the repository. The front page should answer: what can this chip do, why is it programmable, what is distinctive, how was it verified, and how can I reproduce it? Show a compact capability table, architecture diagram, one strong experiment, architecture comparisons, verification evidence, physical results, and remaining limitations. Include attribution and an accurate account of AI assistance.

**Exit:** A reviewable public-ready repository and evidence bundle, with no gap between the advertised design and the built artifacts. Publishing/submitting is a later action, not part of this planning deliverable.

## 7. How your classes contribute

| Course material consulted | Direct application | Deliverable |
|---|---|---|
| EE457 FIFO teaching notes: Occupancy; M2 pointers; single/two-clock FIFOs; performance and sizing | Accepted operations, conservation, burst absorption and host-service gaps | FIFO properties, maximum backlog calculation and overflow tests |
| EE457 state-machine notes, sections 2, 5, 7, 8 and 11 | Edge semantics, counter boundaries, latency versus cycle count, validity | Instruction cycle tables, terminal-count tests, fetch-valid rules |
| EE457 Verilog/verification notes, sections 5, 6, 8 and 9 | Registered outputs, physical memory timing and explicit invariants | Pin/OE semantics, memory wrapper and directed tests |
| EE477 Sequential MOS Logic, slides 47–49 and 68–69 | Setup, hold, metastability and sampling limits | Crossing review, timing budget and separate setup/hold acceptance |
| EE477 Memory Architecture Review Part 2, slides 12–15 and 60–62 | Memory geometry, banking and contention | Macro choice and deterministic access comparison |
| EE477 Interconnect Modeling, slides 20–24 | Wire delay, distributed RC and fanout | Explanation of post-route bottlenecks and physically informed partitioning |

Important implications: a smaller state machine can still take longer in seconds; reducing clock frequency does not generally repair hold failures; more memory ports have real physical costs; and a shared datapath can lose its apparent savings to routing. Use course ideas to explain decisions, while actual library models and flow reports determine acceptance. Keep private teaching materials out of the public submission; write our own derivations and project explanations.

## 8. Working discipline and scope control

Maintain three separable workstreams: architecture/toolchain, independent verification, and physical integration/measurement. They can run in parallel with a team or sequentially for one person. Interface specifications and evidence are the handoff, not informal assumptions.

The proposed starting stack is the template-supported Verilog/SystemVerilog subset, Python for the assembler/model/host tools, cocotb with Icarus or Verilator for simulation, Yosys/SymbiYosys for selected proofs, and the pinned official Tiny Tapeout/LibreLane flow. Confirm compatibility on the Stage 2 slice. Hardcaml is a reasonable alternative if the team already knows it; adopting a new language solely because the organizer uses it would add learning cost without establishing an advantage.

Use AI for candidate generation, test stimulus, code review, counterexample explanation and documentation drafts. Ground protocol requirements in primary documents. Keep reference models and monitors independently derived; two generated files agreeing with each other is weak evidence. Accept changes through executable checks and measured tradeoffs. Record substantive AI contributions for the write-up.

Store implementation under conventional areas such as rtl, model, tools, programs, verification, physical, host, and evidence. Keep the evidence directory machine-generated where possible, with a manifest connecting reports and captures to versions. Preserve architecture decision records and minimized bugs.

When resources tighten, cut broad protocol count, a large analyzer, elaborate scheduling, and a high-level language before sacrificing reset correctness, core protocol coverage, memory integration, timing closure, or independent verification. Favor a complete, well-explained extension over several partial ones.

The first implementation commitment should be the memory-integrated programmable slice and the architecture comparison. They test the largest assumptions cheaply and give every later design discussion real numbers.

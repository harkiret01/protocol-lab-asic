# Independent review gates

The review lead challenges the design and checks evidence. Implementation authors do not approve their own work. A successful tool invocation, a test count, or a convincing explanation is not sufficient evidence by itself.

The aim is the best defensible circuit for the chosen workload and physical constraints. There is no basis for claiming the globally best circuit or a guaranteed competition win.

## Specialist onboarding

Each workstream records a short learning note before its first major decision. The note contains:

1. At least two relevant primary research sources and one existing implementation or official engineering reference, with exact sections inspected.
2. Which mechanism is useful here, which assumption may fail, and what is deliberately not being copied.
3. One concrete design decision or checker derived from each adopted lesson.
4. A falsification experiment that could make the team reject that choice.
5. Source/license attribution for any reused material. Reviewing a project does not imply permission to strip its attribution.

This is source-grounded onboarding, not model-weight training. The research notes must distinguish full-text inspection from abstract-only selection, and measured results from expectations.

Suggested assignments:

| Workstream | Initial sources | Required output |
|---|---|---|
| Architecture and RTL | Ip/Edwards cycle timers; PRET or FlexPRET; RP2040 PIO manual | Cycle contract, minimal implementation, architecture alternatives and explicit failure behavior |
| Toolchain and host | Timed C; ILA; PIO/PRU programming interfaces | Assembler/disassembler, independent interpreter, load/readback/run path, bounded timing analysis |
| Verification | ILA; RFuzz or TheHuzz; Mutation Analysis with Coverage Discounting; protocol standards | Independent wire monitors, semantic comparison, corner cases, scoped proofs and mutation evidence |
| Physical implementation | OpenROAD; OpenRAM; Ginosar synchronizers; official CMOS5L SRAM example | Pinned flow, clock/crossing inventory, macro integration, post-route and sign-off evidence |
| Review | Primary rules; cycle-timer and mutation papers; public competitor descriptions | Findings, challenges, re-tests and claim/evidence audit |

## Evidence rules

Every report names source commit or source-tree hash, program hash, tool versions, configuration/constraint hash, exact command, seed when relevant, exit code, and result location. A changed RTL file invalidates affected results until re-run. Reports from the template do not validate the implemented chip.

Use these statuses: NOT STARTED, IN PROGRESS, PASS, FAIL, or BLOCKED. A blocked external service is a blocker, not a pass. A partial pass states its scope. Historical reports remain useful but must not masquerade as current sign-off.

Evidence levels must remain separate: model, RTL simulation, bounded formal check, inductive proof, gate-level simulation, timing-annotated simulation, physical-flow checks, FPGA measurement, and fabricated-silicon measurement. No level silently substitutes for another.

## Gates

### R0 — Contract and research

Required: specialist notes; project-specific requirements; pin/clock/reset allocation; protocol feature/role/rate matrix; initial instruction and host bandwidth budget; precise meaning of timing promises.

Pass only if every advertised feature maps to a test or physical acceptance condition. Rates are targets until measured. A protocol name must identify its supported subset. Hold criteria, synchronizer assumptions, external electrical requirements, and unobservable out-of-envelope behavior must be stated.

Challenge: Which attractive feature or paper mechanism did the team reject, and on what evidence or cost argument?

### R1 — Executable semantics

Required: an independent instruction model and a written clock-edge contract. Define reset/start/stop/load sequencing; legal/illegal opcodes; PC bounds; instruction-memory latency; branch timing; zero/one/max counters; same-cycle priority; pending-event cancellation; FIFO accepted operations; output value and direction; pin ownership; open-drain behavior; timer wrapping and maximum scheduling horizon.

Pass only when directed tests cover the boundaries and the model can produce timestamped pin/OE observations. A fixed final register value is not an adequate oracle. A wait that imposes a minimum duration is not an upper-bound guarantee.

Challenge: Show the behavior when an input event occurs on the timeout cycle, and when halt/reset coincides with a scheduled output.

### R2 — Programmable vertical slice

Required: host load, readback or integrity verification, execution from writable storage, an observable waveform, halt/reset, and reload. Storage uses the actual selected interface; if SRAM is selected, the macro's synchronous latency and initialization behavior are represented. If a flop store is retained, its physical cost must be measured and the decision recorded.

Pass only when uninitialized storage cannot execute after reset, malformed or interrupted host loads cannot silently become valid programs, all outputs have defined reset behavior, and the slice has reproducible simulation and an initial physical-flow result.

Challenge: Kill host service mid-load, reset mid-waveform, restart, and show that stale instructions or pending events cannot drive pins.

### R3 — Architecture decision

Required: a comparison of the proposed architecture with simpler alternatives using common programs, useful capacity, clocks/constraints and buffering assumptions. Report worst-case reaction time, program bytes, sustainable payload/trace rate, queue limits, mapped area and physical timing. Route plausible leaders before asserting a physical winner.

Pass only when the chosen engine count, instruction width, memory organization and timing hardware have explicit reasons. Where an alternative is rejected analytically instead of implemented, mark that evidence level and state the analysis. Do not manufacture comparative measurements.

Challenge: Can the chosen advantage disappear after instruction fetch, host framing, synchronization, output-register and routing costs are included?

### R4 — Protocol correctness and operating envelope

Required: UART TX/RX, SPI modes 0–3, and the stated I2C subset implemented as loaded programs, with independent peers/monitors derived from standards or target datasheets. Cover first/last bits, all relevant data values, repeated transfers, boundary phases, CS interruption, ACK/NACK, repeated START, stretching, timeout, reset and recovery as applicable.

Pass only within published rate, phase, pulse-width, host-service and electrical assumptions. For externally clocked buses, clock/data/CS synchronization is reviewed as a relationship, not three independent signals. I2C arbitration, filtering or other omitted features are stated explicitly.

Challenge: Hold one protocol's stimuli constant while unrelated host, engine and trace activity changes. Its promised trace or timing envelope must remain valid.

### R5 — Verification strength

Required: timestamped model/RTL comparisons; reproducible structured random tests; scoped formal invariants; reachable triggers and assumptions; deliberate RTL defects with checker responses. Important defect classes include timer off-by-one, incorrect sampling edge, ignored stretching, FIFO flag/count error, wrong OE behavior, invalid fetch, and stale action after halt/reset.

Pass only when each critical checker demonstrates sensitivity to an appropriate wrong implementation. A mutant's compilation failure is not functional detection. Surviving, equivalent and unreachable mutants are classified; no universal correctness claim follows from a mutation percentage. Keep additional reviewer-selected cases outside the tuning corpus.

Challenge: Give a correct-looking test that used to pass a wrong design, and show the independent observation that now distinguishes it.

### R6 — Physical implementation

Required: actual competition flow/precheck for the chosen revision; reproducible clock and I/O constraints; separate setup/hold results; reviewed synchronizer implementation and reset release; macro LEF/GDS/model consistency and power connectivity when applicable; routing/congestion/clock-tree results; gate-level protocol and reset checks. Any timing-annotated test states the included corners and limitations.

Pass only with the required flow checks passing and no unexplained timing exceptions or known critical violations. A custom SDC must completely replace necessary default constraints, not accidentally omit them. FPGA success does not establish ASIC macro power or pad timing. Internal digital proofs do not prove analog metastability resolution.

Challenge: Show the worst path, explain why it matters to an actual workload, and identify the margin between the demonstrated workload and the design limit.

### R7 — Frozen-hardware generality and useful demonstration

Required: tagged RTL/ISA, an independent reviewer-selected protocol or substantial variation withheld from its implementation specialists until freeze, and software-only implementation with measured footprint/limits. Record the actual selection/disclosure chronology. Selection may occur before freeze if the contract remains withheld; do not describe that as selection after freeze. The project uses this refinement of the initial gate, and its coordinator knew the private contract. Include an unsupported configuration with a truthful limiting-resource explanation. If RTL changes, reset the freeze claim.

Pass only when the new workload uses the advertised interface and no hidden protocol-specific bypass. Capture/fault experiments must separate simulated peers from measured devices. Trace overflow must create an explicit discontinuity rather than an apparently complete waveform.

Challenge: Reproduce the demonstration from the repository with only documented wiring, program, configuration and commands.

### R8 — Submission-ready release

Required: repository with preserved licenses, usable documentation/toolchain/examples, tests, current passing physical evidence, source-to-artifact manifest, known limitations and AI-assistance account. Confirm required artifacts exist and are downloadable from the intended repository. Review the exact release revision after final edits.

Pass only when no open critical or high-severity finding invalidates advertised functionality, timing or required submission checks. Public README claims must point to evidence of the corresponding level. Competition selection and fabricated-silicon behavior are not claims this gate can establish.

## Findings and re-review

Findings have an ID, severity, affected revision, reproducible trigger, expected/observed result, owner, requested evidence and status. Critical findings block correctness or physical submission; high findings invalidate an advertised capability; medium findings weaken reproducibility, diagnostics or a bounded feature; low findings improve clarity.

The author fixes and supplies evidence. The reviewer reruns or inspects that evidence and closes the finding with a reason. A reviewer does not implement a disputed fix and then approve it without another reviewer. Broad claims are reduced when the available evidence is narrower.

## Review sources

- [Jane Street competition rules and FAQ](https://blog.janestreet.com/protocol-emulator-asic-competition/): reprogrammability, submissions and judging.
- [Ip and Edwards, EUC 2006](https://www.cs.columbia.edu/~sedwards/papers/ip2006processor.pdf), timer semantics: waiting until a minimum time does not prove an upper bound.
- [Lisherness, Lesperance and Cheng, DATE 2013](https://past.date-conference.com/proceedings-archive/2013/PDFFILES/IP1_02.PDF), coverage discounting: exercise and error detection are different.
- [Public table-driven protocol-emulator project](https://github.com/mrnathanhumphrey-droid/protocol-emulator-asic): useful competing claims in timing analysis and evidence packaging; not independently reproduced by this review.

These sources inform the gates. They do not validate our implementation.

# Implementation review: first programmable engine and host

Review scope: pl_engine.v, pl_fifo.v, pl_host.v, pl_store.v, project.v, architecture/host contracts, current directed benches, instruction model and timing checker. This review preceded the agreed last-slot atomicity correction. Later fixes must be re-reviewed; a finding is not closed merely because its author reports a change.

Inspected RTL SHA-256 values:

| File | SHA-256 |
|---|---|
| pl_engine.v | ad76e650b7af7664b07810a79df921052ea173bc4e2dda42c6937f2acb902488 |
| pl_fifo.v | d436b516ce8e3a370917fc9d0feab23643c2633bca21b0f106866f8843147773 |
| pl_host.v | 69ad70cdc749c36bcf328c10bc70d84c8d9b79e1cdf53e412585eac1d64ccd1b |
| pl_store.v | 968cb15bc3a7dfa087c94b1ff8c52fb0d500de1262578f2fdf6c13253815ef0e |
| project.v | 078888dcbda2ca5c2a3ffc4311ed6d7694ed8e2115fa70f1821f34bb5dba7e76 |

## Outcome

The design has a concrete implementation and useful directed evidence. The current implementation is not approved as complete or tapeout-ready. Two high-severity correctness findings must be closed before the first implementation checkpoint is represented as qualified. Physical sign-off, independent model/RTL differential evidence, formal results, mutation evidence and held-out generality remain separate open gates.

The second byte loop counter Y has a reasonable workload-driven justification: the toolchain reported that nested I2C work otherwise exceeded the 64-word store, while the architecture agent measured a generic synthesis increase from 3,396 to 3,538 cells and 192 to 200 flip-flops. This supports retaining Y for evaluation. It is not an IHP area result or proof that the complete two-engine architecture is optimal.

## REV-007 — HIGH: timing checker accepts an image larger than hardware capacity

Affected behavior: the original timing checker accepted a 65-word image with address width six and reported bounded execution. The physical store contains 64 words; RTL cannot execute the reported path.

Reproduction inspected by reviewer:

    analyze([0xf0000000] * 64 + [0], aw=6)["status"]

Observed result: bounded_under_assumptions. Expected result: error identifying the image's capacity violation. Text assembly checks alone do not close this hole because the checker also accepts hex images and direct API input.

Required fix: validate image length and supported address-width range at the checker boundary; apply compatible validation to assembler, decoder and model. Add oversized-image and invalid-width regressions.

Owner: toolchain specialist. Status: FIX REPORTED, RE-REVIEW REQUIRED. The specialist reports capacity and width validation plus regressions now pass. This review has not yet rerun that revised evidence.

## REV-008 — HIGH: last physical instruction has inconsistent partial retirement

Affected behavior: the original engine executes a valid nonterminal instruction at PC63, then calls advance, which faults on the overflowing PC. PINS can update internal output value but the later fault clears OE on the same edge; PUSH/PULL can still transfer a FIFO byte because their acceptance signals are combinational. The fault overwrites the output/data trace event. The model originally appended both an output event and a fault for the same edge, unlike the RTL.

Reviewer reproduction in the original model: begin at PC63 with PINS. It records kind1/OE1 followed by kind15/OE0 at the same cycle. RTL exposes only the fault event and released OE. This makes the reference trace misleading and leaves instruction retirement insufficiently specified.

Agreed correction with integration lead: at the physical final PC, only HALT or a taken JMP can execute. Every other instruction, including WAIT, DELAY, STAGE, COMMIT, PUSH and PULL, faults before any architectural or external effect. A conditional JMP that would fall through faults before decrementing X/Y. A taken branch to an unloaded destination may retire, then faults on the later invalid fetch.

Required RTL detail: the same execution-eligibility condition must gate tx_pop_o and rx_push_o. A sequential precheck alone cannot suppress FIFO transfers sampled on that edge. Reset and STOP retain their higher priorities.

Required tests: final-slot PINS, OUT, PUSH, PULL, STAGE, COMMIT with existing stage, WAIT, DELAY, conditional JMP fallthrough, taken JMP and HALT. Assert FIFO contents/counts, output/OE, event kind/count and timing. Update independent model, bounded analyzer, written semantics and tests together. No partial-retirement exception should remain implicit.

Owner: architecture specialist, independently checked by verification/toolchain. Status: OPEN; correction agreed but not yet reviewed here.

## REV-009 — MEDIUM: reference model exposed unobservable intermediate events

The original model's drive method appended an event before its caller could fault at the same edge. Its event list therefore differed from the RTL even when the final last_event matched. The toolchain specialist reports coalescing to one final observable event per edge. REV-008's stricter retirement policy must additionally prevent intermediate state/FIFO effects, rather than only hide them from the event list.

Required evidence: compare complete timestamped event streams, pin/OE states and accepted FIFO operations between model and RTL, including faults and reset. A model-only regression is necessary but does not establish differential equivalence.

Owner: toolchain and verification. Status: FIX REPORTED, RE-REVIEW REQUIRED.

## Host and trace inspection

No confirmed host FIFO or trace-snapshot corruption was found in this code inspection. The delayed host command pulses appear safe under the documented serial timing contract: frames are separated by many core clocks; TX can only be added by the host, RX can only be removed by the host, and acceptance checks are conservative. This is not a proof for arbitrary internally injected back-to-back command_valid pulses outside that interface contract.

The trace FIFO accepts the previous cycle's registered engine event together with the corresponding post-event pin/OE state. Ordinary engine events are separated sufficiently for that state to remain available. A full FIFO rejects a simultaneous incoming event even if the host pops; the sticky overflow flag records the loss. The next accepted event can carry the earlier-loss indication. Low-half reads latch a per-engine snapshot, so subsequent high-half reads should remain stable even while the FIFO changes.

These conclusions require targeted system tests before R4/R5 passes:

- Pop low trace half, alter/drain/refill the live queue, then read the high half repeatedly. Verify the timestamp and event fields still belong to the same snapshot.
- Fill trace, drop events, drain space, generate a new event, and verify sticky status plus the first later accepted record's loss flag. Exercise full-plus-pop semantics explicitly.
- Verify event time, pin value, OE and event data together, including HALT/fault and open-drain release. Trace is bounded event capture, not complete continuous logic analysis; STOP currently emits no event.
- Test invalid engine/opcode, truncated/extended frames, partial reload, and busy commands for unintended side effects.
- Sweep host SPI transition phase and required setup/hold boundaries. The existing bench uses a fixed phase and does not establish coherent sampling across all permitted phases.
- Exercise concurrent engine activity while reading instructions from the stopped peer and draining host queues.

Owners: verification specialist for tests; integration lead for top-level fixes. Status: OPEN EVIDENCE REQUEST, not a demonstrated RTL defect.

## Other required evidence before expanding claims

1. Anchor validity: test half-range expiration and a complete subsequent counter revolution. The sticky-expiration implementation is promising; current directed wrap tests exercise a live deadline crossing zero, which is a different property.
2. Exact collision edges: reset/STOP on a scheduled commit's due edge; WAIT match and PULL arrival exactly at timeout; min/max intervals and invalid instruction fields.
3. Formal and mutation evidence: source files or scripts alone do not count as completed proofs or demonstrated checker sensitivity. Record commands, assumptions, status, detected defects and exact source hashes.
4. Physical evidence: generic synthesis is useful implementation feedback but does not establish IHP mapped area, routed frequency, hold closure, output pad timing or passing precheck. Preserve that distinction in README and status reports.
5. Architecture alternatives: one-/two-engine measurements and the analytically described shared alternative must retain distinct evidence labels. No shared-engine PPA result exists merely because a design estimate does.

The reviewer will next examine the corrected last-slot behavior and its independent regression evidence, then the trace/sampling system cases and exact-revision physical results. No gate is passed on the basis of promised future tests.

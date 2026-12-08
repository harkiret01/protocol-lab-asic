# Initial review

Reviewed starting checkout: Tiny Tapeout template commit 3b87b05b738e62103995470f655c4d218d6407fb. The repository had no protocol-emulator implementation when inspected. Subsequent agent edits require a new implementation review.

## Observed state

- Project metadata was empty, tile allocation was 1x1, and the top module was tt_um_example.
- The top module implemented the template's combinational addition example with bidirectional output enables disabled.
- The template includes GDS, test, documentation and FPGA workflow files. Their presence is infrastructure, not evidence that our design passed them.
- The planning documents contain an 18-paper annotated set and a staged project plan, with explicit distinction between proposals and measured results.

## Gate status

| Gate | Status | Reason |
|---|---|---|
| R0 Contract and research | IN PROGRESS | Research and plan exist; workstream notes, concrete interfaces and measurable feature matrix still needed. |
| R1 Executable semantics | NOT STARTED | No implementation-specific model/ISA or cycle contract inspected. |
| R2 Programmable slice | NOT STARTED | No writable program execution, loader or reset/reload evidence. |
| R3 Architecture decision | NOT STARTED | No common-workload measured alternatives. |
| R4 Protocol correctness | NOT STARTED | Template arithmetic is not protocol firmware. |
| R5 Verification strength | NOT STARTED | No project-specific independent oracles/proofs/mutation evidence. |
| R6 Physical implementation | NOT STARTED | No project-specific flow/precheck result inspected. |
| R7 Generality/demo | NOT STARTED | No frozen hardware baseline. |
| R8 Release | NOT STARTED | Implementation and evidence bundle remain to be built. |

## Initial challenges to the team

**REV-001 — Scope and first measurable result.** Do not expand the ISA or protocol list ahead of the programmable memory-integrated slice. Deliver load, verified program validity, fetch, waveform, halt/reset and reload with actual memory timing. Owner: architecture/toolchain and physical specialists. Status: OPEN.

**REV-002 — Timing semantics.** Write the complete simultaneous-event contract before independent model and RTL diverge. Include zero/one counts, branch costs, deadline wrap, event-at-timeout, pending-action cancellation and FIFO boundary behavior. Owner: architecture specialist, challenged by verification. Status: OPEN.

**REV-003 — Early bandwidth feasibility.** Account for management-link framing and trace-record width while choosing engine count and sustained rates. An unlimited host or capture sink can make a simulated architecture appear stronger than it is. Owner: toolchain/host and architecture. Status: OPEN.

**REV-004 — Correlated sampling.** Sampled SPI must preserve clock/data/CS relationships despite independent synchronization delay. Supply setup/hold, pulse-width and oversampling assumptions with phase-boundary tests. Owner: physical and verification specialists. Status: OPEN.

**REV-005 — Independent correctness evidence.** The instruction model and RTL can agree on the same wrong semantics. Derive protocol monitors separately and seed faults that those monitors must detect. Owner: verification specialist. Status: OPEN.

**REV-006 — Claims and attribution.** Multiple engines, timing analysis, fault injection and formal methods appear in public projects already. Do not claim novelty from those features alone. Preserve reused-source licenses and label external results as claims until reproduced. Owner: integration and documentation. Status: OPEN.

## Review outcome

The project plan is a reasonable hypothesis and has appropriate limitations. Implementation is not yet complete or qualified. No circuit, performance target, protocol or tapeout result is approved by this initial review. The next review should inspect the concrete cycle/interface contract and the earliest programmable slice, not another expanded feature list.

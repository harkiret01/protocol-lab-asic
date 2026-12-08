# Independent correction review

Base commit: f5a5b6249781306bea6c51548c7d5979336f6b96, with additional working-tree files. Exact inspected hashes and reproduced result counts are in [RECHECK_EVIDENCE.json](RECHECK_EVIDENCE.json). A later changed source requires relevant rechecks; the commit identifier alone does not cover the uncommitted additions.

## Closed findings

**REV-007: CLOSED for the inspected timing checker.** The reviewer repeated the original 65-word/6-bit-address counterexample; it now reports an input capacity error. Address-width validation is shared by assembly, decoding and the model. The toolchain regression suite was independently rerun: 17 tests passed. The checker remains bounded internal-cycle analysis under explicit service assumptions, not a protocol or pad-timing certificate.

**REV-008: CLOSED for the inspected engine.** A common execution-eligibility guard allows only HALT or a taken JMP in the last physical word. The sequential decoder checks it before instruction effects; both combinational FIFO acceptance signals include the same guard. The reviewer reran the expanded core suite: 50 cases, 229 checks passed, including final-slot effects and exact STOP/reset cancellation. A direct model reproduction now faults with unchanged pins/OE and one fault event.

**REV-009: CLOSED for the inspected model and finite comparison corpus.** The model uses the agreed pre-execution boundary rule and retains at most one observable event per edge. The reviewer audited the generic RTL stimulus adapter and reran the complete differential corpus: 60 cases, 29,240 compared cycles passed. The adapter does not interpret instructions. It samples FIFO acceptances before the edge and architectural pins, enables, status and event fields afterward; the Python model supplies the expected behavior. Data fields on inactive events are deliberately not compared. This closes the demonstrated mismatch, not all possible equivalence questions.

## Additional reproduced evidence

The reviewer reran the top-level suite: 244 checks passed. Its added cases cover trace snapshot consistency while new records arrive, record value/OE fields, first accepted post-loss indication, invalid commands/engines, and sampled SPI phases. This supports the inspected host/trace behavior within its digital contract; no analog metastability or external pad guarantee follows.

Reproduction commands from repository root:

    python tools/test_toolchain.py
    python verification/run.py --suite core --build-dir build/reviewer-core
    python verification/run.py --suite top --build-dir build/reviewer-top
    python tools/differential.py --build-dir build/reviewer-differential

The differential cycle count includes idle cycles. The seeded corpus has 24 seeds plus directed and protocol cases; it is a finite experiment, not a coverage-completeness metric. The suite supplies pins already synchronized at the engine boundary. Host/crossing behavior is tested separately at the top level.

## Timing, host and formal audit

The timing checker explicitly explores unknown pin/data branches, requires input/FIFO service bounds, rejects late scheduled actions and expired anchors, and marks exploration exhaustion unproven. Its interval arithmetic may reject feasible correlated paths conservatively. The provided assumptions are not automatically established by the checker; an advertised timing result must retain them. The accepted claim is bounded internal execution under assumptions.

The host codec's pipelined replies, two-half stable trace snapshot and readback-verified load sequence match the written interface. The default simple request helper uses two frames, so throughput calculations must distinguish commands from frames; one trace retrieval through that helper uses four frames. The docs now state this. The bus assumes a single host owner. Arbitrary transfer-bit corruption is not detected by framing alone; readback is useful but is not a general CRC guarantee.

The revised FIFO formal script removes global zero initialization. The inspected harness constrains reset on the first modeled edge, guards past-state assertions, and tracks an arbitrary selected accepted item for ordering. These are appropriate bounded properties. Only fresh results from the revised command can be credited; the old report still recorded zero initialization and an unfinished depth-eight check when first inspected. Require actual result/depth/step counts and preserve timeout status. No engine, system, CDC or unbounded proof follows from this FIFO harness. A reachable selection-and-pop witness was requested to strengthen the non-vacuity evidence.

The full-wrap timer bench and its source-hashed report were inspected: it increments time continuously through a whole revolution and expects expired-anchor fault 11. The reviewer did not rerun that longer bench in this correction pass; its result remains verification-agent evidence rather than an independently reproduced result here.

## Remaining release gates

- Finish and review the actual physical flow/precheck on the final source and constraints. Generic or mapped synthesis alone does not establish routed setup/hold closure.
- Freeze a sufficiently useful ISA only after an autonomous receive-dependent response is demonstrated. The current receive/output register separation limits that workload unless software can transfer or transform received data; any added generic primitive needs a real code-size/latency benefit and incremental implementation cost.
- Preserve an independently selected post-freeze workload. A proposed or preplanned example does not establish held-out generality.
- Publish only current proof/mutation/test evidence at its actual scope, including failures and limitations. Mutation detection remains a finite selected-fault experiment.
- Commit the reviewed sources and evidence, then ensure release claims correspond to that exact revision. The working-tree additions reviewed here are not yet covered merely by the base commit.

The implemented digital core and host have passed the reproduced checks above, and the three demonstrated correctness findings are closed at their stated scope. This is progress toward a qualified submission, not approval of the complete project or a claim about fabricated silicon.

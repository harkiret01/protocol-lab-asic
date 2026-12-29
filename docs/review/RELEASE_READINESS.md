# Independent release-readiness inventory

This is a pre-release review of the working tree based on commit
`1c92a53dd64224832b5510eb18f89669f4d94563`, including the current documentation
edits. It is not approval of a final release revision. The six hardware sources
remain subject to the `rtl-freeze-1` identity checks; physical configuration and
audit changes require their own exact source/artifact records.

**Conclusion:** the documented bounded digital behavior has independent
functional acceptance. No unresolved critical or high nonphysical correctness
finding was identified in this review. The design is not submission-ready:
physical qualification and release packaging remain open. A configured action,
a synthetic audit smoke test, or a failed routed candidate cannot close them.

## Status update, 2026-12-26 (not part of the original review)

This section records results produced after the review above. The original
review text and its R0–R8 table are kept unchanged below as written.

- **R6, physical:** the official Tiny Tapeout flow now passes on this
  repository. [Run `50982884270`](https://github.com/harkiret01/protocol-lab-asic/actions/runs/50982884270)
  built `main` at `3667a58` with LibreLane `3.1.0.dev8`. GDS, precheck and the
  gate-level tests (5 of 5) passed, and the log reports routing DRC and LVS
  clear and no setup or hold violations in any corner.
  [Replay run `51954528097`](https://github.com/harkiret01/protocol-lab-asic/actions/runs/51954528097)
  passed 6 of 6 gate-level tests on the same netlist, including the two-engine
  I2C controller/device test.
  [Run `51956474663`](https://github.com/harkiret01/protocol-lab-asic/actions/runs/51956474663)
  found VPWR and VGND connected on the final database, apart from the 34 known
  SRAM-gap markers on VPWR. Exact slack, area and electrical figures are in
  [the write-up](../submission/WRITEUP.md#physical-design-status).
- **Still open under R6:** the build disables `RUN_IRDROP_REPORT`, so there is
  no quantitative voltage-drop analysis. The final-ODB synchronizer audit has
  not been rerun on this layout. Hold margin is about +0.07 ns, so any hardware
  change, including the approved Core steps, needs a fresh passing build.
- **Still open under R8:** a source-to-artifact manifest and a review of the
  exact final revision, which changes if Core lands under `rtl-freeze-2`; the
  owner's AI-use statement in the write-up; and submission. The repository is
  public.
- **R7:** the frozen-hardware challenge still applies to `rtl-freeze-1`. It has
  to be rerun if the hardware changes.

## Final hardware candidate

The proposed `rtl-freeze-2` includes L1 (early fetch) and the Shifter (USB and
Ethernet send) from `c106649`. L1 (early fetch) ran the external-pin benchmark
in 35 clocks versus 67 with both options off. The Shifter (USB and Ethernet send)
decoded a low-speed USB DATA0 packet at 675 ns per bit and a minimum 10BASE-T
frame with 50 ns half-cells in RTL simulation. The USB rate is 1.23% slow against
±1.5%. Demo board clock accuracy is unconfirmed. Both examples send only.
Ethernet requires an external line driver and transformer. Nothing has been
measured on silicon. [Verification and physical scope](../submission/WRITEUP.md)

| Gate | Final candidate status |
|---|---|
| Engine formal | Archived run `52402463937` passed 14 engine and three two-lane properties by induction on matching engine and top sources. The harness rejected 19 engine mutants. The scope is the stated digital properties at 256-word capacity, with reset and modeled memory. Clean final-commit assurance and independent gate review are **PENDING**. [Shifter proof report](../../evidence/functional/formal-engine/report-shifter.json) |
| Held-out regression | 777 of 777 cases pass in whole-chip RTL simulation with both options off and with the Shifter (USB and Ethernet send) on. Every recorded pin change, request edge and final status matches the archived `rtl-freeze-1` trace. With L1 (early fetch) on, 768 replies miss the exact 80-clock grid by one clock and the nine timeout cases pass, so the program runs with L1 off. The regression requires the first two modes and reports the third. [Report](../../evidence/functional/heldout-candidate/report.json), [compatibility](../examples.md#compatibility-with-l1-early-fetch) |
| RTL and docs | Tests, docs and assurance passed on `b50dedf`, including the two-engine I2C test with L1 (early fetch) on in both engines. Final-commit CI is **PENDING**. |
| Physical | [Public GDS run `52413754861`](https://github.com/harkiret01/protocol-lab-asic/actions/runs/52413754861) on `c106649` passed layout, precheck (10 of 10) and gate-level tests (12 of 12). Setup slack is +6.562 ns and hold slack +0.094 ns, with 0 timing, slew, capacitance, routing DRC, antenna or LVS violations. [Power connectivity `52437859108`](https://github.com/harkiret01/protocol-lab-asic/actions/runs/52437859108) passed with only the 34 known SRAM-gap markers. The [synchronizer audit `52435562501`](https://github.com/harkiret01/protocol-lab-asic/actions/runs/52435562501) found all 12 chains intact. Quantitative voltage drop is still not analyzed because the build disables `RUN_IRDROP_REPORT`. |
| Provenance and release | [Manifest](../../evidence/release/gds-52413754861.json) recorded: hardware-input hashes, final GDS/LEF/netlist/DEF hashes and check results. It could not read the OpenROAD and KLayout versions from their step logs, so it marks them PENDING. Both come from the pinned LibreLane image. Independent review of the exact revision, owner AI-use confirmation and submission are **PENDING**. |

Generate the manifest from the downloaded GDS artifacts without starting a new
build. Use the public run metadata to resolve its commit, or supply saved
GitHub run JSON with `--run-metadata`.

```sh
python physical/source_artifact_manifest.py --commit HEAD --run 52413754861 \
  --artifacts path/to/downloaded-artifacts --output build/release-manifest.json
```

The manifest tool was exercised on saved run `51151931168` at `4c0c592`. It
verified eight archived source files against Git and hashed the four requested
outputs. It rejected a request to pair the same run with `c106649`, which
changed `src/config.json`, `src/pl_engine.v` and `src/project.v`. The offline
trial had no Actions job metadata or power-connectivity report.

## R0–R8 inventory

| Gate | Status | Evidence accepted and limits | Remaining work |
|---|---|---|---|
| R0 — Contract and research | PASS, design-contract scope | Architecture, host, operating envelope and examples state timing, pin ownership, protocol roles, queue limits, external bias and omitted features. Four specialist research notes and the 18-paper bibliography distinguish inspected mechanisms, abstract-only material, adopted/rejected ideas and falsification. Private course content is not redistributed. | Keep stated operating rates conditional on the core-clock/board contract; revise affected claims if physical results require a change. |
| R1 — Executable semantics | PASS, scoped digital evidence | Independent model/RTL traces, literal-instruction boundary tests, strict encodings, final-slot rejection before side effects, FIFO acceptance, cancellation priority and continuous full-counter-wrap test. The core suite runs at both AW6 and AW8. | No universal engine proof is claimed. Any RTL semantic change reopens affected checks and the freeze claim. |
| R2 — Programmable vertical slice | PASS, functional slice and initial-flow-result scope | Host load/readback/invalidate/start/stop/reload, malformed transactions, reset and stale-memory rejection run against the actual pinned SRAM functional model. The selected candidate reached detailed routing and timing analysis, supplying an initial physical result, but that run failed. | Successful physical qualification belongs to R6; the initial-flow result is explicitly not sign-off. |
| R3 — Architecture decision | IN PROGRESS | Matched typical-library mapping compares one 128-word flop-store engine, two 64-word flop-store engines, and two SRAM-backed capacities. Generic per-feature ablations explain Y and MOV/XOR. SRAM capacity/area and independent-lane timing have concrete workload reasons. | Physical timing and routed comparisons of plausible leaders are incomplete. Fixed-slot sharing remains an analytical alternative, not an implemented measured baseline. Do not call the selected implementation the smallest, fastest or physical winner. |
| R4 — Protocol correctness/envelope | PASS, published digital subsets | Independent UART, SPI modes 0–3 and I2C controller peers check wires, timing, ACK/NACK, stretching, repeat START, timeouts and recovery. Whole-top tests separately cover concurrent-lane isolation and host/trace pressure. | No I2C multi-controller arbitration, universal external-rate limit, analog rise-time compliance or arbitrary target-role support. UART service is valid-frame half-duplex within stated gaps. ASIC and board timing stay open under R6. |
| R5 — Verification strength | PASS, stated finite/proof scopes | Differential traces; bounded FIFO payload/order checks without blanket zero initialization; separate control induction; reached formal witness; author-selected mutants; reviewer-selected snapshot and validity defects detected by existing tests. | Finite mutation detection is not completeness. FIFO proofs are not whole-chip or CDC proofs. The service bench is engine/synchronizer/behavioral-store scope, distinct from actual-SRAM whole-top tests. |
| R6 — Physical implementation | IN PROGRESS; candidate/replay failures unresolved | Exact pinned flow, views, mapped experiments, failure logs, geometry diagnosis and static audit reviews exist. Prior synthetic OpenROAD API smoke passed. | Passing corrected power replay, fresh implementation with electrical repairs, setup/hold and constraint review, final DRC/LVS/precheck, actual final-ODB synchronizer audit, representative gate-level tests, and complete provenance are all required. No R6 pass. |
| R7 — Frozen-hardware generality | PASS, one independent bounded challenge | The withheld pulse-width request/UART-transform workload passed 777 whole-chip cases using actual SRAM models and 20 useful instructions, without changing six frozen RTL files or the locked monitor. Raw trace and complete report are archived. The first wall-time failure is preserved. | Selection preceded freeze; implementation specialists received the contract after freeze, while the coordinator already knew it. This is one demonstrated retargeting example, not unlimited protocol programmability. |
| R8 — Submission-ready release | IN PROGRESS | Repository already contains RTL, toolchain, examples, verification write-up, documented limitations, license/attribution, AI account and archived functional evidence. | Required passing physical artifact set, final source-to-artifact manifest, exact final revision review, authorized public availability and submission remain outstanding. No R8 pass. |

Current functional acceptance and its independent rechecks are recorded in
[FUNCTIONAL_ACCEPTANCE.md](FUNCTIONAL_ACCEPTANCE.md). Its report links and
[archived evidence](../../evidence/functional/README.md) are the authority for
individual counts and hashes; this inventory does not claim a new simulation run.
The four mapped comparisons are explicitly synthesis-only in
[ppa_results.md](../../physical/ppa_results.md), with no ABC timing target.
They do not include routed overhead or establish achieved frequency.

## Physical blockers at the time of this review (superseded by the 2026-12-26 update above)

The [diagnostic archive](../../evidence/checkpoint/README.md) records 614 passing
post-fill gate checks without timing annotation. Power replay `49663841457`
passed on both supplies and detected the short and disconnection controls after
the audit clone retained two routed clock classifications. The official
[integrated build](https://github.com/harkiret01/protocol-lab-asic/actions/runs/49664578829)
tests the new wire buffering and the supply audit on a fresh layout. Electrical
limits, final layout connectivity, LVS and Tiny Tapeout precheck still need
results from that layout. The
[controlled capacity comparison](R3_DECISION_REVIEW.md) records the proposed
physical experiment and its decision rule.

The first selected SRAM candidate, run `48033322639`, failed the custom power
audit after routing. Independent geometry analysis explains the 34 reported
Metal4 markers as crossings of conservative LEF obstructions in verified-empty
GDS windows. That diagnosis does not show that the complete power grid passes.
The first fatal VPWR check also prevented that invocation from checking VGND.

The corrected diagnostic replay `48045849920` remains a **FAIL** at this review:
although the bounded rectangle subtraction reported 17 original obstruction
rectangles replaced with 34 pieces, the same 34 markers remained. Negative
controls did not run. Its runtime behavior must be understood and fixed without
widening the certified windows or disabling genuine short/connectivity checks.
The original database and production macro views must remain unchanged.

The candidate also had 74 slew, 8 capacitance and 27 fanout violations. Enabling
post-global-route repair is an implementation change to test, not evidence those
violations disappeared. The 25 ns target and electrical limits remain unchanged.
The next actual route must supply clean or explicitly resolved electrical,
setup/hold and constraint-coverage results. Final KLayout precheck and LVS must
qualify the actual GDS; inherited disabled intermediate checks cannot substitute.

The exact host synchronizer aliases were accepted in source review, with ambiguity
rejection and unchanged 12-chain checks. The new smoke `48045855886` and actual
final-ODB audit still require runtime review. Neither short cell-center distances
nor a topology pass establishes metastability MTBF.

## Required submission artifacts and claims

The [official competition rules and FAQ](https://blog.janestreet.com/protocol-emulator-asic-competition/)
require a public repository, RTL/tests, passing Tiny Tapeout GDS/precheck,
architecture/ISA documentation, software/examples and a verification account.
They permit private development before submission and request an AI-use account.
A video is optional. The page currently states that a final submission form will
be added later; this review does not invent a submission endpoint or claim an entry
has been submitted.

| Artifact | Present now | Release action |
|---|---|---|
| Competition metadata and source manifest | `info.yaml`: 8x4, 40 MHz target, unique top, all six source files, pinout | Confirm against final successful build and generated submission metadata. |
| Architecture, ISA, host and external hardware | `docs/architecture.md`, `docs/host.md`, `docs/info.md`, operating envelope and examples | Preserve explicit timing assumptions, role limits and reset/reload instructions. |
| Toolchain and loaded programs | Assembler/disassembler, model, timing checker, host adapters, generators and examples | Check documented clean-checkout reproduction at release; no hidden workspace dependency may be required. |
| Verification and demonstration | `verification/README.md`, independent review, archived reports/raw challenge trace and trace-derived figures | Keep the failed timeout archive, actual-model distinctions and proof scopes visible. |
| Research, attribution, AI account | Bibliography/decision notes, original plan, Apache-2.0/template attribution, README AI-agent account | Commit the current intended documentation, inspect licensing of any added files, and retain attribution. |
| Passing GDS, precheck, gate-level and physical report set | Missing for the selected final implementation | Produce and retain downloadable exact-run artifacts, including failures useful to provenance. |
| Release source/artifact manifest and accessible repository | Private development repository exists; final successful artifact identity is not available | Bind final source, tool/PDK, constraints, macro views, GDS and evidence hashes; review exact release and publish only with the coordinator's authorization process. |

The current README correctly separates digital functional acceptance from open
physical qualification. Its two 256x32 SRAM stores, 20-instruction challenge,
independent-lane and service claims have supporting evidence at the stated scope.
It does not claim a guaranteed win, physical maximum protocol speed, fabricated
silicon, or globally optimal circuit. No mandatory nonphysical document is
currently missing; final accessibility, source freshness and physical artifacts
remain release obligations rather than reasons to weaken the claims now.

## Order of remaining acceptance work

1. Explain the failed power replay, repair the diagnostic implementation within
   the independent geometry certificate, and demonstrate both supply checks plus
   real-short and disconnection negative controls.
2. Run the corrected selected configuration through the official flow and inspect
   electrical limits, setup/hold, constraints, power, layout and gate-level results.
3. Complete the final-ODB crossing review and compare the final source/artifact
   identities. Treat any actual RTL change as reopening the affected functional
   evidence and R7 freeze statement.
4. Finish the R3 physical comparison or retain its explicitly incomplete status
   and remove any physical-winner assertion. Do not manufacture a comparison.
5. Recheck the exact release tree, downloadable artifact manifest and documented
   reproduction, then complete authorized public release and submission.

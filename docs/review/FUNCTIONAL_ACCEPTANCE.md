# Independent functional acceptance

Decision: **PASS within the documented digital functional scope.** The frozen-hardware challenge passes, the reviewed functional defects are closed, and no new blocking RTL defect was found. This decision does not close physical implementation or submission release. R6 and R8 remain open until the SRAM implementation, timing, power audit, DRC, LVS, gate-level evidence and final artifact review pass.

Hardware: `rtl-freeze-1`, commit `f257ae5a9b53314cdb70f5133f1088a2e6a92021`. All six RTL files used in the held-out run match this tag. The implementation team changed only firmware for the challenge. The adjacent `FUNCTIONAL_ACCEPTANCE_EVIDENCE.json` records the reports and hashes actually audited.

## Held-out result and independent audit

The canonical successful local artifact is **`build/heldout-complete/report.json`**, with `external_pins.csv`, `input.hex`, and compilation/simulation logs beside it. It contains 777 complete cases: every byte at each of the three phases, plus three timeout scenarios at every phase. Compilation and simulation exited successfully. All reported source hashes, the raw trace hash and both previously locked monitor-file hashes match the retained files.

The reviewer did not rerun the complete simulator for this audit. The reviewer replayed the unchanged acceptance checker over all 777 raw cases, then independently decoded the 768 normal responses by sampling UART symbol centers and verifying that every recorded transition lies on the exact 80-clock bit grid. Both analyses found no errors. This second interpretation does not invoke the ISA model or firmware generator.

Measured first-response latency spans **38.24 to 62.88 core clocks** from the final external request falling edge, within the locked 20–128-clock window. Every transformed byte is correct. Timeout traces show a fresh START/running state with cleared fault before their new timeout; the fresh faults occur approximately 408.50 clocks after START for missing-first input, 430.24–430.88 clocks after the last edge for missing-next input, and 466.24–466.88 clocks after the rising edge for stuck-high input. All remain below 512 clocks and satisfy the additional 1,024-clock observation without stale response.

The fresh-transition audit matters because a previous fault remains visible for a few clocks until START is processed. The original monitor checks fault/release at the deadline but does not separately require that the timeout fault first clear and reassert. The reviewer explicitly checked that sequence in every timeout trace, so an old sticky fault cannot explain this positive result. Adding that assertion to a future monitor revision would strengthen its standalone sensitivity; the locked monitor was not changed to obtain this pass.

The program contains **20 useful instruction words**; its generated host-load image is padded to 256 words. The runner reports 256 loaded words accurately. The retained input file uses CRLF and the published hex file uses LF, so their raw byte hashes differ. The reviewer compared all 256 numeric words and found exact identity. Word footprint and loaded image length must not be conflated.

The original attempt at `build/heldout/report.json` remains **FAIL: simulation timeout**, with no successful simulation exit. Its program image, source hashes and runner hash are identical to the successful run. The implementation team reran those same inputs with a 600-second wall timeout. No firmware or monitor revision separates those attempts. Preserve both reports; copying a positive report into another location is archival relocation, not another successful execution.

## Other current evidence inspected

All source/program hashes in these current reports matched the working files at review time:

| Evidence | Observed result | Accepted scope |
|---|---|---|
| Native core at AW6 and AW8 | Each 311 cases / 3,833 checks | Instruction and boundary semantics |
| Native FIFO | 17 checks | Directed queue behavior |
| Protocol wire suite | 1,150 cases / 13,658 checks | Documented UART, SPI and I2C firmware/peer combinations, including autonomous one-request responders |
| Whole top, FF and actual SRAM | Each 614 checks | Host loading, memory validity, capture, management and lane interaction |
| Continuous timer test | 16,777,222 real edges | Expired anchor does not resurrect after counter wrap |
| Model/RTL differential | 88 cases / 131,280 cycles | Finite exact-cycle synchronized-digital-input corpus |
| Repeated UART service | 258 exchanges / 2,718 checks | Engine plus synchronizer and behavioral store; 256 requests on one START, STOP/reset and restart; no FIFO service |
| FIFO bounded formal | 20 edges at depths 1, 3, 4, 8 with reachability witnesses | Data/control assertions under stated initial-reset assumption |
| FIFO induction | PASS at depths 1, 3, 4, 8 | Control/occupancy only; data explicitly held at zero |
| Author-selected mutation set | Ten functional detections | Listed finite defect instances, not exhaustive fault coverage |
| Reviewer-selected mutation set | Three functional detections from two concepts | Live versus latched trace high word; invalidation resurrection in FF and SRAM stores |

The reviewer-selected mutants compiled successfully, failed functional assertions, and had passing unmodified whole-top baselines. The preserved first-run testbench hash differs from the current testbench hash solely because of CRLF-to-LF conversion; reconstructing the former line endings reproduces that historical hash exactly. This supports the recorded claim that the tests were not tuned after disclosure. The live-trace mutant is detected by the trace event-kind assertion on an early read; do not describe a later snapshot assertion as its observed failure.

The repeated-service bench is not a whole-top SRAM test. Its finite 258 exchanges and 400,100-clock initial idle interval do not prove every infinite history or unrestricted framing-error recovery. These limitations are correctly described in the verification documentation.

## Gate disposition

| Gate | Current disposition |
|---|---|
| R0 Contract/research | PASS for the bounded project scope and documented research/decisions |
| R1 Executable semantics | PASS within digital model/RTL coverage; REV-007/008/009 remain closed |
| R2 Programmable slice | Functional portion PASS, including actual SRAM model and host readback; physical portion remains under R6 |
| R3 Architecture decision | Functional and mapped-area comparison documented; final routed implementation comparison remains pending |
| R4 Protocol envelope | Declared digital test points PASS; physical/electrical qualification remains open |
| R5 Verification strength | PASS for the explicit finite tests, scoped formal properties and demonstrated mutation sensitivities |
| R6 Physical implementation | IN PROGRESS; no closure inferred from mapped area or configured jobs |
| R7 Frozen-hardware generality | PASS for the disclosed 20-word pulse-to-UART workload and 777-case whole-top test; selection chronology is explicitly recorded |
| R8 Submission release | IN PROGRESS; physical and final packaging/release review required |

REV-001, REV-002, REV-003 and REV-005 are resolved in their functional scope by the implemented programmable slice, precise semantics, explicit host/capture bandwidth limits and independent wire/mutation evidence. REV-004 has a tested digital sampling contract; its physical crossing review remains an R6 obligation. REV-006 remains an ongoing release claim/attribution check rather than a basis for claiming novelty.

The packaging corrections are closed: the README now states two 256-word stores, and the evidence index includes the canonical positive held-out report, retained image and trace hashes, full case count, frozen-match flags and numeric instruction identity against the published firmware. The reviewer inspected those changes and reran the index: all eight report entries passed. The CI command now uses the same `heldout-complete` location and explicit 600-second wall timeout. The original timeout failure remains untouched. These provenance checks do not substitute for test validity or physical sign-off.

The defensible claim is successful programmable behavior on the tested digital workloads, including an independently withheld software-only extension. No claim of the globally best circuit, guaranteed competition victory, complete protocol compliance or measured silicon performance follows.

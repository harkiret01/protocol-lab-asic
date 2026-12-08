# SRAM and receive-datapath review

Independent reviewer: overall_review. Candidate: `f257ae5`; the adjacent JSON records the actual working-file hashes tested, which may differ from Git checkout byte hashes because of CRLF normalization. This is a source-freeze recommendation, not physical sign-off or a claim that the entry is complete.

## Decision

No blocking RTL defect was found in the minimal MOV/XOR extension or the 256-word SRAM integration. The candidate is suitable for freezing the hardware interface and running the remaining acceptance work. Reopen the hardware freeze if a functional or physical failure requires an RTL change; record the new tag and rerun affected evidence. Software improvements do not require adding more ISA features.

The receiver-to-transmitter path now supports an actual data-dependent response without host intervention: MOV copies ISR to OSR, XOR modifies ISR by an immediate, and existing zero/nonzero branches provide address filtering. These are narrowly justified additions. Instruction-level coverage alone does not establish a working responder: independent external-wire tests remain required.

## Independently reproduced results

| Check | Observed result | Scope |
|---|---|---|
| `verification/run.py --suite core256 --build-dir build/reviewer-freeze-core256` | PASS, 311 cases / 3,833 checks | AW8 engine, byte operations across every byte, illegal encodings, final-slot and cancellation boundaries |
| `verification/run.py --suite top_sram --build-dir build/reviewer-freeze-top-sram` | PASS, 614 checks | Actual unmodified SRAM functional models, host framing/loading/readback, address 255, address 256 rejection, reset/invalidation, lane isolation and trace behavior |
| `python tools/test_toolchain.py` | PASS, 21 tests | Assembler/model, capacity encoding, loader, timing checker and known responder programs |
| `tools/differential.py --build-dir build/reviewer-freeze-differential` | PASS, 88 cases / 131,280 compared cycles | Independent model against RTL on synchronized digital inputs; AW6/AW8 final-slot cases, upper address branch, reserved bits and known UART responder traces |

The differential count includes idle cycles and a finite seeded corpus. Agreement between a model and RTL is not a proof that their shared specification is correct. The model tests do not exercise the actual host synchronizers, pad electrical behavior or physical setup/hold. The whole-chip SRAM tests address the host and store integration separately.

## Static findings and disposition

1. **MOV/XOR legality and precision: accepted.** F1000000 and F20000ii have strict reserved-bit checks in RTL and the decoder. The existing pre-execution eligibility check covers these operations at the last physical instruction slot. The old REV-008 partial-effect defect is not reintroduced. The model matches these semantics; the timing analyzer updates known ISR values under XOR and conservatively leaves unknown received data unknown. MOV needs no timing-checker state beyond its normal two-clock retirement cost.
2. **Single-port SRAM behavior: accepted within the current configuration.** Both FF and SRAM stores suppress read-valid on a write and mask invalid read data to zero. Reset and invalidate clear the persistent per-word bitmap, not SRAM contents. Host loading is prohibited while the selected engine runs. The current AW8 maps directly to the actual 256x32 macro; unsupported larger address widths are not an advertised SRAM configuration.
3. **Capacity encoding: accepted with documentation correction.** PING's eight-bit capacity field encodes 256 as zero. CPython and MicroPython adapters decode this consistently. The initial host table omitted the zero convention; the parent reports it corrected in the candidate checkpoint. No claim of compatibility with a released older ISA is necessary for this pre-release version.
4. **Physical exception handling: conditional, not waived.** Disabled intermediate PDN failure, Magic DRC and abstract-overlap checks cannot be counted as passes. The final custom audit requires exactly two SRAM instances, the correct VPWR/VGND assignments for VDD!, VDDARRAY! and VSS!, and `check_power_grid` without terminal-skipping or floorplanning flags. The independent Tiny Tapeout KLayout precheck and enabled LVS are still mandatory. Preserve evidence that the audit actually ran after routing and failed fatally on a bad grid; the existence of its script is not execution evidence.
5. **Formal scope: improved and limited.** The current FIFO bounded harness no longer forces all DUT initial state to zero. Its report includes tracked-item pop reachability witnesses, and a separate induction harness proves control/occupancy properties with data explicitly tied to zero. The latter does not prove payload ordering; neither harness proves engine, host, CDC or physical properties.

The power-grid command's documented switches and upstream implementation are available in the [OpenROAD documentation](https://openroad.readthedocs.io/en/latest/main/openroad/psm/README.html) and [Tcl wrapper](https://github.com/The-OpenROAD-Project/OpenROAD/blob/master/src/psm/src/pdnsim.tcl). The exact pinned runtime's audit log remains the acceptance evidence.

## Remaining release gates

- Decode real external-wire autonomous echo, transform and addressed response independently, including a rejected address and malformed or missing input. The model-based responder traces above do not close this gate.
- Complete the source-bound SRAM GDS run, final power audit, KLayout precheck, LVS and gate-level test with the actual macro models. Report setup and hold at the tested corners and enumerate unconstrained paths. A mapped area estimate does not close these checks.
- Run the previously locked reviewer-selected workload after the hardware tag, retaining the pre-disclosure contract and independent monitor. No details are recorded here before disclosure.
- Report one-shot and continuous workloads separately. Current example responders halt after one response. A looping echo without mandatory PUSH logging is a useful software-only service example, but requires repeated-request testing before claiming sustained autonomy.
- Refresh final evidence against normalized checkout bytes and archive raw reports. Historical review hashes remain valid only for their exact historical bytes.

REV-007, REV-008 and REV-009 remain closed within their previously reproduced scopes; this review extends confidence to the new capacity and byte-operation implementation. R4, R6, R7 and R8 still require their independent completion evidence.

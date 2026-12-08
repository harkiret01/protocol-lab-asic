# Project collaboration contract

The user authorized implementing the ASIC project, creating its GitHub repository and completing the verification/physical flow. The repository is currently private. Public visibility was rejected by automatic approval review and needs explicit user authorization after the release payload is reviewable.

## Specialist ownership

|Role|Owned work|Study and evidence required|
|---|---|---|
|Architecture|Engine/FIFO RTL and ISA|PRET/FlexPRET/PIO; exact edge semantics, program-size and hardware-cost comparisons|
|Toolchain/protocols|Assembler/model/analyzer/host tools/firmware|Timed C/ILA/protocol specifications; strict encodings, readable limits, compact real programs|
|Verification|Independent benches/monitors/formal/mutations|ILA/RFuzz/mutation methodology; replayable failures and checks against wrong implementations|
|Physical|Pinned flow, memory integration, constraints, PPA|OpenROAD/OpenRAM/synchronization sources; actual source-bound reports, not configuration-only claims|
|Integrator|Top-level host/store/pin integration and repository|Complete transactions, external pin behavior, packaging and cross-component consistency|
|Overall reviewer|Review gates/findings only|Challenge assumptions and scope; require fixes and reruns; do not approve work the reviewer implemented|

Each specialist records sources studied, adopted/rejected lessons and a falsification test under docs/research. Study-based onboarding does not mean model-weight training. Coordinate interfaces before edits; do not change another specialist's files without agreement.

Tests and physical reports must identify source/program/constraint/tool versions. Distinguish simulation, bounded proof, induction, generic synthesis, mapped synthesis, routed timing, FPGA measurements and silicon measurements. Never substitute one for another. No invented performance results or passing statuses.

The reviewer can block a release on correctness, inadequate checking, physical violations, unsupported claims, stale evidence or irreproducible steps. Request an independent final review after the source freezes. Public source must not contain private course decks, credentials or machine-specific tool bundles.

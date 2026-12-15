# Routed-checkpoint diagnostics

The archived files are verbatim GitHub Actions artifacts. They document the
first routed checkpoint, created by run `48033322639` at RTL revision
`f257ae5a9b53314cdb70f5133f1088a2e6a92021`.

- [Gate-level run 48048640790](https://github.com/harkiret01/protocol-lab-asic/actions/runs/48048640790)
  compiled and simulated the post-fill netlist with Icarus 13 and the verified
  PDK model revision. It passed 614 public-pin checks. The recorded
  [report](48048640790/report.json) and [selection](48048640790/selection.json)
  bind the results to the actual checkpoint and its source configuration.
  Simulation used functional models without SDF timing annotation. Final gate
  simulation must use the netlist from the accepted layout run.
- [Power replay 48048470445](https://github.com/harkiret01/protocol-lab-asic/actions/runs/48048470445)
  stopped at the audit clone identity check before checking either supply.
  The [expected](48048470445/expected_pins.tcllist) and
  [actual](48048470445/actual_pins.tcllist) pin records differ only in the
  clock classification of `A_CLK` and `A_BIST_CLK`. All obstruction records
  matched the bounded subtraction, and the differing pin records have the same
  names, directions, port grouping and geometry. See [replay provenance](48048470445/provenance.json).

- [Power replay 49663841457](https://github.com/harkiret01/protocol-lab-asic/actions/runs/49663841457)
  restored the two routed clock classifications on the audit clone. The original
  checkpoint passed on both [VPWR and VGND](49663841457/base/audit.log).
  The same checker rejected the [injected metal short](49663841457/short/audit.log)
  and the [disconnected macro](49663841457/disconnect/audit.log). The
  [provenance](49663841457/provenance.json) confirms the original database hash
  matched before and after the checks. The independent topology check found
  [all 12 synchronizer chains](49663841457/synchronizers.json) on that checkpoint.

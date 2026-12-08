# Exact host synchronizer alias review

Decision: **accepted at source-review scope.** This recognizes a documented net alias; it does not waive or loosen synchronizer topology checks. Actual routed-database audit results remain required.

The frozen `pl_host.v` explicitly defines `cs=sync[2]`, `sclk=sync[1]` and `mosi=sync[0]`. Its source still matches `rtl-freeze-1`. The independently inspected 256-word mapped netlist contains the equivalent `host.sync = {host.cs, host.sclk, host.mosi}` assignment. The original routed candidate DEF uses the scalar names, with these Q drivers:

| Requested RTL name | Exact physical alias | Candidate second-stage driver |
|---|---|---|
| `host.sync[0]` | `host.mosi` | `_29295_/Q` |
| `host.sync[1]` | `host.sclk` | `_29296_/Q` |
| `host.sync[2]` | `host.cs` | `_29297_/Q` |

The corresponding first stages remain `host.meta[0..2]`, driven by `_29292_/Q`, `_29293_/Q` and `_29294_/Q`. The actual DEF has no `host.sync` net entries. This establishes the naming discrepancy from source and implementation evidence rather than inventing a fallback based on arbitrary neighboring cells.

The revised audit permits only those three exact second-stage aliases. It prefers the requested name when present. If both names exist, their driver instance, pin and cell must agree; different FFs or Q versus QN cause failure. A malformed primary driver is not bypassed merely because the fallback exists. Missing both names fails, and no alias is supplied for unrelated protocol or reset chains. Reports retain the requested `stage2_net` and actual `stage2_resolved_net`.

The reviewer executed the actual resolver code excerpt against 22 controlled fixtures covering primary-only, alias-only, matching drivers, conflicting drivers, inverted output, malformed primary, missing names and an unsupported non-host fallback. All produced the required outcomes. These are resolver-level checks, not a substitute for real OpenDB API or physical-topology execution. The distinct-stage, all-fanout-to-expected-D and 12-chain requirements remain unchanged.

Exact reviewed source evidence:

| File | SHA-256 |
|---|---|
| `physical/inspect_synchronizers.py` | `9f9fa87e42c499f28d736cabde4478775d193fd918a436e3785602f3e114fd33` |
| `src/pl_host.v` | `69ad70cdc749c36bcf328c10bc70d84c8d9b79e1cdf53e412585eac1d64ccd1b` |
| `evidence/ppa/two256_sram_mapped/netlist.v` | `018e9b6568b6200742e790e17cca13cd4b09a333567537c4d276653239c141ec` |
| Original candidate stage-53 post-fill DEF | `ce8f463800e5a4699bce8b1d60536642edc0b2f035f2d7f992c3fb80550a43b2` |

The DEF corresponds to the post-fill ODB already proven byte-identical to the failed audit's exact stage-54 input. A later repaired physical build must be audited on its own ODB; these cell-instance names describe this candidate and are not hard-coded into the resolver.

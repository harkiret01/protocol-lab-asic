# R3: scope and minimum useful physical comparison

**Recommendation: run one controlled 64-word-per-engine SRAM comparison against
the selected 256-word configuration.** This is a capacity/implementation ablation,
not a new ISA or shared-engine development project. Keep R3 IN PROGRESS until
the selected design closes physically and this comparison is interpreted.

The competition does not require a search for the globally optimal architecture.
The written R3 gate permits analytical rejection of an alternative, and requires
routing plausible leaders before asserting a physical winner. Thus one clean
selected build could support a narrower statement of a justified resource choice
without proving physical superiority. However, the original project plan promised
a controlled physical comparison, the user requested an optimized design, and a
live low-cost alternative remains untested. Relabeling the gate now would skip a
potentially useful experiment. A single additional parameter variant is proportionate.

## Why the existing flop run cannot answer this question

The reviewer inspected the actual diff from
`f5a5b6249781306bea6c51548c7d5979336f6b96` to
`f257ae5a9b53314cdb70f5133f1088a2e6a92021`. The earlier run lacks MOV/XOR,
has AW6 rather than AW8, and predates the single-port write/read-valid suppression
and invalid-data zero masking. It also uses different memory and PDN integration.
Run `48029138187`, regardless of its eventual outcome, is a historical baseline,
not a matched routed architecture comparison with the selected SRAM chip.

The current four-case native mapping comparison is matched in HDL and library,
but has no ABC delay target, clock-tree synthesis or routing. Its reported area
does not settle this physical tradeoff.

## Why the 64-word SRAM variant is plausible

Both variants retain two independent engines, 32-bit instructions, two physical
256x32 SRAM macros, identical queue/trace capacities and the same timing ISA.
AW6 exposes 64 words per macro and needs fewer validity bits and less address
decode. Its measured mapped area is 304,006.5420 square micrometers versus
338,072.7336 for AW8: 10.08% below AW8, or an 11.21% premium for AW8 relative
to AW6. It does not save macro footprint. Reduced validity/decode/reset loading
could change routing and electrical repair; that is a hypothesis to measure.

The reviewer reassembled all 15 published `.plasm` programs at AW6 and AW8.
Every useful numeric instruction image was identical and fit AW6; the largest
two I2C read programs contain exactly 64 words and terminate with HALT. The
23-word UART service and 20-word pulse/UART program also fit. This establishes
common firmware eligibility, not new whole-top or physical test passes.
The selected AW8 design offers four times the exposed program capacity, but
no current example requires more than 64 words. That distinction must remain
visible when explaining the capacity premium.

## Exact experiment

Start both runs from the same six frozen RTL files and the same corrected physical
configuration once its power-audit replay passes. The AW8 reference remains the
release candidate. The comparison differs only in synthesis parameters:

```json
"SYNTH_PARAMETERS": ["NUM_ENGINES=2", "IMEM_AW=6"]
```

The pinned LibreLane 3.1.0.dev8 `steps/pyosys.py` declares this variable as a list
of `key=value` strings passed to Yosys `chparam`; inspect the resolved configuration
and synthesized capacity to confirm the override actually took effect. Do not
edit the frozen production RTL to obtain the variant. Keep 8x4 tiles, 25 ns,
PDK/libraries, IO constraints, density, macro locations/orientations, PDN and both
post-global-route repair switches identical. Run the official implementation to
post-route extraction/STA and power audit. Any selected alternative must additionally
pass the full submission checks; diagnostic comparisons alone do not qualify it.

Use identical useful program words for UART TX/RX/service, SPI modes 0–3,
I2C write/read at both documented rates, and the pulse/UART response. Compare
program bytes and exact digital edge/fault contracts, including event-at-timeout,
simultaneous-lane scheduled outputs and a waiting lane while the other executes.
Use the existing lane-isolation/host-pressure stimulus unchanged wherever it is
capacity independent. Record any necessary comparison-bench capacity adaptation:
AW6 advertises 64, rejects address64, and has its final-slot boundary at63.
Do not silently reuse the AW8 host test's capacity/upper-address expectations or
change the locked R7 acceptance monitor. Load useful words or AW6 padding rather
than pretending a padded 256-word file fits in 64 locations.

Report total standard-cell area, macro area separately, utilization excluding
fill, buffer/clock-tree overhead, routing/congestion, all resolved corner
setup/hold results, slew/capacitance/fanout violations and power-audit results.
Keep the actual standard-cell/SRAM library pairing explicit. Compare physical
limits at the common 40 MHz target; do not manufacture a maximum frequency by
subtracting a single slack number from the period. Host payload/trace ceilings
and queue sizes are unchanged by this parameter and should be labeled unchanged,
not claimed as gains from the area experiment.

## Decision rule and limits

If AW8 passes the same electrical/timing/physical requirements, retaining its
fourfold program capacity is defensible even if AW6 is smaller. State the measured
cost; do not call AW8 the area winner. If only AW6 closes, or AW8 repair consumes
unexpectedly large resources, the results must inform another capacity/physical
decision rather than relaxing limits. Any actual release configuration change
requires updated host-capacity documentation, affected verification and a truthful
freeze/heldout account.

If both fail in the same macro/audit issue, the experiment has not selected an
architecture. If the smaller capacity shows a useful timing/area tradeoff, report
it even when the larger store remains the deliberate choice. This experiment
tests the remaining practical memory decision; it cannot establish optimality
against an unimplemented shared datapath.

The fixed-slot option should remain explicitly unimplemented. Its rejection needs
a concrete analytical account: a naive serialized two-lane schedule has fewer
service opportunities, but an overlapping fetch/execute design could preserve
ordinary per-lane cadence. Every-clock waits and simultaneous due commits would
still require suitable per-lane mechanisms. Therefore neither “sharing is always
slower” nor a guessed area saving is an acceptable measured conclusion. A new
shared RTL implementation is not required merely to complete this bounded
decision; the missing measurement and the retained replicated-lane tradeoff must
be stated honestly.

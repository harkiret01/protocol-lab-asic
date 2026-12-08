# Research decisions: implementation, memory and crossings

This record distinguishes adopted methods from results still awaiting experiments. Paper sections were inspected during the initial research; published results from other technologies are not chip measurements.

| Source | Decision and test | Limit |
|---|---|---|
| [Ajayi et al., OpenROAD, GOMACTech 2019](https://vlsicad.ucsd.edu/Publications/Conferences/370/c370.pdf), sections II-III | Compare architectures with identical constraints and actual routed critical paths. Keep mapped area, CTS/buffer overhead, congestion and setup/hold results separately. | Early OpenROAD research is not the current flow manual; use the official CMOS5L action. |
| [Guthaus et al., OpenRAM, ICCAD 2016](https://escholarship.org/content/qt8x19c778/qt8x19c778_noSplash_b2b3fbbb57f1269f86d0de77865b0691.pdf), sections 3, 4.4-4.5 and 5 | Make memory ports, read timing, reset validity and model consistency explicit. Use a synchronous flip-flop store for the first slice; compare an allowed IHP macro only if measured capacity/area justifies it. | Do not develop an SRAM compiler or treat OpenRAM's interface/results as IHP specifications. |
| [Ginosar, Fourteen Ways to Fool Your Synchronizer, ASYNC 2003](https://byu-cpe.github.io/ecen427/media/fourteenwaystofoolyoursynchronizer.pdf), sections 2-3 | Review external pins and reset crossings; isolate first-stage outputs and preserve settling time. Sweep phase and define minimum pulse widths. For sampled SPI, verify relative SCLK/data/CS observation, not just each pin independently. | Two flops do not create exact timestamps. Digital proof/simulation does not establish analog MTBF. |
| [Cummings, Asynchronous FIFO Design, SNUG 2002](https://ftp.sigmet.vaisala.com/files/custom/vaisala/ProgrammingDocs/Verilog/CummingsSNUG2002SJ_FIFO1.pdf), sections 2-5 | Keep FIFOs synchronous while the design has one internal clock. Introduce a reviewed Gray-pointer crossing only if an actual second clock domain is required. | This is an industry technical paper. Gray coding still requires physical timing and actual memory-latency treatment. |
| [Brayton and Mishchenko, ABC, CAV 2010](https://people.eecs.berkeley.edu/~alanmi/publications/2010/cav10_abc.pdf), sections 2-4 | Every optimization must retain relevant state and timestamped pin behavior, with appropriate equivalence and independent protocol checks. | Agreement with RTL is not a proof that the protocol specification was correct. |

Course connections: EE457 FIFO occupancy and burst sizing determine conservation properties and host-service limits. EE457 state-machine sections 2, 5, 7, 8 and 11 guide cycle accounting, fetch validity and counter boundaries. EE477 Sequential MOS Logic slides 47-49 and 68-69 explain sampling and separate setup/hold checks. EE477 Memory Architecture Review Part 2 slides 12-15 and 60-62 explain physical memory organization and contention. EE477 Interconnect Modeling slides 20-24 explain why sharing logic may lose its apparent benefit after routing. Private source material is not redistributed here.

The first falsifiable hypothesis is that two 64x32 flip-flop program stores and two small engines fit and meet 40 MHz with useful protocol margins. Generic synthesis can reject an obviously oversized design, but only the official physical flow can accept that hypothesis for the chosen tile allocation.

Measured memory experiment: the supported 256×32 IHP macro plus a 64-word
validity wrapper maps to 55566.7392 µm², versus 173771.8542 µm² for the
64×32 flop store under the same typical standard-cell library. Exposing all
256 words increases the macro wrapper total to 72235.5942 µm². The 256-word
case passed 1285 checks against the unmodified PDK functional model; the
64-word case passed 325. This justifies evaluating SRAM physically, but the
area figures do not include routed overhead and do not establish frequency.
Exact scripts, source hashes and library hashes are in the memory evidence
manifest. SRAM reset clears separate validity bits; it does not clear the
memory. A write occupies the single port and must exclude instruction fetch.

The physical adaptation uses the official Tiny Tapeout SRAM example's PDN
plugin with unmodified macro GDS/LEF/Liberty views. We inspected the actual
256×32 macro's three supply pin sets and recorded their rectangles, including
the irregular central logic band, in the variant's power_geometry.json.
The candidate must pass actual GDS KLayout DRC, extracted LVS, final power
connectivity and separate setup/hold checks. The example's intermediate PDN
and Magic exceptions are not sign-off results.

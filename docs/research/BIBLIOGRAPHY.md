# Protocol-emulator ASIC: annotated research set

This is a decision-oriented set of 18 papers: 17 scholarly publications and one industry technical conference paper. The accompanying project plan explains how to use them. Relevant full-text sections were inspected for 17 entries; paper 5 was verified from the conference abstract and bibliographic records only. This is an initial research synthesis, not a claim to have reproduced the papers or read every proof.

The purpose of reading is to change a design decision, produce a test, or rule out an attractive but costly idea. Published FPGA resource counts, processor throughput, and results from other process nodes are not predictions for our chip.

## Architecture and programming

### 1. A Processor Extension for Cycle-Accurate Real-Time Software

Nicholas Jun Hao Ip and Stephen A. Edwards. EUC 2006, pp. 449–458. [Author PDF](https://www.cs.columbia.edu/~sedwards/papers/ip2006processor.pdf). DOI: 10.1007/11802167_46.

**Use:** Instruction-level timers can replace fragile instruction padding. Specify the exact clock edge on which a wait completes, the timer changes, and a pin action becomes visible.

**Critical reading:** The paper's deadline mechanism establishes a minimum duration; it does not establish an upper bound on execution. Code that arrives late does not magically regain its deadline. Our proposed design therefore needs explicit late-event handling and a separate timing analysis.

**Read:** Timer semantics, implementation, UART and video examples. **Produce:** A cycle table and tests for zero delay, one-cycle delay, arrival exactly at a deadline, and arrival after it. **Priority:** First pass. Selected full text inspected.

### 2. Predictable Programming on a Precision Timed Architecture

Ben Lickly, Isaac Liu, Sungjun Kim, Hiren D. Patel, Stephen A. Edwards, and Edward A. Lee. CASES 2008, pp. 137–146. [Publication page](https://ptolemy.berkeley.edu/projects/chess/pubs/475.html); [PDF](https://ptolemy.berkeley.edu/projects/chess/pubs/475/cases025-lickly.pdf). DOI: 10.1145/1450095.1450117.

**Use:** Predictability depends on memory access and isolation between threads, not just a timer instruction. Give concurrent protocol engines explicit service guarantees.

**Critical reading:** A six-thread SPARC machine and its memory hierarchy are inappropriate starting points for this allocation. The transferable idea is controlled interference, not the complete processor.

**Read:** Architecture, scratchpad, arbitration, and replay sections. **Produce:** A test holding engine A's inputs fixed while engine B and the host change activity; A must preserve its promised output timing. **Priority:** First pass. Selected full text inspected.

### 3. A PRET Microarchitecture Implementation with Repeatable Timing and Competitive Performance

Isaac Liu, Jan Reineke, David Broman, Michael Zimmer, and Edward A. Lee. ICCD 2012, pp. 87–93. [Institutional PDF](https://liu.diva-portal.org/smash/get/diva2:624064/FULLTEXT01.pdf). DOI: 10.1109/ICCD.2012.6378622.

**Use:** Fixed interleaving can simplify pipeline dependencies and make timing repeatable. Evaluate a shared fixed-slot engine against replicated tiny engines.

**Critical reading:** Each thread in the described four-thread implementation advances only every four clocks. Aggregate throughput can disguise poor single-channel reaction latency. Repeatability also does not automatically supply a useful worst-case bound.

**Read:** Pipeline, timing tables, and evaluation assumptions. **Produce:** Separate global-clock cycles, per-engine issue cycles, and external reaction latency in every comparison. **Priority:** Architecture comparison. Selected full text inspected.

### 4. FlexPRET: A Processor Platform for Mixed-Criticality Systems

Michael Zimmer, David Broman, Chris Shaver, and Edward A. Lee. RTAS 2014, pp. 101–110. [Publication page](https://ptolemy.berkeley.edu/projects/chess/pubs/1048.html); [PDF](https://ptolemy.berkeley.edu/projects/chess/pubs/1048/zimmer-et-al-2014-flexpret.pdf). DOI: 10.1109/RTAS.2014.6925994.

**Use:** Reserve resources for critical work, and measure the cost of each scheduling feature. Its feature ablations are especially useful as an experimental template.

**Critical reading:** Flexible scheduling reintroduces forwarding and stall complexity. Wide expiration timestamps also cost registers and comparison logic. Do not copy 64-bit timers without a demonstrated need.

**Read:** Scheduling, timing instructions, and resource-cost breakdowns. **Produce:** Compare fixed scheduling with replication; sweep a few timer widths and define their wraparound horizon. **Priority:** First pass. Selected full text inspected.

### 5. Proper Timed I/O: High-Accuracy Real-Time Control for Conventional Operating Systems

Yogev Vaknin and Sivan Toledo. SYSTOR 2016, 11 pages. [DOI](https://doi.org/10.1145/2928275.2928283); [official conference abstract](https://www.systor.org/2016/program.html).

**Use:** Separate a time-critical I/O program from its more complex host software. Timing failures should be observable instead of silently producing a bad waveform.

**Critical reading:** The reported systems run on existing Linux platforms and coprocessors. Their numerical accuracy is not an ASIC design target. Do not confuse this paper with the separate one-page 2015 poster.

**Read status:** Abstract and metadata only; obtain the full paper before relying on implementation details. **Produce:** A host/engine contract defining late commands, timeouts, overflow, and loss of service. **Priority:** Conceptual support; not a blocker for implementation.

### 6. Timed C: An Extension to the C Programming Language for Real-Time Systems

Saranya Natarajan and David Broman. RTAS 2018, pp. 227–239. [Author PDF](https://people.kth.se/~dbro/papers/natarajan-broman-2018-timed-c.pdf). DOI: 10.1109/RTAS.2018.00031.

**Use:** Distinguish delays, deadlines, timeouts, and overruns in the programming interface. Compile relative notation into absolute schedule points when appropriate to avoid accumulating drift.

**Critical reading:** This does not justify building a full C compiler or promising analysis of arbitrary programs. Begin with a small assembler and bounded control flow.

**Read:** Timing primitives, drift and overshoot examples, and restrictions. **Produce:** A timing report for bounded program regions, with explicit rejection or “unbounded” results for unsupported cases. **Priority:** Before assembler semantics freeze. Selected full text inspected.

### 7. Programming Time-Predictable Processors with Lingua Franca

Magnus Mæhlum, Erling Rennemo Jellum, Shaokai Lin, Marten Lohstroh, Martin Schoeberl, Sverre Hendseth, and Edward A. Lee. NG-RES 2025, OASIcs 128, pp. 1:1–1:13. [Primary publication and PDF](https://drops.dagstuhl.de/entities/document/10.4230/OASIcs.NG-RES.2025.1). DOI: 10.4230/OASIcs.NG-RES.2025.1.

**Use:** Timing abstractions need hardware and runtime support. Evaluate jitter with concurrent interference and identical stimuli.

**Critical reading:** Its RP2040 measurements concern a CPU/runtime configuration, not RP2040 PIO. They cannot support a claim that our engine beats PIO. Shared runtime locks can also undermine concurrency benefits.

**Read:** Runtime mapping, synchronization bottlenecks, and benchmark design. **Produce:** Repeatable loaded-versus-unloaded reaction tests. **Priority:** Evaluation design. Selected full text inspected.

## Semantics and verification

### 8. Instruction-Level Abstraction (ILA): A Uniform Specification for System-on-Chip (SoC) Verification

Bo-Yuan Huang, Hongce Zhang, Pramod Subramanyan, Yakir Vizel, Aarti Gupta, and Sharad Malik. ACM TODAES 24(1), Article 10, 2019. [Author manuscript](https://cse.iitk.ac.in/users/spramod/papers/toades18.pdf); [journal metadata](https://cris.technion.ac.il/en/publications/instruction-level-abstraction-ila-a-uniform-specification-for-sys/). DOI: 10.1145/3282444.

**Use:** Define instructions as architectural state transitions before implementing their microarchitecture. Include illegal instructions, waits, queues, and output enables.

**Critical reading:** Functional abstractions may hide time. Here, the observable state must include clock progression and pin events; final register equality is insufficient. The manuscript's placeholder 2018 citation differs from the final 2019 publication.

**Read:** Formal model and equivalence decomposition. **Produce:** Executable instruction semantics plus timestamped RTL/model trace comparison. **Priority:** First pass. Selected full text inspected.

### 9. RFUZZ: Coverage-Directed Fuzz Testing of RTL on FPGAs

Kevin Laeufer, Jack Koenig, Donggyu Kim, Jonathan Bachrach, and Koushik Sen. ICCAD 2018. [Author PDF](https://kevinlaeufer.com/pdfs/rfuzz_kevin_laeufer_iccad2018.pdf). DOI: 10.1145/3240765.3240842.

**Use:** Retain stimuli that explore new behavior, and make reset/replay deterministic. Mutate program bytes, pin transitions, host pauses, and their relative timing.

**Critical reading:** The original infrastructure uses FIRRTL and FPGA acceleration. We can begin with ordinary RTL simulation. Coverage helps find interesting tests; it does not decide whether behavior is correct. Test-only reset transformations must not conceal missing silicon reset behavior.

**Read:** Sections 3.1–3.4 and evaluation. **Produce:** A minimized, replayable corpus of boundary and concurrency failures. **Priority:** After a working reference model. Selected full text inspected.

### 10. Mutation Analysis with Coverage Discounting

Peter Lisherness, Nicole Lesperance, and Kwang-Ting (Tim) Cheng. DATE 2013. [Official full text](https://past.date-conference.com/proceedings-archive/2013/PDFFILES/IP1_02.PDF). DOI: 10.7873/DATE.2013.021.

**Use:** Distinguish exercising a behavior from detecting that it is wrong. The examples include UART, making this unusually direct preparation for our checker design.

**Critical reading:** Mutation results depend on the selected faults. Surviving mutants may be equivalent or unreachable; a perfect percentage is not a correctness proof. The paper's commercial tool is not a prerequisite.

**Read:** All four pages. **Produce:** Seed wrong sampling edges, off-by-one waits, ignored stretching, and reversed OE polarity. Record the checker and trace that detect each fault; retain a held-out fault set. **Priority:** First pass. Full text inspected.

### 11. A Theory of Timed Automata

Rajeev Alur and David L. Dill. Theoretical Computer Science 126(2), pp. 183–235, 1994. [Publisher record](https://doi.org/10.1016/0304-3975(94)90010-8); [university-hosted full text](https://www.cmi.ac.in/~madhavan/courses/verification-2011/alur-dill-tcs-94.pdf).

**Use:** Model protocols as states, events, and elapsed-time constraints. Express sampling windows, response deadlines, and direction-turnaround requirements explicitly.

**Critical reading:** A general dense-time model checker is far beyond the initial toolchain scope. Integer-cycle analysis of bounded paths already has value. Ideal digital timing does not model analog metastability or unknown board jitter.

**Read:** Sections 1, 3, and 7 selectively. **Produce:** Independent protocol monitors and a small timing-contract representation. **Priority:** Before contract/checker design. Selected full text inspected.

### 12. TheHuzz: Instruction Fuzzing of Processors Using Golden-Reference Models for Finding Software-Exploitable Vulnerabilities

Rahul Kande, Addison Crump, Garrett Persyn, Patrick Jauernig, Ahmad-Reza Sadeghi, Aakash Tyagi, and Jeyavijayan Rajendran. USENIX Security 2022, pp. 3219–3236. [Official publication](https://www.usenix.org/conference/usenixsecurity22/presentation/kande); [PDF](https://www.usenix.org/system/files/sec22-kande.pdf).

**Use:** Combine instruction mutation, coverage, and reference-model comparison. Malformed instruction encodings deserve tests too.

**Critical reading:** Reported CPU speedups and commercial tooling do not transfer directly. More fundamentally, a model and RTL can share the same misunderstanding. Independently derived protocol monitors remain necessary.

**Read:** Sections 4.2–4.5 and 5. **Produce:** Differential instruction testing with cycle and pin effects included in the oracle. **Priority:** Expand testing after directed cases pass. Selected full text inspected.

### 13. The Essence of Bluespec: A Core Language for Rule-Based Hardware Design

Thomas Bourgeat, Clément Pit-Claudel, Adam Chlipala, and Arvind. PLDI 2020, pp. 243–257. [Author PDF](https://adam.chlipala.net/papers/KoikaPLDI20/KoikaPLDI20.pdf). DOI: 10.1145/3385412.3385965.

**Use:** Kôika makes scheduling and atomic state-update semantics explicit. Specify what happens when sampling, FIFO push/pop, timeouts, execution, and host actions coincide.

**Critical reading:** Adopting a proof-assistant ecosystem would be a separate major project. Even a verified compiler has boundaries; this paper describes an unverified Verilog pretty-printer beyond its verified minimal-RTL compiler. Concurrent rules can also create long combinational paths.

**Read:** Sections 2, 4, and 6.4–6.6. **Produce:** A same-cycle priority table and collision tests. **Priority:** Before shared-state RTL freezes. Selected full text inspected.

## Synchronization, memory, and physical implementation

### 14. Fourteen Ways to Fool Your Synchronizer

Ran Ginosar. ASYNC 2003, pp. 89–96. [University-hosted paper](https://byu-cpe.github.io/ecen427/media/fourteenwaystofoolyoursynchronizer.pdf); [institution metadata](https://cris.technion.ac.il/en/publications/fourteen-ways-to-fool-your-synchronizer-2/). DOI: 10.1109/ASYNC.2003.1199169.

**Use:** Inventory every asynchronous pin and reset crossing. Define pulse-width and event-rate assumptions, uncertain observation time, and safe reset release.

**Critical reading:** Two flip-flops neither guarantee an exact two-cycle timestamp nor eliminate metastability. Digital simulation cannot establish analog MTBF. Reliability estimates require actual cell characterization and physical settling time.

**Read:** Sections 2–3. **Produce:** A crossing review, phase-sweep tests, and documented synchronization assumptions. **Priority:** First pass. Selected full text inspected.

### 15. Simulation and Synthesis Techniques for Asynchronous FIFO Design

Clifford E. Cummings. SNUG San Jose 2002; inspected revision 1.2, June 2005. [Full text mirror](https://ftp.sigmet.vaisala.com/files/custom/vaisala/ProgrammingDocs/Verilog/CummingsSNUG2002SJ_FIFO1.pdf).

**Type:** Industry technical conference paper, not a peer-reviewed academic paper.

**Use:** If a second clock domain is justified, understand synchronized Gray pointers, conservative flags, reset, and data ordering before building the crossing.

**Critical reading:** Default to synchronous internal FIFOs. Adapt the memory interface to the actual SRAM latency; do not copy a read-through memory assumption. Gray coding does not remove the need for physical timing constraints. Distinguish FIFO style 1 from the Gray-counter style used within it.

**Read:** Sections 2–5. **Produce:** Accepted-write/read conservation and ordering properties; justify any asynchronous FIFO. **Priority:** First pass or before introducing another clock. Selected full text inspected.

### 16. ABC: An Academic Industrial-Strength Verification Tool

Robert Brayton and Alan Mishchenko. CAV 2010, LNCS 6174, pp. 24–40. [Author PDF](https://people.eecs.berkeley.edu/~alanmi/publications/2010/cav10_abc.pdf). DOI: 10.1007/978-3-642-14295-6_5.

**Use:** Require equivalence when restructuring logic for area or timing. Compare decoder sharing, state encoding, and datapath widths using evidence.

**Critical reading:** Equivalence proves agreement with the reference, not that the reference satisfies a protocol. Reset, memories, unknown initial state, and retiming need explicit treatment; cycle-visible behavior matters here.

**Read:** Sections 2–4. **Produce:** Optimization records containing before/after area and timing plus appropriate equivalence and trace checks. **Priority:** Optimization phase. Selected full text inspected.

### 17. OpenROAD: Toward a Self-Driving, Open-Source Digital Layout Implementation Tool Chain

Tutu Ajayi et al. GOMACTech 2019, pp. 1105–1110. [Author-hosted PDF](https://vlsicad.ucsd.edu/Publications/Conferences/370/c370.pdf).

**Use:** Feed placement, clock-tree, routing, extraction, and timing results back into architecture decisions. A smaller synthesized design can lose after routing.

**Critical reading:** This is an early OpenROAD paper, not the current Tiny Tapeout/LibreLane manual. Its process nodes and results cannot establish CMOS5L performance.

**Read:** Sections II–III. **Produce:** A common post-route comparison of candidate engines, including buffers, congestion, wire delay, and worst paths. **Priority:** First pass. Selected full text inspected.

### 18. OpenRAM: An Open-Source Memory Compiler

Matthew R. Guthaus, James E. Stine, Samira Ataei, Brian Chen, Bin Wu, and Mehedi Sarwar. ICCAD 2016, pp. 1–6. [University repository PDF](https://escholarship.org/content/qt8x19c778/qt8x19c778_noSplash_b2b3fbbb57f1269f86d0de77865b0691.pdf). DOI: 10.1145/2966986.2980098.

**Use:** Treat memory as a physical block with ports, latency, geometry, characterization, and consistent models. Verify the wrapper before scaling the architecture.

**Critical reading:** Use the supported IHP macros. Building a new SRAM compiler would not advance this project. OpenRAM's technology results and interfaces are not specifications for the IHP block.

**Read:** Sections 3, 4.4–4.5, and 5. **Produce:** A load/fetch/reset/reload test using the real macro interface and a justified collision policy. **Priority:** During the memory feasibility slice. Selected full text inspected.

## How to turn reading into progress

Read papers 1, 2, 4, 8, 10, 14, 15, and 17 first. Read the others when their associated experiment becomes active. Do not delay a small working prototype until every paper has been studied exhaustively.

For each deeper reading, record: the exact claim and assumptions; the mechanism; its likely area/timing/verification cost here; one experiment that could disprove its usefulness; and an adopt/adapt/reject decision. Every adopted idea must point to an implementation decision or a test.

Sources deliberately excluded from the count: RP2040 and TI manuals, protocol standards, competition documentation, and course notes. These are essential engineering references, but are not extra research papers. The PRET position paper is largely redundant with the implementation papers; Kami would add a large proof-stack commitment; DifuzzRTL overlaps the two selected fuzzing approaches; the formal-verification sanity-check survey adds less practical value than the selected mutation paper for this first set.

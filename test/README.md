# Tiny Tapeout pin-level integration test

The cocotb test exercises the four-wire management interface through public pins: reset, PING, malformed-load rejection, load/readback, execution, rejection of writes while running, STOP and invalidation. It makes no hierarchical RTL observations, so the same checks can run on a gate netlist. The larger independent protocol/core suites are documented in [verification/README.md](../verification/README.md).

## Setting up

Install the pinned Python requirements from `requirements.txt`, Icarus Verilog, and GNU Make. The source list and top module are configured for Protocol Lab.

## How to run

To run the RTL simulation:

```sh
make -B
```

For gate-level simulation, first produce a project-specific hardened netlist, copy that netlist to `gate_level_netlist.v`, and set `PDK_ROOT` for the matching cell models. A configured gate-level target is not evidence that this check has already passed.

Then run:

```sh
make -B GATES=yes
```

After either run, inspect `results.xml` or run `python -m cocotb_tools.check_results results.xml`; a successful Make invocation alone is not a test pass.

If you wish to save the waveform in VCD format instead of FST format, edit tb.v to use `$dumpfile("tb.vcd");` and then run:

```sh
make -B FST=
```

This will generate `tb.vcd` instead of `tb.fst`.

## How to view the waveform file

Using GTKWave

```sh
gtkwave tb.fst tb.gtkw
```

Using Surfer

```sh
surfer tb.fst
```

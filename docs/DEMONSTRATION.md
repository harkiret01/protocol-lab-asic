# A firmware extension on frozen hardware

The reviewer withheld a pulse-width request protocol from the implementation
specialists until the RTL was tagged. A 20-instruction program receives the
eight-bit request, XORs the byte with 0xA5 and returns UART 8N1. The circuit and
ISA remain identical to `rtl-freeze-1`. The generated load image is padded to
256 words; 20 words implement the protocol.

All 777 full-top, actual-SRAM-model cases passed: 256 bytes at three asynchronous
launch phases and nine timeout cases. The reviewer separately decoded all 768
normal UART responses from the recorded pins. These are digital simulation
results. The [independent acceptance review](review/FUNCTIONAL_ACCEPTANCE.md)
states the limits, selection chronology and preserved initial simulator timeout.

![Recorded pulse request and transformed UART response](figures/heldout_response.png)

This example uses request 0x3C, response 0x99 and an 11 ns launch phase. The shaded
region is the allowed response-start window. Across the complete test, the start
latency was 38.24–62.88 core clocks, within the specified 20–128-clock window.
Reaction latency is bounded, not constant; serialized UART cells are exactly
80 clocks. One illustrated exchange does not substitute for the full corpus.

![Recorded bounded timeout for a stuck request](figures/heldout_timeout.png)

The stuck-high example reports a fresh fault before the 512-clock bound. The
output remains released throughout the observed failure. The full monitor also
checks missing-first and missing-next requests, then observes another 1,024
clocks for stale output. Fault code 4 is read through the host after observation.

## Reproduce the evidence

With Python, Git and Icarus Verilog installed, run from the repository root:

```sh
python physical/fetch_sram_views.py --models-only
python verification/reviewer_heldout.py programs/pulse_uart_heldout.hex --timeout 600 --build-dir build/heldout-complete
```

The runner checks the RTL against the frozen tag, loads and reads back the program
through SPI, and observes external pins. It uses no DUT internal signal and no
instruction-model oracle. See the [locked contract](review/HELDOUT_CONTRACT.md)
for wiring, stimulus and the START-without-PING requirement.

The figures are generated directly from the archived successful trace. Their
manifest records the trace and plotting-script hashes, selected cases and tool
version. SVG versions are available beside the PNGs. To regenerate them in a
Python environment with the optional plotting dependency:

```sh
python -m pip install -r tools/plot-requirements.txt
python tools/plot_evidence.py
```

The separate 23-instruction `uart_echo_service` program demonstrates repeated
request/reply operation without FIFO or host service. Its independent bench
passed 258 exchanges, including all byte values in one uninterrupted run, idle
polling and reset/restart. That bench's scope is engine plus synchronizer and a
behavioral store; it is not the full-top SRAM experiment above.

# Operating envelope and failure boundaries

The configured target is 40 MHz. The time values below are calculations at that
target, not measurements of fabricated silicon. Physical acceptance and achieved
timing margin are recorded separately.

| Resource or operation | Contract |
|---|---|
| Program storage | Two independent 256-word stores, 32 bits per word; load only while stopped |
| Output pins | Eight shared digital pins; each driven pin belongs to at most one engine |
| Ordinary fall-through | Two core cycles in legacy mode; one core cycle with L1 enabled (50 ns and 25 ns at the configured 40 MHz target) |
| Waiting instruction | Checks its condition on every core cycle after arming |
| Time counter | 24 bits; wraps every 419.4304 ms at 40 MHz |
| Scheduled interval | 1 through 8,388,607 cycles; maximum 209.715175 ms at 40 MHz |
| Anchor lifetime | Expires permanently at half a counter revolution until refreshed |
| Per-engine queues | Eight TX bytes, eight timestamped RX bytes, four trace records |
| Host transaction | Exactly 64 bits per CS interval; response is one transaction behind |
| Host digital timing | At least eight core cycles per SCLK half-period and the documented setup, hold and CS gaps |

Scheduled updates are precise relative to the internal counter. An input-triggered
anchor names the cycle when the synchronized input is observed, not the original
analog edge at the pad. Two sampling registers and the receiving sequential logic
introduce phase-dependent observation latency. Simulation does not establish
metastability probability or analog margin. Synchronizers must remain intact in
the implemented netlist, with their placement and timing reviewed.

Protocol pins are synchronized individually. SAMPLE is not an atomic asynchronous
eight-bit bus capture. Firmware must use a protocol-specific stable-data window.
The supplied SPI controller samples MISO after its programmed clock edge; the host
port relies on its stated clock/data/CS relationships. Core frequency alone does
not specify a universal maximum external input rate.

Hold `ena` stable while operating. Assert reset during chip selection and supply
a stable clock before releasing reset. Reset assertion gates off output enables;
deassertion passes through two clocked stages. Validity, queues and control state
reset, while SRAM data bits remain. Reload programs after every reset.

HALT, STOP and faults release output enables. Provide external bias for UART TX,
SPI CS/clock and open-drain buses where inactive levels matter. An I2C hardware
timeout releases its pins and does not synthesize a protocol STOP. Pull-ups,
capacitance, voltage compatibility and transceivers belong to the external circuit.

At 2.5 MHz SCLK the framing ceiling is 39,062.5 transactions/second before CS
overhead. Simple request/reply takes two transactions; batching N commands takes
N+1. TX, RX, status and trace share this budget; a trace record needs two retrieval
commands. Finite queues cannot sustain a producer rate above the drain rate.
The supplied 1 MHz MicroPython adapter adds software and CS gaps.

Trace never delays an engine. Overflow drops records and sets a sticky
discontinuity flag, also carried by subsequent accepted records. Four records
cannot capture a long waveform at full instruction rate. RX timestamps name
PUSH cycles, not earlier input samples. Raw 24-bit timestamps require a bounded
capture interval or external epoch to disambiguate wraps.

The [firmware examples](examples.md) state exact roles, transaction sizes and
error behavior. New rates, target roles or response windows require programs and
independent checks. Omitted capabilities include analog line coding, coherent
asynchronous bus capture, I2C multi-controller arbitration in supplied firmware,
and unbounded streaming into an unserviced finite queue.


With packed symbol TX enabled, each stream adds a single trace record at
completion. The USB and Ethernet TX examples expose digital line commands on
the existing GPIO. Board validation covers the transceiver or line driver,
termination, clock accuracy and actual bus waveform. See the [Core D
status](proposals/HW_UPGRADE_PROPOSAL.md#low-speed-usb-device) for the separate
simulation and physical evidence.

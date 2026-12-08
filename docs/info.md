## How it works

Protocol Lab has two independently programmable timing engines. Firmware controls the eight bidirectional digital pins; static ownership prevents conflicting outputs. Each engine has a synchronous 256-word SRAM instruction store, separate transmit/receive shifters, bounded waits, loop counters and scheduled output updates. A shared cycle counter supplies timestamps. Programs implement protocols rather than selecting fixed UART/SPI/I2C blocks.

The default implementation target is 40 MHz in 8×4 CMOS5L tiles. This is a build target, not a measured silicon specification. Independent digital functional acceptance has passed; physical sign-off remains a separate open gate. See the repository evidence for current status.

## How to test

Reset the chip, then use the mode 0 SPI management interface: ui0=CS_n, ui1=SCLK, ui2=MOSI, uo0=MISO. Transfer 64 bits per CS interval. Responses are pipelined by one transaction. Maintain at least 8 core clocks per SPI half-cycle and the documented setup/hold/CS gaps.

Stop an engine, flush its queues, invalidate instruction memory, load an assembled program, read it back, assign pin ownership, preload data when required, and start. Read status and receive/capture queues. Consult [the host interface](host.md) for exact commands, [instruction semantics](architecture.md), and [firmware examples](examples.md) for each pin and timing contract. Short-timeout workloads require START without an immediate response-retrieval frame, as described in [the toolchain guide](toolchain.md).

uo1/2 show engine running, uo3/4 indicate faults, uo5/6 indicate receive data, and uo7 indicates a malformed host frame. Reset/stop/fault release bidirectional outputs. Program memory must be reloaded after reset.

## External hardware

A host capable of the documented SPI timing is required. Use external pull-ups for open-drain buses and for inactive levels that must persist while an engine is stopped. Account for the board's I/O voltage and connected device limits. Protocols requiring physical transceivers or level translation need suitable external parts. All signals are digital; this design does not itself provide USB/Ethernet/CAN analog line interfaces.

# Firmware examples

All examples are ordinary programs for the same ISA. The listed sizes are actual assembled word counts. Programs and machine-readable metadata are rebuilt by `python tools/build_programs.py`. Whether a capability has passed RTL, gate-level, FPGA or silicon testing is determined by the corresponding evidence; generated firmware alone is not a validation claim.

| Program | Words | Pins and payload | Result |
|---|---:|---|---|
| uart_tx | 12 | TX pin0, one TX FIFO byte | One 8N1 frame, then release outputs |
| uart_rx | 22 | RX pin0 | RX [data,status], status0 valid,1 bad stop,2 false start |
| spi_mode0..3 | 18 each | SCLK0, MOSI1, MISO2, CS3; one TX byte | One full-duplex MSB-first byte returned in RX |
| i2c_write_100k / 400k | 37 each | SCL0, SDA1; TX [address-write,register,data] | RX [0] if all ACK; [1] on NACK, with explicit STOP |
| i2c_read_100k / 400k | 64 each | SCL0, SDA1; TX [address-write,register,address-read] | Repeated START, one received byte, controller NACK, explicit STOP; RX [data,0] |

I2C address/register NACK produces [1] without a data byte. A clock-stretch timeout produces engine fault4; a missing TX payload produces fault6. Hardware faults release the lines and do not promise a protocol-level STOP. The software driver must distinguish these cases.

UART uses 347 cycles per bit at a 40 MHz core clock, approximately 115,273.8 baud (+0.064% relative to 115,200). The transmit program schedules every bit against the anchor; it does not accumulate loop-body overhead. The receiver waits for a falling edge, checks the start center, samples eight bits near their centers, and checks the stop bit. These are one-frame examples, not a claim of uninterrupted back-to-back reception. Relaunching through the host adds a service gap.

SPI uses 20-cycle half-periods, giving a 1 MHz clock at 40 MHz. CPOL and CPHA are selected through firmware; no mode-specific logic is added to the circuit. Input sampling occurs two internal cycles after the programmed sampling edge, so a target must preserve the documented data window. Independent peer tests must check all modes and the observed delay.

I2C uses open-drain pin configuration and external pull-ups. The 100k profile has LOW/HIGH delays of 200/200 cycles; the 400k profile has 60/40. Instruction overhead and input synchronization make actual SCL rates lower than the named maximum. Each high delay starts after observed SCL-high, supporting bounded target clock stretching. The high/low pair already spans the nominal period, so satisfying a phase minimum cannot accidentally exceed the mode's maximum frequency. Repeated-START setup uses the longer LOW interval; STOP is an explicit SDA release while SCL is already high.

The current I2C examples are single-controller, seven-bit-address transactions. They do not implement multi-controller arbitration, 10-bit addressing, SMBus timing, or electrical qualification. The read example deliberately fits one received byte into the 64-word store; multi-byte reads are a separate firmware capacity exercise.

After HALT, STOP or fault, driven pins are released. UART TX and SPI CS need external pull-ups if their inactive high level must persist; SPI clock needs the appropriate idle bias if a connected device requires it while deselected. I2C already requires pull-ups. Both engines must use disjoint ownership masks when running concurrently.

The generic Y counter was introduced because X was already consumed by the eight-bit loop. Sharing one byte loop with a second counter reduced the three-byte I2C program sufficiently to fit the store; the corresponding synthesis ablation is tracked by the architecture/physical team. This is a workload-driven generic feature rather than an I2C opcode.

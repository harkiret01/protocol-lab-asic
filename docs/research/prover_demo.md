# Prover demo research record

- The UART, SPI, WS2812B and Fast-mode I²C judges use the published framing
  and timing rules traced in the existing firmware proof and protocol
  research. The demo ships their project contracts unchanged and uses the
  same digital peers. Timing-only comparisons reuse the timing and frame
  conditions in those judges and omit payload-value obligations. The
  original judges still run for every edit. [Firmware proof research](firmware_proof.md)
- The architecture's START-relative clocks and released outputs govern
  replay. The graph uses resolved pin levels, including the modeled pull
  and peer drives. The original program's trace illustrates one lawful
  response to the concrete witness. It cannot replace a contract that
  allows several clock schedules. [Architecture contract](../architecture.md)
- Mutation analysis motivated separate payload and timing defects. Reverse
  bit order must survive the timing-only checks and fail the full contract
  in each example. A short I²C SCL low interval, a late SPI edge, an extra
  clock in each UART cell and a short WS2812B pulse each falsify the narrower
  timing check. An assembly error or a clock limit supplies no successful
  proof. [Verification research](verification.md)

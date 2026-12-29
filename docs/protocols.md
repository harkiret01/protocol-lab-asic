# Firmware protocol evidence

Digital ISA model at 40 MHz. A case passes only if the firmware finishes, the independent monitor accepts the pin transaction and any expected FIFO result agrees. RTL results are pending.

| Protocol | Role | Rate | Words | Engines | External parts | Host prepares | Evidence | Limits |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Classical CAN base data frame | Transmit | 125 and 500 kbit/s | 105 each for checked-in frame | 1 | Logic-level transceiver on TXD0/RXD1, TXD recessive pull-up, CAN bus termination | ID and payload compiled into frame, CRC-15, stuffing, and firmware | Model, L1 off/on. Four IDs and DLC 0, 2, 8. ACK, no ACK, and arbitration loss. Corrupted ACK handling and late release rejected. | Host starts on an idle bus. Fixed timing with a 75% sample point. No resynchronization, retry, error frames, fault confinement, or post-arbitration bit-error checks other than ACK. |
| Classical CAN base data frame | Match and ACK incoming frame | 125 and 500 kbit/s | 139 each for checked-in frame | 1 | Same as TX | One approved ID and payload compiled into exact stuffed bit comparisons | Model, L1 off/on. Four IDs and DLC 0, 2, 8. ACK within 25 ns of nominal slot start under the modeled conditions. Invalid CRC delimiter receives no ACK. Missing ACK drive rejected. | One precompiled frame per run subject to 256-word capacity. Destination host already knows the payload. General receiver with runtime destuffing, CRC and payload return is pending. EOF is checked after ACK. |

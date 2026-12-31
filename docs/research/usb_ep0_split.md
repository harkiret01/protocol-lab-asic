# Two-engine endpoint zero

USB 2.0 §§7.1.7–7.1.13 and 8.2–8.5 determine the digital line states,
NRZI, bit stuffing, EOP, PID and CRC. Section 7.1.18.1 gives the device
turnaround window. Chapter 9 gives descriptor transfer order and status
semantics, including delayed SET_ADDRESS. The second host sequence models
the initial 64-byte descriptor request and repeat reset documented for
the Windows USB stack. [USB-IF specification](https://www.usb.org/document-library/usb-20-specification) · [Microsoft enumeration sequence](https://learn.microsoft.com/en-us/windows-hardware/drivers/usbcon/usb-device-enumeration)

The architecture contract and RTL show both lanes seeing the same
synchronized pad inputs. Timing follows the receiver's edge reanchoring
instead of accumulative open-loop sampling. The earlier receiver's
11-byte capture would exceed a single eight-byte FIFO during this
transaction, so the SETUP image shifts eight bytes and uses the remaining
wire time for framing checks. The token lane compares the two NRZI
suffix octets against constants, which checks the CRC5 and makes address
changes two instruction writes. The responder checks the fixed DATA1 ZLP
CRC on the wire. A host-installed packet occupies a fixed instruction
slot and stays installed until the host's ACK is observed. [Architecture contract](../architecture.md)

The falsification cases use CRC and PID errors in host waveforms and
stale data and missing STALL in device traces. A separate negative control
demonstrates the untreated SETUP CRC16 failure. The judges use pin
states, output enables and timestamps. Observed rejection reasons and
replay commands are in the device notes and verification scripts.

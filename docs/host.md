# Host protocol v1

SPI mode0, MSB first, exactly64bits per active-low CS. ui0=CS,ui1=SCLK,ui2=MOSI,uo0=MISO. The conservative digital contract requires each SCLK half-period at least8coreclocks, MOSI setup before each rising edge at least8clocks, and CS setup/hold plus inactive gap at least8clocks. CS falls/rises with SCLK low. These limits require physical validation; they are not measured pad specifications.

A command commits only when synchronized CS rises after exactly64sampled bits. Short/long frames have no command side effects and set sticky host_error(uo7). The response shifted out belongs to the preceding transaction; send PING to retrieve a final response. Data words are numeric32-bit values serialized big endian within the frame.

Command: opcode63:56,engine55:48(0or1),address47:32,payload31:0. Response: magicA5[63:56],status55:48,info47:32,data31:0. Status00=accepted,01=enginebusy,02=badopcode/argument,03=addressoutside,04=pinconflict,05=RXempty,06=TXfull,07=uninitializedinstruction,08=notrace. START acceptance does not imply eventual successful execution: read engine status.

|Opcode|Action|
|---|---|
|00|PING returns504c0001; info highbyte enginecount,lowbyte programwords|
|01|Write instruction at address while stopped|
|02|Read instruction while stopped; unloaded word returns07|
|03|Configure owner mask payload7:0 and open-drain subset15:8 while stopped; other bits zero. Reject ownership overlap|
|04|Start PC0; reset engine registers/fault, preserve FIFOs|
|05|Stop, cancel pending actions, release driven pins|
|06|Status address0=fault31:24,RXlevel23:16,TXlevel15:8,flags7:0;1=cyclecounter;2=OD15:8,owner7:0;3=PC;4=tracelevel|
|07|Push payload lowbyte to TX FIFO|
|08|Pop RX; returns PUSH-cycle timestamp31:8 and byte7:0|
|09|Clear host framing error|
|0A|Flush TX,RX,trace and loss indication while stopped|
|0B|Pop trace into stable snapshot, return low32|
|0C|Return snapshot high32 without popping|
|0D|Invalidate all program words while stopped before loading a new image|

Status flags:0=running,1=RXavailable,2=TXfull,3=tracefull,4=traceloss,5=host framing error. Others zero. uo1/2=running0/1;uo3/4=nonzero fault0/1;uo5/6=RXavailable0/1. The host error is readable over SPI as well as uo7.

Each engine has TX8bytes,RX8timestamped bytes,trace4records. Trace64 layout: timestamp63:40,kind39:36,flags35:32(bit0=earlier loss),physicalvalues31:24,OE23:16,eventdata15:8,reserved7:0. Full capture drops incoming events and sets sticky loss; it never stalls execution and is not continuous logic analysis. WAIT eventdata records sampled inputs. RX timestamps identify PUSH, not the original external edge.

At40MHz with8-clock half-periods, the digital sampling contract permits at most2.5MHz SCLK:39,062transactions/s before CS overhead. Two-part trace retrieval consumes two commands. Payload and trace share bandwidth; finite FIFOs cannot sustain indefinite faster traffic. Preloaded bursts and sustained streaming are distinct operating modes.

Load sequence: STOP,FLUSH,INVALIDATE,WRITE every word,READBACK and compare,CONFIG,preloadTX,START,poll/drain. HALT/STOP/fault release outputs; external bias is required where inactive high must persist. Reset invalidates programs/configuration. Separate input synchronizers require the stated setup/pulse/phase constraints; they do not create an atomic bus sample.

"""Configurable MicroPython SPI transport for an RP2350 host.

Supply pin numbers matching the actual board wiring. This module intentionally
does not guess a Tiny Tapeout board revision's GPIO mapping. The core clock must
already be supplied and stable at the documented design frequency.
"""
from machine import Pin, SPI
from time import sleep_us

class SpiTransport:
    def __init__(self,spi_id,sck_pin,mosi_pin,miso_pin,cs_pin,baudrate=1_000_000):
        if baudrate>1_000_000:
            raise ValueError("this conservative host adapter is capped at 1 MHz")
        self.cs=Pin(cs_pin,Pin.OUT,value=1)
        self.spi=SPI(spi_id,baudrate=baudrate,polarity=0,phase=0,bits=8,
                     firstbit=SPI.MSB,sck=Pin(sck_pin),mosi=Pin(mosi_pin),miso=Pin(miso_pin))

    def __call__(self,packet):
        if len(packet)!=8:raise ValueError("exactly eight bytes required")
        result=bytearray(8)
        sleep_us(1)
        self.cs.value(0)
        sleep_us(1)
        self.spi.write_readinto(packet,result)
        sleep_us(1)
        self.cs.value(1)
        sleep_us(1)
        return bytes(result)

def transact(transfer,opcode,engine=0,address=0,data=0):
    """Minimal MicroPython request helper; response status must be checked."""
    packet=((opcode<<56)|(engine<<48)|(address<<32)|data).to_bytes(8,"big")
    transfer(packet)
    response=transfer(bytes(8))
    if response[0]!=0xa5:raise ValueError("bad response magic")
    value=int.from_bytes(response,"big")
    return (value>>48)&255,(value>>32)&65535,value&0xffffffff

def require_ok(transfer,opcode,engine=0,address=0,data=0):
    status,info,result=transact(transfer,opcode,engine,address,data)
    if status:raise RuntimeError("host command failed, status=%d"%status)
    return info,result

def load(transfer,engine,words,owner=0,open_drain=0):
    """Stop, invalidate, load and verify a numeric word list, then configure pins."""
    if any(type(word) is not int or not 0<=word<1<<32 for word in words):
        raise ValueError("every instruction must be an unsigned 32-bit integer")
    info,version=require_ok(transfer,0)
    if version!=0x504c0001:raise RuntimeError("unsupported host version")
    if engine not in range(info>>8):raise ValueError("invalid engine")
    capacity=(info&255) or 256
    if not 0<len(words)<=capacity:raise ValueError("program does not fit store")
    if not 0<=owner<256 or not 0<=open_drain<256 or open_drain&~owner:
        raise ValueError("invalid pin masks")
    for op in (5,10,13):require_ok(transfer,op,engine)
    for address,word in enumerate(words):
        if not 0<=word<1<<32:raise ValueError("invalid instruction word")
        require_ok(transfer,1,engine,address,word)
    for address,word in enumerate(words):
        _,actual=require_ok(transfer,2,engine,address)
        if actual!=word:raise RuntimeError("program readback differs at %d"%address)
    require_ok(transfer,3,engine,data=owner|(open_drain<<8))

"""Host v1 codec and transport-independent loader.

Pass a callable transfer(bytes[8])->bytes[8] that performs exactly one CS-framed
SPI mode-0 exchange and observes docs/host.md setup/hold requirements.
"""
from __future__ import annotations
from dataclasses import dataclass
import time

CAP_L1 = 1 << 0

STATUS = {0:"accepted",1:"engine busy",2:"bad opcode/argument",3:"address outside store",
          4:"pin conflict",5:"RX empty",6:"TX full",7:"uninitialized instruction",8:"no trace"}

def command(op,engine=0,address=0,data=0):
    for name,val,limit in (("opcode",op,256),("engine",engine,2),("address",address,65536),("data",data,1<<32)):
        if type(val) is not int or not 0<=val<limit:
            raise ValueError(f"invalid {name}: {val}")
    return ((op<<56)|(engine<<48)|(address<<32)|data).to_bytes(8,"big")

@dataclass(frozen=True)
class Response:
    status:int
    info:int
    data:int

    @classmethod
    def decode(cls,raw):
        if len(raw)!=8 or raw[0]!=0xa5:
            raise ValueError("invalid host response length/magic")
        val=int.from_bytes(raw,"big")
        return cls((val>>48)&255,(val>>32)&65535,val&0xffffffff)

    def require_ok(self):
        if self.status:
            raise RuntimeError(STATUS.get(self.status,f"unknown status {self.status}"))
        return self

class ProtocolLab:
    def __init__(self,transfer):
        self.transfer=transfer

    def batch(self,commands):
        """N commands require N+1 frames; the final PING retrieves the last reply."""
        commands=list(commands)
        if not commands:return []
        replies=[]
        self.transfer(commands[0]) # The initial reply belongs to an earlier transaction.
        for packet in commands[1:]+[command(0)]:
            replies.append(Response.decode(self.transfer(packet)))
        return replies

    def request(self,op,engine=0,address=0,data=0,check=True):
        reply=self.batch([command(op,engine,address,data)])[0]
        return reply.require_ok() if check else reply

    def identify(self):
        r=self.request(0)
        if r.data!=0x504c0001: raise RuntimeError("unsupported Protocol Lab host/ISA version")
        return {"engines":r.info>>8,"program_words":(r.info&255) or 256,"version":r.data}

    def capabilities(self):
        """Return capability bits; original v1 devices advertise no extension."""
        reply = self.request(6, address=5, check=False)
        return 0 if reply.status == 2 else reply.require_ok().data

    def set_l1(self, engine, enabled):
        """Configure L1 while stopped. The lane samples it at its next START."""
        if type(enabled) is not bool:
            raise ValueError("enabled must be a bool")
        self.request(0x0e, engine, data=int(enabled))

    def get_l1(self, engine):
        """Return the lane's configured L1 mode."""
        return bool(self.request(6, engine, address=6).data & 1)

    def stop(self,engine):self.request(5,engine)
    def start(self,engine):self.request(4,engine)
    def flush(self,engine):self.request(10,engine)
    def status(self,engine):
        value=self.request(6,engine).data
        return {"fault":value>>24,"rx_level":(value>>16)&255,"tx_level":(value>>8)&255,
                "running":bool(value&1),"rx_available":bool(value&2),"tx_full":bool(value&4),
                "trace_full":bool(value&8),"trace_loss":bool(value&16),"host_error":bool(value&32)}

    def load(self,engine,words,owner=0,open_drain=0):
        words=list(words)
        if any(type(w) is not int or not 0<=w<1<<32 for w in words):
            raise ValueError("every instruction must be an unsigned 32-bit integer")
        capacity=self.identify()["program_words"]
        if not words or len(words)>capacity:raise ValueError(f"program must contain 1..{capacity} words")
        if not 0<=owner<256 or not 0<=open_drain<256 or open_drain&~owner:
            raise ValueError("open-drain mask must be a subset of owned pins")
        self.stop(engine);self.flush(engine);self.request(13,engine)
        replies=self.batch(command(1,engine,i,w) for i,w in enumerate(words))
        for r in replies:r.require_ok()
        replies=self.batch(command(2,engine,i) for i in range(len(words)))
        for i,(r,w) in enumerate(zip(replies,words)):
            r.require_ok()
            if r.data!=w:raise RuntimeError(f"instruction readback differs at word {i}")
        self.request(3,engine,data=owner|(open_drain<<8))

    def preload(self,engine,data):
        payload=list(data)
        if len(payload)>8:raise ValueError("preload burst exceeds eight-byte TX FIFO")
        for r in self.batch(command(7,engine,data=byte) for byte in payload):r.require_ok()

    def receive(self,engine):
        reply=self.request(8,engine,check=False)
        if reply.status==5:return None
        reply.require_ok()
        return {"push_time":reply.data>>8,"byte":reply.data&255}

    def trace(self,engine):
        low=self.request(11,engine,check=False)
        if low.status==8:return None
        low.require_ok();high=self.request(12,engine)
        v=(high.data<<32)|low.data
        return {"time":v>>40,"kind":(v>>36)&15,"earlier_loss":bool(v&(1<<32)),
                "pins":(v>>24)&255,"oe":(v>>16)&255,"data":(v>>8)&255}

    def wait_done(self,engine,timeout=1.0,poll_interval=0.001):
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            s=self.status(engine)
            if not s["running"]:
                if s["fault"]:raise RuntimeError(f"engine fault {s['fault']}")
                return s
            time.sleep(poll_interval)
        raise TimeoutError("host polling deadline expired; inspect status before retrying")

#!/usr/bin/env python3
"""Executable checks for encoding, conservative analysis, model and host framing."""
import json
from pathlib import Path
import sys
import unittest
from plasm import assemble,decode,disassemble,AssemblyError
from plmodel import Machine
from timing_check import analyze

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"host"))
from protocol_lab import command,Response,ProtocolLab

class EncodingTests(unittest.TestCase):
    def test_all_examples_round_trip(self):
        for path in sorted((ROOT/"programs").glob("*.plasm")):
            words,listing=assemble(path.read_text())
            self.assertEqual(words,assemble("\n".join(disassemble(w) for w in words))[0],path.name)
            expected=json.loads(path.with_suffix(".json").read_text())
            self.assertEqual(len(words),expected["words"])
            self.assertEqual(words,[int(x,16) for x in path.with_suffix(".hex").read_text().splitlines()][:len(words)])

    def test_reject_bad_input(self):
        for source in ("DELAY 0","PULL 0","WAIT RISE, 8, 10","LDI X, 256",
                       "OUT SIDEWAYS, 0","JMP 64","LDI X, __import__('os')",
                       "foo: NOP\nfoo: HALT",".equ a 1\n.equ a 2","NOP 1","JMP"):
            with self.subTest(source=source),self.assertRaises(AssemblyError):assemble(source)
        with self.assertRaises(AssemblyError):assemble("\n".join(["NOP"]*65))
        for word in (0x00000001,0x20800000,0x30000008,0x57000000,0x60800001,0x90000000):
            with self.subTest(word=word),self.assertRaises(AssemblyError):decode(word)

    def test_labels_and_constants(self):
        words,listing=assemble(".equ N 3+5\nLDI Y, N\nloop: NOP\nJMP YLOOP, loop\nHALT")
        self.assertEqual(words,[0x23000008,0xf0000000,0x56000001,0])
        self.assertEqual(listing["symbols"]["loop"],1)

class TimingTests(unittest.TestCase):
    def test_missing_assumptions_unproven(self):
        words=assemble("PULL 10\nHALT")[0]
        self.assertEqual(analyze(words)["status"],"unproven")
        self.assertEqual(analyze(words,tx_ready_max=0)["cycles_max"],4)
        self.assertEqual(analyze(assemble("PUSH\nHALT")[0])["status"],"unproven")

    def test_late_deadline_rejected(self):
        words=assemble("MARK\nNOP\nSTAGE 1, 1, 1\nCOMMIT_AT 5\nHALT")[0]
        report=analyze(words)
        self.assertEqual(report["status"],"error")
        self.assertIn("arrives",report["issues"][0]["message"])

    def test_unbounded_loop_not_proved(self):
        self.assertEqual(analyze(assemble("again: JMP again")[0],max_steps=16)["status"],"unproven")

    def test_physical_address_limit(self):
        self.assertEqual(analyze([0xf0000000]*64+[0],aw=6)["status"],"error")
        for aw in (0,17,True):
            with self.subTest(aw=aw),self.assertRaises(AssemblyError):analyze([0],aw=aw)

    def test_same_edge_fault_supersedes_event(self):
        m=Machine([0]*63+[0x10010101]);m.step(start=True,start_pc=63)
        m.step();m.step()
        self.assertEqual(m.fault,2)
        self.assertEqual(len(m.events),1)
        self.assertEqual((m.events[0].kind,m.events[0].oe),(15,0))
        self.assertEqual(m.pins,0)
        for word in (0x80000000,0x90000010,0xc0010101,0x70000010):
            m=Machine([0]*63+[word]);m.tx.append(0xa5)
            m.step(start=True,start_pc=63);m.step();m.step()
            self.assertEqual(m.fault,2)
            self.assertEqual(list(m.tx),[0xa5]);self.assertEqual(m.rx,[])
            self.assertIsNone(m.pending);self.assertIsNone(m.staged)

    def test_nested_loops_and_unknown_branch(self):
        words=assemble("LDI Y, 2\nouter: LDI X, 3\ninner: NOP\nJMP LOOP, inner\nJMP YLOOP, outer\nHALT")[0]
        report=analyze(words)
        self.assertEqual(report["status"],"bounded_under_assumptions")
        m=Machine(words);m.run()
        self.assertEqual(report["cycles_max"],m.events[-1].cycle)
        words=assemble("JMP PINHIGH, 0, late\nHALT\nlate: MARK\nNOP\nWAIT_AT 1\nHALT")[0]
        self.assertEqual(analyze(words)["status"],"error")

    def test_protocol_paths(self):
        for name in ("uart_tx", "spi_mode0","spi_mode1","spi_mode2","spi_mode3","i2c_write_100k","i2c_read_100k"):
            words=assemble((ROOT/"programs"/f"{name}.plasm").read_text())[0]
            report=analyze(words,tx_ready_max=0,wait_ready_max=1000,rx_space=True)
            self.assertEqual(report["status"],"bounded_under_assumptions",(name,report))

class ModelTests(unittest.TestCase):
    def test_commit_exact_and_wrap(self):
        words=assemble("MARK\nSTAGE 1, 1, 1\nCOMMIT_AT 10\nHALT")[0]
        for base in (0,0xfffffa):
            m=Machine(words,time_base=base);m.run()
            update=[e for e in m.events if e.kind==1][0]
            self.assertEqual(update.cycle,12)
            self.assertEqual(update.time,(12+base)&0xffffff)
            self.assertEqual(m.fault,0)
            self.assertEqual(m.oe,0)

    def test_timeout_tie_and_prearm_edge(self):
        words=assemble("WAIT RISE, 0, 5\nHALT")[0]
        m=Machine(words);m.run(pins=lambda m:1 if m.cycle>=7 else 0)
        self.assertEqual(m.fault,0)
        self.assertEqual(m.events[0].time,7)
        m=Machine(words);m.run(pins=lambda m:1)
        self.assertEqual(m.fault,4)

    def test_stop_cancels_event(self):
        words=assemble("STAGE 1, 1, 1\nCOMMIT_AT 100\nHALT")[0]
        m=Machine(words);m.step(start=True)
        for _ in range(10):m.step()
        m.step(stop=True)
        for _ in range(100):m.step()
        self.assertFalse(any(e.kind==1 for e in m.events))
        self.assertEqual(m.oe,0)

    def test_uart_all_bytes(self):
        words=assemble((ROOT/"programs"/"uart_tx.plasm").read_text())[0]
        for byte in range(256):
            m=Machine(words,owner=1);m.run(tx=[byte],max_cycles=4000)
            self.assertEqual(m.fault,0)
            edges=[e for e in m.events if e.kind in (1,5)]
            start=next(e.cycle for e in edges if e.oe&1 and not e.pins&1)
            for bit in range(10):
                sample=start+bit*347+173
                e=max((e for e in edges if e.cycle<=sample),key=lambda e:e.cycle)
                wire=(e.pins&1) if e.oe&1 else 1
                expected=0 if bit==0 else 1 if bit==9 else (byte>>(bit-1))&1
                self.assertEqual(wire,expected,(byte,bit))

    def test_uart_receive(self):
        words=assemble((ROOT/"programs"/"uart_rx.plasm").read_text())[0]
        for byte in range(256):
            def pins(m):
                index=(m.cycle-50)//347
                return 1 if index<0 or index>=9 else 0 if index==0 else (byte>>(index-1))&1
            m=Machine(words,owner=0);m.run(pins=pins,max_cycles=4000)
            self.assertEqual([b for _,b in m.rx],[byte,0])

class HostTests(unittest.TestCase):
    def test_frame_endianness(self):
        self.assertEqual(command(1,1,0x1234,0xdeadbeef).hex(),"01011234deadbeef")
        self.assertEqual(Response.decode(bytes.fromhex("a5000240504c0001")),Response(0,0x240,0x504c0001))
        with self.assertRaises(ValueError):command(1,2)
        with self.assertRaises(ValueError):Response.decode(bytes(8))

    def test_pipeline_and_loader(self):
        class Peer:
            def __init__(self):self.reply=bytes.fromhex("a500000000000000");self.mem={};self.operations=[]
            def __call__(self,packet):
                old=self.reply;v=int.from_bytes(packet,"big");op=v>>56;eng=(v>>48)&255;addr=(v>>32)&65535;data=v&0xffffffff
                self.operations.append(op)
                if op==0:info=0x240;result=0x504c0001
                else:
                    info=0;result=0
                    if op==13:self.mem.clear()
                    if op==1:self.mem[addr]=data
                    if op==2:result=self.mem[addr]
                self.reply=((0xa5<<56)|(info<<32)|result).to_bytes(8,"big")
                return old
        peer=Peer();host=ProtocolLab(peer)
        host.load(0,[0x21000008,0],owner=1)
        self.assertEqual(peer.mem,{0:0x21000008,1:0})
        self.assertLess(peer.operations.index(13),peer.operations.index(1))

if __name__=="__main__":unittest.main(verbosity=2)

#!/usr/bin/env python3
"""Protocol Lab ISA assembler/disassembler. Python standard library only."""
from __future__ import annotations
import argparse
import ast
import json
import re
from pathlib import Path

REGS = {"OSR": 0, "X": 1, "ISR": 2, "Y": 3}
CONDS = {"ALWAYS": 0, "LOOP": 1, "PINLOW": 2, "PINHIGH": 3,
         "ZERO": 4, "NONZERO": 5, "YLOOP": 6}
MODES = {"LOW": 0, "HIGH": 1, "RISE": 2, "FALL": 3}
OPNAMES = ["HALT", "PINS", "LDI", "OUT", "IN", "JMP", "DELAY", "WAIT",
           "PUSH", "PULL", "MARK", "WAIT_AT", "STAGE", "COMMIT_AT", "SAMPLE", "NOP"]
DEFAULT_AW = 8

# Fields are listed from least to most significant in the 24-bit payload.
RECEIVER_FORMATS = {
    0xf9: ("RXLINE", ("code", 2), ("invert", 1), ("pin", 3), ("pair", 3),
           ("step", 11), ("seed", 4)),
    0xfa: ("RXSYNC", ("pattern", 16), ("length", 5), ("gain", 2)),
    0xfb: ("RXPOLY", ("width", 6)),
    0xfc: ("RXINIT",),
    0xfd: ("RXRES",),
    0xfe: ("RXFRAME", ("end", 2), ("stuff", 2), ("run", 4),
           ("msb", 1), ("target", 15)),
    0xff: ("RXIN", ("window", 8), ("timeout", 16)),
}


class AssemblyError(ValueError):
    pass

def validate_aw(aw):
    if type(aw) is not int or not 1 <= aw <= 16:
        raise AssemblyError("address width must be an integer in 1..16")

def number(expr: str, symbols: dict[str, int]) -> int:
    """Evaluate integer constants with a deliberately small expression grammar."""
    def ev(node):
        if isinstance(node, ast.Constant) and type(node.value) is int:
            return node.value
        if isinstance(node, ast.Name) and node.id in symbols:
            return symbols[node.id]
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub, ast.Invert)):
            val = ev(node.operand)
            return val if isinstance(node.op, ast.UAdd) else -val if isinstance(node.op, ast.USub) else ~val
        if isinstance(node, ast.BinOp):
            a, b = ev(node.left), ev(node.right)
            ops = {ast.Add: lambda: a+b, ast.Sub: lambda: a-b, ast.Mult: lambda: a*b,
                   ast.FloorDiv: lambda: a//b, ast.Mod: lambda: a%b,
                   ast.LShift: lambda: a << b, ast.RShift: lambda: a >> b,
                   ast.BitOr: lambda: a|b, ast.BitAnd: lambda: a&b, ast.BitXor: lambda: a^b}
            if type(node.op) in ops:
                if isinstance(node.op, (ast.LShift, ast.RShift)) and not 0 <= b <= 63:
                    raise AssemblyError("shift count must be 0..63")
                return ops[type(node.op)]()
        raise AssemblyError(f"unsupported or undefined expression: {expr}")
    try:
        return ev(ast.parse(expr, mode="eval").body)
    except (SyntaxError, ZeroDivisionError) as exc:
        raise AssemblyError(f"invalid expression {expr}: {exc}") from exc

def bounded(val, bits, what):
    if not 0 <= val < (1 << bits):
        raise AssemblyError(f"{what} must be 0..{(1<<bits)-1}, got {val}")
    return val

def decode_receiver(word):
    name, *fields = RECEIVER_FORMATS[word >> 24]
    result = {"op": name, "word": word}
    payload = word & 0xffffff
    for name, bits in fields:
        result[name] = payload & ((1 << bits) - 1)
        payload >>= bits
    if payload:
        raise AssemblyError("reserved Receiver bits set")
    op = result["op"]
    legal = {
        "RXLINE": lambda: result["code"] < 3 and 0 < result["step"] <= 1024,
        "RXSYNC": lambda: 0 < result["length"] <= 16,
        "RXPOLY": lambda: result["width"] <= 32,
        "RXFRAME": lambda: result["end"] < 3 and result["stuff"] < 3 and
        bool(result["run"]) == bool(result["stuff"]) and
        bool(result["target"]) == (result["end"] != 2),
        "RXIN": lambda: result["timeout"] != 0,
    }
    if op in legal and not legal[op]():
        raise AssemblyError(f"illegal {op} fields")
    return result


def encode(mnemonic: str, args: list[str], symbols=None, aw=DEFAULT_AW) -> int:
    validate_aw(aw)
    symbols = symbols or {}
    op = mnemonic.upper()
    n = lambda x: number(x, symbols)
    def argc(count):
        if len(args) != count:
            raise AssemblyError(f"{op} expects {count} operands, got {len(args)}")
    if op == ".WORD":
        argc(1)
        return bounded(n(args[0]), 32, "word")
    if op == "MOV":
        argc(2)
        if [arg.upper() for arg in args] != ["OSR", "ISR"]:
            raise AssemblyError("MOV supports only OSR, ISR")
        return 0xf1000000
    if op == "XOR":
        argc(2)
        if args[0].upper() != "ISR":
            raise AssemblyError("XOR destination must be ISR")
        return 0xf2000000 | bounded(n(args[1]), 8, "immediate")
    if op == "SYMCFG":
        argc(4)
        index, mask, value, enable = [bounded(n(arg), bits, name)
            for arg, bits, name in zip(args, (2, 8, 8, 8), ("index", "mask", "value", "enable"))]
        if (value | enable) & ~mask:
            raise AssemblyError("symbol value and enable must be subsets of mask")
        return ((0xf3 + index) << 24) | (mask << 16) | (value << 8) | enable
    if op == "SYMDIV":
        argc(1)
        ticks = bounded(n(args[0]), 16, "symbol ticks")
        if not ticks:
            raise AssemblyError("symbol divisor must be positive")
        return 0xf7000000 | ticks
    if op == "SYMOUT":
        argc(1)
        count = bounded(n(args[0]), 12, "symbol count")
        if not count:
            raise AssemblyError("symbol count must be positive")
        return 0xf8000000 | count
    for prefix, (name, *fields) in RECEIVER_FORMATS.items():
        if op == name:
            argc(len(fields))
            word = prefix << 24
            shift = 0
            for arg, (field, bits) in zip(args, fields):
                word |= bounded(n(arg), bits, field) << shift
                shift += bits
            decode_receiver(word)
            return word
    if op not in OPNAMES:
        raise AssemblyError(f"unknown instruction {op}")
    code = OPNAMES.index(op) << 28
    if op in ("HALT", "PUSH", "MARK", "SAMPLE", "NOP"):
        argc(0)
    elif op in ("PINS", "STAGE"):
        argc(3)
        code |= bounded(n(args[0]), 8, "mask") << 16
        code |= bounded(n(args[1]), 8, "value") << 8
        code |= bounded(n(args[2]), 8, "enable")
    elif op == "LDI":
        argc(2)
        if args[0].upper() not in REGS:
            raise AssemblyError("LDI register must be OSR, X, ISR or Y")
        code |= REGS[args[0].upper()] << 24 | bounded(n(args[1]), 8, "immediate")
    elif op in ("OUT", "IN"):
        argc(2)
        if args[0].upper() not in ("LSB", "MSB"):
            raise AssemblyError("shift order must be LSB or MSB")
        code |= (args[0].upper() == "MSB") << 27 | bounded(n(args[1]), 3, "pin")
    elif op == "JMP":
        if not args:
            raise AssemblyError("JMP requires a target")
        if len(args) == 1:
            args = ["ALWAYS", args[0]]
        cond = args[0].upper()
        if cond not in CONDS:
            raise AssemblyError(f"unknown branch condition {cond}")
        argc(3 if cond in ("PINLOW", "PINHIGH") else 2)
        code |= CONDS[cond] << 24
        if len(args) == 3:
            code |= bounded(n(args[1]), 3, "pin") << 21
        code |= bounded(n(args[-1]), aw, "branch address")
    elif op == "WAIT":
        argc(3)
        if args[0].upper() not in MODES:
            raise AssemblyError("WAIT mode must be LOW, HIGH, RISE or FALL")
        ticks = bounded(n(args[2]), 23, "timeout")
        if not ticks:
            raise AssemblyError("zero timeout is not an infinite wait")
        code |= MODES[args[0].upper()] << 26 | bounded(n(args[1]), 3, "pin") << 23 | ticks
    else:
        argc(1)
        ticks = bounded(n(args[0]), 23, "interval")
        if not ticks:
            raise AssemblyError("interval must be positive")
        code |= ticks
    return code

def decode(word: int, aw=DEFAULT_AW, *, shifter=False, receiver=False) -> dict:
    """Validate an instruction for the selected lane mode."""
    validate_aw(aw)
    bounded(word, 32, "word")
    op = word >> 28
    d = {"op": OPNAMES[op], "word": word}
    allowed = 0xf0000000
    if op in (1, 12):
        allowed |= 0x00ffffff
        d.update(mask=(word>>16)&255, value=(word>>8)&255, enable=word&255)
    elif op == 2:
        allowed |= 0x030000ff
        d.update(reg=(word>>24)&3, value=word&255)
    elif op in (3, 4):
        allowed |= 0x08000007
        d.update(msb=bool(word & 0x08000000), pin=word&7)
    elif op == 5:
        allowed |= 0x0fe00000 | ((1<<aw)-1)
        cond, pin = (word>>24)&15, (word>>21)&7
        if cond > 6 or (cond not in (2,3) and pin):
            raise AssemblyError("illegal branch condition/pin field")
        d.update(cond=cond, pin=pin, target=word&((1<<aw)-1))
    elif op == 7:
        allowed = 0xffffffff
        d.update(mode=(word>>26)&3, pin=(word>>23)&7, ticks=word&0x7fffff)
    elif op in (6, 9, 11, 13):
        allowed |= 0x007fffff
        d["ticks"] = word&0x7fffff
    elif op == 15:
        subop=(word>>24)&15
        if subop==1:
            allowed|=0x01000000
            d["op"]="MOV"
        elif subop==2:
            allowed|=0x020000ff
            d.update(op="XOR",value=word&255)
        elif shifter and 3 <= subop <= 6:
            allowed = 0xffffffff
            mask, value, enable = (word >> 16) & 255, (word >> 8) & 255, word & 255
            if (value | enable) & ~mask:
                raise AssemblyError("symbol value and enable must be subsets of mask")
            d.update(op="SYMCFG", index=subop-3, mask=mask, value=value, enable=enable)
        elif shifter and subop == 7:
            allowed |= 0x0700ffff
            ticks = word & 65535
            if not ticks:
                raise AssemblyError("symbol divisor must be positive")
            d.update(op="SYMDIV", ticks=ticks)
        elif shifter and subop == 8:
            allowed |= 0x08000fff
            count = word & 4095
            if not count:
                raise AssemblyError("symbol count must be positive")
            d.update(op="SYMOUT", count=count)
        elif receiver and subop >= 9:
            return decode_receiver(word)
        elif subop!=0:
            raise AssemblyError("illegal opcode F suboperation")
    if word & ~allowed:
        raise AssemblyError(f"reserved bits set in 0x{word:08x}")
    if "ticks" in d and not d["ticks"]:
        raise AssemblyError("zero interval")
    return d

def disassemble(word, aw=DEFAULT_AW, *, raw_words=True):
    validate_aw(aw)
    bounded(word, 32, "word")
    try:
        d = decode(word, aw, shifter=True, receiver=True)
    except AssemblyError:
        if not raw_words:
            raise
        return f".word 0x{word:08x}"
    op = d["op"]
    if word >> 24 in RECEIVER_FORMATS:
        fields = RECEIVER_FORMATS[word >> 24][1:]
        return " ".join(filter(None, (op, ", ".join(str(d[name]) for name, _ in fields))))
    if op == "MOV":
        return "MOV OSR, ISR"
    if op == "XOR":
        return f"XOR ISR, 0x{d['value']:02x}"
    if op == "SYMCFG":
        return f"SYMCFG {d['index']}, {d['mask']}, {d['value']}, {d['enable']}"
    if op == "SYMOUT":
        return f"SYMOUT {d['count']}"
    if op in ("PINS", "STAGE"):
        return f"{op} 0x{d['mask']:02x}, 0x{d['value']:02x}, 0x{d['enable']:02x}"
    if op == "LDI":
        return f"LDI {list(REGS)[d['reg']]}, 0x{d['value']:02x}"
    if op in ("IN", "OUT"):
        return f"{op} {'MSB' if d['msb'] else 'LSB'}, {d['pin']}"
    if op == "JMP":
        cond = list(CONDS)[d['cond']]
        extra = f"{d['pin']}, " if d['cond'] in (2,3) else ""
        return f"JMP {cond}, {extra}{d['target']}"
    if op == "WAIT":
        return f"WAIT {list(MODES)[d['mode']]}, {d['pin']}, {d['ticks']}"
    return f"{op} {d['ticks']}" if "ticks" in d else op

def assemble(text: str, aw=DEFAULT_AW):
    validate_aw(aw)
    symbols, lines = {}, []
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = re.split(r"[;#]", raw, maxsplit=1)[0].strip()
        if not line:
            continue
        if ":" in line:
            label, line = line.split(":", 1)
            label = label.strip()
            if not re.fullmatch(r"[A-Za-z_]\w*", label) or label in symbols:
                raise AssemblyError(f"line {lineno}: invalid/duplicate label {label}")
            symbols[label] = len(lines)
            line = line.strip()
            if not line:
                continue
        parts = line.split(None, 1)
        op, operands = parts[0], parts[1] if len(parts)>1 else ""
        if op.lower() == ".equ":
            eq = operands.replace(",", " ", 1).split(None, 1)
            if len(eq) != 2 or not re.fullmatch(r"[A-Za-z_]\w*", eq[0]) or eq[0] in symbols:
                raise AssemblyError(f"line {lineno}: invalid/duplicate constant")
            symbols[eq[0]] = number(eq[1], symbols)
            continue
        args = [s.strip() for s in operands.split(",")] if operands else []
        lines.append((lineno, op, args, raw))
    if len(lines) > (1<<aw):
        raise AssemblyError(f"program has {len(lines)} words; store holds {1<<aw}")
    words, listing = [], []
    for lineno, op, args, raw in lines:
        try:
            word = encode(op, args, symbols, aw)
        except AssemblyError as exc:
            raise AssemblyError(f"line {lineno}: {exc}") from exc
        listing.append({"address":len(words), "word":f"{word:08x}", "line":lineno, "source":raw})
        words.append(word)
    return words, {"symbols":symbols, "listing":listing, "words":len(words), "address_width":aw}

def read_hex(path):
    return [int(re.split(r"[;#]", line)[0].strip(),16) for line in Path(path).read_text().splitlines()
            if re.split(r"[;#]",line)[0].strip()]

def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    a = sub.add_parser("asm"); a.add_argument("source", type=Path); a.add_argument("-o", "--output", type=Path, required=True)
    a.add_argument("--aw",type=int,default=DEFAULT_AW); a.add_argument("--pad",type=int,default=0); a.add_argument("--listing",type=Path)
    d = sub.add_parser("dis"); d.add_argument("hex",type=Path); d.add_argument("--aw",type=int,default=DEFAULT_AW)
    args = p.parse_args()
    try:
        if args.command == "asm":
            words, listing = assemble(args.source.read_text(), args.aw)
            if args.pad and not len(words) <= args.pad <= 1<<args.aw:
                raise AssemblyError("padding must fit store and contain all instructions")
            output = words + [0]*max(0,args.pad-len(words))
            args.output.parent.mkdir(parents=True,exist_ok=True)
            args.output.write_text("".join(f"{w:08x}\n" for w in output),encoding="ascii")
            if args.listing:
                args.listing.write_text(json.dumps(listing,indent=2)+"\n")
            print(f"assembled {len(words)} words ({len(words)*4} bytes)")
        else:
            packed_words = 0
            for addr,word in enumerate(read_hex(args.hex)):
                if packed_words:
                    print(f"{addr:02x}: {word:08x}  .word 0x{word:08x}")
                    packed_words -= 1
                    continue
                try:
                    text = disassemble(word,args.aw,raw_words=False)
                    if word >> 24 == 0xf8:
                        packed_words = ((word & 4095) + 15) // 16
                except AssemblyError as exc: text=f".word 0x{word:08x} ; ILLEGAL: {exc}"
                print(f"{addr:02x}: {word:08x}  {text}")
    except (AssemblyError,OSError) as exc:
        p.exit(1, f"error: {exc}\n")

if __name__ == "__main__":
    main()

"""Read a conservative subset of CMSIS device declarations. Never run a preprocessor or eval input."""
import ast
from collections import defaultdict
import operator
from pathlib import Path
import re

from inventory import c_source, checked_file, digest, license_info, require

OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.LShift: operator.lshift,
       ast.RShift: operator.rshift, ast.BitOr: operator.or_, ast.BitAnd: operator.and_, ast.Mult: operator.mul}


class Constants:
    def __init__(self, source):
        matches = re.findall(r"(?m)^[ \t]*#\s*define[ \t]+(\w+)[ \t]+([^\r\n]+)", source)
        self.expr, self.cache = {}, {}
        for key, expr in matches:
            # Different #if branches without a unique definition are not a constant.
            value = re.sub(r"\s+", " ", expr.strip())
            self.expr[key] = value if self.expr.get(key, value) == value else None

    def number(self, key, seen=()):
        if key in self.cache:
            return self.cache[key]
        expr = self.expr.get(key)
        if expr is None or key in seen or len(seen) >= 18 or len(expr) > 256:
            return None
        value = self.expression(expr, (*seen, key))
        self.cache[key] = value
        return value

    def expression(self, expr, seen=()):
        text = re.sub(r"\b(0[xX][\da-fA-F]+|\d+)[uUlL]+\b", r"\1", expr)
        text = re.sub(r"\((?:uint32_t|uint16_t|uint8_t|unsigned long)\)", "", text).strip()
        if not re.fullmatch(r"[a-zA-Z_0-9 ()+*<>|&-]{1,256}", text):
            return None

        def value(node):
            if isinstance(node, ast.Constant) and type(node.value) is int:
                n = node.value
            elif isinstance(node, ast.Name):
                n = self.number(node.id, seen)
            elif isinstance(node, ast.BinOp) and type(node.op) in OPS:
                a, b = value(node.left), value(node.right)
                if isinstance(node.op, (ast.LShift, ast.RShift)) and b > 31:
                    raise ValueError
                n = OPS[type(node.op)](a, b)
            else:
                raise ValueError
            if n is None or not 0 <= n < 2**32:
                raise ValueError
            return n
        try:
            return value(ast.parse(text, mode="eval").body)
        except (ValueError, SyntaxError, RecursionError, OverflowError):
            return None


def structs(text):
    """Only plain, aligned CMSIS fields. Reject unions, nested types and expression-sized arrays."""
    output, sizes = {}, {}
    for body, kind in re.findall(r"typedef\s+struct\s*\{([^{}]+)\}\s*(\w+?)_?TypeDef\s*;", text):
        offset, alignment, table = 0, 1, {}
        for declaration in filter(None, map(str.strip, body.split(";"))):
            m = re.fullmatch(r"(?:(__IO|__I|__O|__IOM|__IM|__OM|volatile)\s+)?"
                             r"uint(32|16|8)_t\s+(\w+)(?:\s*\[\s*(\d+)\s*\])?", declaration)
            if not m:
                composite = re.fullmatch(r"(\w+?)_?TypeDef\s+(\w+)(?:\[(\d+)\])?", declaration)
                if composite is None or composite[1] not in sizes:
                    break
                member, prefix, count = composite.groups()
                stride, align = sizes[member]
                count = int(count or 1)
                if not 1 <= count <= 32 or len(table) + count * len(output[member]) > 1024:
                    break
                offset = (offset + align - 1) // align * align
                alignment = max(alignment, align)
                for i in range(count):
                    for key, reg in output[member].items():
                        name = f"{prefix}{i}_{key}" if count > 1 else prefix + "_" + key
                        table[name] = dict(reg, offset=offset + stride*i + reg["offset"])
                offset += stride * count
                continue
            qualifier, bits, name, count = m.groups()
            width, length = int(bits) // 8, int(count or 1)
            if not 1 <= length <= 65536 or name in table:
                break
            offset = (offset + width - 1) // width * width
            alignment = max(alignment, width)
            if not name.startswith("RESERVED"):
                table[name] = dict(offset=offset, bits=int(bits), count=length,
                                   access={"__I": "read-only", "__O": "write-only", "__IM": "read-only",
                                           "__OM": "write-only"}.get(qualifier, "read-write"))
            offset += width * length
        else:
            if kind in output and output[kind] != table:
                output[kind] = {}
                sizes.pop(kind, None)
            else:
                output[kind] = table
                sizes[kind] = ((offset + alignment - 1) // alignment * alignment, alignment)
    return output


def primary_text(text, primary):
    """Select only the explicit primary-core branches in the reviewed ST headers.

    Do not guess other preprocessor expressions or run a C compiler. Leave
    unrelated blocks intact. The recorded digest is over the original bytes.
    """
    choices = {"CORE_CM0PLUS":False, "CORE_CM4":primary=="cm4", "CORE_CM7":primary=="cm7"}
    require(primary in ("cm4", "cm7"), "unrecognized primary core")
    out, frames, active = [], [], True
    for line in text.splitlines(keepends=True):
        match = re.match(r"\s*#\s*(ifdef|ifndef|if|elif|else|endif)\b(.*)",line)
        if not match:
            if active:
                out.append(line)
            continue
        op, expr = match[1], match[2].strip()
        if op in ("if","ifdef","ifndef"):
            select = None
            if "CORE_CM" in expr:
                token = re.fullmatch(r"defined\((CORE_CM\w+)\)", expr) if op=="if" else None
                name = token[1] if token else expr if op=="ifdef" else ""
                require(name in choices, "unsupported primary-core condition")
                select = choices[name]
            frames.append((active,select))
            active = active and select is not False
        else:
            require(frames, "unbalanced device header")
            outer, select = frames[-1]
            if op=="endif":
                frames.pop()
                active = outer
            elif op=="elif":
                require(select is None and "CORE_CM" not in expr, "unsupported primary-core branch")
            elif select is not None:
                active = outer and not select
        if active and select is None:
            out.append(line)
    require(not frames, "unfinished device header")
    result = "".join(out)
    cores = re.findall(r'(?m)^\s*#\s*include\s*[<"]core_(cm\w+)\.h[>"]', result)
    require(cores == [primary], "ambiguous primary core")
    return result


class Header:
    def __init__(self, path: Path, *, primary=None):
        self.path = path
        self.text = c_source(path)
        if primary is not None:
            self.text = primary_text(self.text, primary)
        self.macros = Constants(self.text)
        self.types = structs(self.text)
        self.irq = {}
        for key, n in re.findall(r"(?m)^\s*(\w+)_IRQn\s*=\s*(\d+)\b", self.text):
            if key in self.irq and self.irq[key] != int(n):
                raise ValueError("ambiguous IRQ " + key)
            self.irq[key] = int(n)
        self.fields = defaultdict(dict)
        for name in self.macros.expr:
            m = re.fullmatch(r"([A-Z0-9]+)_([A-Z0-9]+)_(\w+)_Msk", name)
            if m:
                kind, reg, field = m.groups()
                mask = self.macros.number(name)
                if mask:
                    self.fields[(kind, reg)][field] = mask
        self.rcc = {}
        for reg, row in self.types.get("RCC", {}).items():
            for signal, mask in self.fields["RCC", reg].items():
                if mask.bit_count() != 1 or not signal.endswith(("EN", "RST")):
                    continue
                stem = re.sub("(?:EN|RST)$", "", signal)
                if not re.search(r"(APB|AHB|IOP)", reg) or "LP" in reg or "SMEN" in reg:
                    continue
                action = "reset" if signal.endswith("RST") else "enable"
                base = self.macros.number("RCC_BASE")
                if base is not None:
                    self.rcc.setdefault(stem, {}).setdefault(action, []).append(
                        dict(address=base + row["offset"], bit=mask.bit_length()-1, register=reg))
        self.alias = {}
        for name, expr in self.macros.expr.items():
            if expr:
                cast = re.fullmatch(r"\(\(\s*(\w+?)_?TypeDef\s*\*\s*\)\s*(\w+)\s*\)", expr)
                if cast:
                    self.alias[name] = cast.groups()
        self.facts = dict(name=path.name, source="CMSIS device header", sha256=digest(checked_file(path)),
                          license=license_info(path.parent.parent),
                          mpu=self.macros.number("__MPU_PRESENT"), fpu=self.macros.number("__FPU_PRESENT"),
                          irq_count_lower_bound=max(self.irq.values(), default=-1) + 1)

    def peripheral(self, name):
        kind, base = self.alias.get(name, (re.sub(r"\d+$", "", name), name + "_BASE"))
        regs = {key: dict(row, fields={f: {"mask": mask} for f, mask in self.fields[kind.removesuffix("_Global"), key].items()})
                for key, row in self.types.get(kind, {}).items()}
        irqs = {k: v for k, v in self.irq.items() if name in k.split("_") or k.startswith(name + "_")}
        return dict(base=self.macros.number(base), kind=kind, registers=regs, irq=irqs,
                    rcc=self.rcc.get("FDCAN" if name.startswith("FDCAN") else name, {}))


def header_candidate(directory, reference):
    """CMSIS files use x for density/package positions, e.g. f103xb and h743xx."""
    part = reference.lower()
    require(directory.is_dir(), "CMSIS include directory missing")
    files = []
    for path in sorted(directory.glob("stm32*.h")):
        key = path.stem.lower()
        if len(key) >= 11 and len(key) <= len(part) and all(
                a == b or a == "x" for a, b in zip(key, part)):
            files.append(path)
    require(len(files) == 1, "select an unambiguous CMSIS header explicitly")
    return files[0]

"""Subset of CMSIS-SVD. Only explicitly reviewed behavior can enable a typed MMIO operation."""
from copy import deepcopy
import re
from inventory import IDENT, checked_file, digest, require, xml


def integer(text, default=None):
    if text is None:
        return default
    value = int(text.strip().replace("#", "0b"), 0)
    require(0 <= value <= 0xffff_ffff, "SVD number exceeds 32 bits")
    return value


def identifier(node):
    name = (node.findtext("name") or "").strip()
    require(IDENT.fullmatch(name), "unsupported SVD identifier " + name[:80])
    return name


def field_info(field, width):
    where = field.findtext("bitRange")
    if where:
        match = re.fullmatch(r"\[(\d+):(\d+)\]", where.strip())
        require(match, "unsupported SVD bitRange")
        hi, lo = map(int, match.groups())
        count = hi - lo + 1
    elif field.findtext("lsb") is not None:
        lo = integer(field.findtext("lsb"))
        count = integer(field.findtext("msb")) - lo + 1
    else:
        lo = integer(field.findtext("bitOffset"))
        count = integer(field.findtext("bitWidth"), 1)
    require(lo is not None and 0 < count <= width and lo + count <= width, "field outside SVD register")
    return dict(mask=((1 << count) - 1) << lo, access=field.findtext("access"),
                read_action=field.findtext("readAction"), modified_write=field.findtext("modifiedWriteValues"))


def parse(path):
    root = xml(path)
    require(root.tag == "device", "CMSIS device SVD expected")
    all_nodes = root.findall("peripherals/peripheral")
    nodes = {identifier(n): n for n in all_nodes}
    require(nodes and len(nodes) == len(all_nodes), "empty or duplicate SVD peripheral")
    devices = {}

    def expand(key, seen):
        require(key in nodes and key not in seen and len(seen) < 32, "cyclic or missing SVD parent " + key)
        if key in devices:
            return devices[key]
        node = nodes[key]
        parent = node.get("derivedFrom")
        item = (deepcopy(expand(parent, seen + (key,))) if parent else
                dict(base=None, registers={}, irq={}, incomplete=[]))
        item["base"] = integer(node.findtext("baseAddress"), item["base"])
        item["derived_from"] = parent
        if parent:
            # Never copy the parent vector to another physical controller.
            item["irq"] = {}
        for irq in node.findall("interrupt"):
            number = integer(irq.findtext("value"))
            require(number is not None and number < 496, "invalid SVD interrupt")
            name = identifier(irq)
            require(name not in item["irq"], "duplicate SVD interrupt")
            item["irq"][name] = number
        registers = []
        for register in node.findall("registers/*"):
            name = register.findtext("name", "")
            if (register.tag != "register" or not IDENT.fullmatch(name)
                    or register.get("derivedFrom") or register.find("dim") is not None):
                item["incomplete"].append(name)
                item["registers"].pop(name, None)
                continue
            require(name not in registers, "duplicate SVD register")
            registers.append(name)

            def inherit(attribute, fallback=None):
                return register.findtext(attribute, node.findtext(attribute, root.findtext(attribute, fallback)))

            width = integer(inherit("size"), 32)
            offset = integer(register.findtext("addressOffset"))
            require(width in (8, 16, 32) and offset is not None and offset % (width//8) == 0
                    and (item["base"] or 0) + offset + width//8 <= 2**32, "invalid register layout")
            fields, used = {}, 0
            for field in register.findall("fields/field"):
                if field.get("derivedFrom") or field.find("dim") is not None:
                    item["incomplete"].append(name)
                    fields = {}
                    break
                spec = field_info(field, width)
                field_key = identifier(field)
                require(not used & spec["mask"] and field_key not in fields, "conflicting SVD fields")
                fields[field_key] = spec
                used |= spec["mask"]
            item["registers"][name] = dict(offset=offset, bits=width, access=inherit("access"), count=1,
                reset=integer(inherit("resetValue")), reset_mask=integer(inherit("resetMask")),
                fields=fields, read_action=register.findtext("readAction"),
                modified_write=register.findtext("modifiedWriteValues"))
        devices[key] = item
        return item
    for key in nodes:
        expand(key, ())
    meta = dict(name=path.name, device=root.findtext("name"), version=root.findtext("version", "unknown"),
                sha256=digest(checked_file(path)), source="CMSIS-SVD",
                license=dict(terms="user-supplied, verify origin", redistribute=False))
    return devices, meta


def merge(device, svd):
    """Reject incompatible evidence; never silently prefer another peripheral or register location."""
    if device.get("base") is not None and svd["base"] is not None:
        require(device["base"] == svd["base"], "CMSIS/SVD base conflict")
    elif svd["base"] is not None:
        device["base"] = svd["base"]
    for name, irq in svd["irq"].items():
        require(device["irq"].get(name, irq) == irq, "CMSIS/SVD IRQ conflict")
        device["irq"][name] = irq
    device["incomplete_svd"] = svd["incomplete"]
    for name, desc in svd["registers"].items():
        current = device["registers"].get(name)
        if current:
            require(current["offset"] == desc["offset"] and current["bits"] == desc["bits"],
                    "CMSIS/SVD register layout conflict " + name)
            for key, info in desc["fields"].items():
                original = current["fields"].get(key, info)
                require(original["mask"] == info["mask"], "CMSIS/SVD field mask conflict " + key)
            desc = dict(desc, fields={**current["fields"], **desc["fields"]})
            if current.get("access") in ("write-only", "read-only"):
                require(desc.get("access") in (None, current["access"]), "conflicting register access")
                desc["access"] = current["access"]
        device["registers"][name] = desc


def reviewed(register, rule):
    """The manual layer may narrow, never broaden, known SVD semantics."""
    op = rule.get("operation")
    require(op in ("read", "clear-on-read", "pop", "push", "write", "w1c", "atomic"),
            "missing reviewed access protocol")
    require(rule.get("reference") and rule.get("offset") == register["offset"]
            and register["bits"] == 32 and register.get("count", 1) == 1, "reviewed offset or width mismatch")
    fields = list(register["fields"].values())
    read = op in ("read", "clear-on-read", "pop")
    effects = {i["read_action"] for i in [register, *fields] if i.get("read_action")}
    writes = {i["modified_write"] for i in [register, *fields] if i.get("modified_write")}
    if read:
        require(register["access"] in (None, "read-only", "read-write") and
                not any(f.get("access") == "write-only" for f in fields) and
                (not effects or (op == "clear-on-read" and effects == {"clear"})
                 or (op == "pop" and effects <= {"modify", "modifyExternal"})),
                "unsafe read or side effect mismatch")
        return dict(operation=op, mask=0)
    mask = rule.get("mask", 0)
    require(type(mask) is int and 0 < mask < 2**32 and register["access"] in (None, "write-only", "read-write")
            and rule.get("reserved_zero") is True, "no reviewed safe write mask or reserved-bit policy")
    if fields:
        valid = 0
        for field_name, field in register["fields"].items():
            if field.get("access") != "read-only" and not field_name.lower().startswith("reserved"):
                valid |= field["mask"]
            if op == "w1c" and (field["mask"] & mask):
                require((field.get("modified_write") or register.get("modified_write")) in (None, "oneToClear"),
                        "non-W1C field in W1C mask")
        require(mask & ~valid == 0, "mask covers reserved or read-only bits")
    require(not writes or (op == "w1c" and writes == {"oneToClear"}), "special write protocol required")
    return dict(operation=op, mask=mask)

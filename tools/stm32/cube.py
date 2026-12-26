"""CubeMX metadata is a local aid, never an authorization for a hardware operation."""
from collections import defaultdict
from pathlib import Path
import re

from inventory import (IDENT, checked_file, database_version, digest, lookup, products, require, xml)
from cmsis import Constants


def parse_ioc(path):
    raw = checked_file(path)
    require(len(raw) <= 4 * 1024 * 1024, "oversized IOC")
    values = {}
    for line in raw.decode("utf-8-sig").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        require("=" in line, "invalid IOC entry, expected key=value")
        key, value = (s.strip() for s in line.split("=", 1))
        key = key.replace("\\:", ":").replace("\\#", "#").replace("\\ ", " ")
        require(key and len(key) <= 256 and len(value) <= 65536 and len(values) <= 32768, "invalid IOC entry")
        require(key not in values, "duplicate or conflicting IOC keys")
        values[key] = value
    mcu = values.get("Mcu.CPN") or values.get("Mcu.UserName")
    pins, enabled = {}, set()
    for key, value in values.items():
        if re.fullmatch(r"Mcu\.IP[0-9]+", key) and IDENT.fullmatch(value):
            enabled.add(value)
        pin = re.fullmatch(r"(P[A-Z]\d{1,2})(?:[- (][^.]*)?\.Signal", key)
        if pin:
            require(re.fullmatch(r"[A-Za-z0-9_+/.() -]{1,128}", value), "invalid signal for " + pin[1])
            require(pin[1] not in pins, "conflicting IOC pin aliases for " + pin[1])
            signal = value.removeprefix("GPIO_")
            pins[pin[1]] = value
            if "_" in signal and IDENT.fullmatch(signal.partition("_")[0]):
                enabled.add(signal.partition("_")[0])
    return dict(part=mcu, package=values.get("Mcu.Package"), pins=pins, instances=sorted(enabled),
                family=values.get("Mcu.Family"), model=values.get("Mcu.Name", ""), user_name=values.get("Mcu.UserName", ""),
                clocks={k: v for k, v in values.items() if k.startswith("RCC.") and
                        re.fullmatch(r"[A-Za-z0-9_.+-]{1,72}", v)},
                source="user IOC", sha256=digest(raw), license=dict(terms="user-supplied", redistribute=False))


def _match_ref(value, requested):
    """Only a lower-case x in an IOC reference means a wildcard.
    An upper-case X can be a physical package code, e.g. STM32H747XIH6.
    """
    if len(value) != len(requested):
        return False
    return all(a == 'x' or a.upper() == b.upper() for a, b in zip(value, requested))


def validate_ioc(ioc, requested, identity, pads=None):
    """Use the same identity and pin checks for inspect, assess, target and new."""
    if not ioc:
        return
    if ioc.get("part"):
        require(_match_ref(ioc["part"], requested), "IOC and requested part disagree")
    if ioc.get("package"):
        require(ioc["package"] == identity["package"], "IOC package conflict")
    family = identity.get("family")
    if family and ioc.get("family"):
        require(ioc["family"] == family or (family == "STM32L4+" and ioc["family"] == "STM32L4"),
                "IOC family conflict")
    for field in ("model", "user_name"):
        value = ioc.get(field, "")
        if not value.upper().startswith("STM32"):
            continue
        if value == identity.get("group") or _match_ref(value, requested):
            continue
        # Cube group names can list all possible density codes, e.g. R(C-E-G)Tx.
        group = re.fullmatch(r"(STM32[A-Za-z0-9]+)\(([A-Z0-9](?:-[A-Z0-9])+)\)([A-Za-z0-9]*)", value)
        require(group and any(_match_ref(group[1] + n + group[3], requested)
                              for n in group[2].split("-")), "IOC " + field + " conflicts with target")
    if pads is not None:
        missing = sorted(set(ioc["pins"]) - pads.keys())
        require(not missing, "IOC pins unavailable on this package: " + ", ".join(missing[:16]))


def routes(path, constants):
    root = xml(path)
    result = defaultdict(list)
    refs = {}
    for mode in root.iter("RefMode"):
        if mode.get("BaseMode") != "DMA_Request":
            continue
        row = {p.get("Name"): [n.text for n in p.findall("PossibleValue") if n.text]
               for p in mode.findall("Parameter")}
        signal = mode.get("Name")
        request = row.get("Request", [])
        idx = constants.number(request[0]) if len(request) == 1 and constants else None
        refs[signal] = dict(channels=row.get("Channel", []), direction=row.get("Direction", []),
                            request=request, request_id=idx)
    for container in root.iter("Mode"):
        group = container.get("Name", "")
        if not re.match(r"^(?:B?DMA|GPDMA)\d*_(?:Stream|Channel)", group):
            continue
        for child in container.iter("Mode"):
            name = child.get("Name")
            if name in refs:
                route = dict(**refs[name], resources=group, signal=name)
                result[name.partition("_")[0]].append(route)
    return result


def pin_af(path):
    mux = {}
    for pin in xml(path).iter("GPIO_Pin"):
        for signal in pin.findall("PinSignal"):
            af = set()
            for param in signal.findall("SpecificParameter"):
                if param.get("Name") == "GPIO_AF":
                    for value in param.findall("PossibleValue"):
                        m = re.fullmatch(r"GPIO_AF([0-9]+)_\w+", value.text or "")
                        if m and int(m[1]) <= 15:
                            af.add(int(m[1]))
            if af:
                # Cube can spell a mux pad PB8-BOOT0 but the package pad PB8.
                # Do not merge distinct analog pads such as PC2_C into PC2.
                match = re.match(r"^(P[A-Z]\d{1,2})(?:$|[- (])", pin.get("Name", ""))
                if match:
                    key = (match[1], signal.get("Name"))
                    mux[key] = sorted(set(mux.get(key, [])) | af)
    return mux


def details(db, requested, hal=None):
    part = lookup(products(db), requested)
    path = db / (part["group"] + ".xml")
    mcu = xml(path)
    require(mcu.tag == "Mcu" and mcu.get("Package") == part["package"], "CubeMX package conflict")
    ips = {}
    for ip in mcu.findall("IP"):
        name = ip.get("InstanceName")
        if name and IDENT.fullmatch(name):
            ips[name] = dict(group=ip.get("Name"), version=ip.get("Version"), pins=[], dma=[])
    sources = [db / "families.xml", path]
    af, dma = {}, {}
    for name in ("GPIO", "DMA", "BDMA"):
        version = ips.get(name, {}).get("version")
        if not version or not re.fullmatch(r"[A-Za-z0-9_.+-]+", version):
            continue
        ip_path = db / "IP" / (name + "-" + version + "_Modes.xml")
        if ip_path.is_file():
            sources.append(ip_path)
            if name == "GPIO":
                af = pin_af(ip_path)
            else:
                defines = []
                if hal:
                    inc = hal / "Inc" if (hal / "Inc").is_dir() else hal
                    for f in sorted([*inc.glob("*_hal_dma.h"), *inc.glob("*_ll_dmamux.h")]):
                        from cmsis import c_source
                        if f not in sources:
                            sources.append(f)
                        defines.append(c_source(f))
                for key, values in routes(ip_path, Constants("\n".join(defines))).items():
                    dma.setdefault(key, []).extend(values)
    pads = {}
    for node in mcu.findall("Pin"):
        key = re.match(r"^(P[A-Z]\d{1,2})\b", node.get("Name", ""))
        if not key:
            continue
        pad = key[1]
        pads.setdefault(pad, [])
        for signal in node.findall("Signal"):
            name = signal.get("Name", "")
            if not IDENT.fullmatch(name):
                continue
            endpoint = name.partition("_")[0]
            options = af.get((pad, name), [])
            pads[pad].append(dict(signal=name, af=options))
            if endpoint in ips:
                ips[endpoint]["pins"].append(dict(pad=pad, signal=name, af=options))
    for key in ips:
        ips[key]["dma"] = dma.get(key, [])
    return dict(identity=part, clock_tree=mcu.get("ClockTree"), pads=pads, ip=ips,
                data=dict(source="local CubeMX", version=database_version(db),
                          files={p.name: digest(checked_file(p)) for p in sources},
                          license=dict(terms="local input only", redistribute=False)))

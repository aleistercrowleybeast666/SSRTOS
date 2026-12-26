"""Unify local package metadata and reviewed SSRTOS corrections. No target execution."""
from pathlib import Path
import re
import tomllib

import cmsis
import cube
import silicon
import svd_model
import target as target_model
import variants
from inventory import (IDENT, checked_file, db_path, digest, hal_inventory, require)


def version():
    return dict(schema=1, license="MIT", source="SSRTOS host generator", files={
        p.name: digest(p.read_bytes()) for p in sorted(Path(__file__).parent.glob("*.py"))})


def match_profile(part, package):
    # Admit reviewed order codes. A shared die does not imply identical
    # pads, memories, peripheral inventory or vector table.
    v = next((e for e in variants.entries() if e["mcu"] == part), None)
    if not v:
        return None
    policy = silicon.load()[v["driver"]]
    cpu = (package.get("Core") or "").lower().replace("m0+", "m0plus")
    if policy["cpu"] not in cpu:
        return None
    require(v["package"] == package.get("package") and
            v["flash_bytes"] == int(package["Flash"]) * 1024, "order code / CubeMX layout conflict")
    selected={**policy["instances"], **{n:policy["extra"][n]for n in v["extra"]}}
    policy = dict(policy, instances={n:instance for n,instance in selected.items() if n not in v["omit"]})
    policy.pop("extra",None)
    if "QUADSPI" in v["omit"]:
        policy.pop("quad",None)
        policy["bases"]={k:b for k,b in policy["bases"].items() if k!="QUADSPI"}
    if v.get("banks"):
        policy["domains"]=variants.link_domains(v,policy["domains"])
        policy["vectors"]=v["irq_count"]
    elif v.get("ram"):
        require(v["clock"] in ("f401","f411"), "memory override needs a reviewed layout")
        policy["domains"]=[dict(policy["domains"][0],size=v["ram"] * 1024)]
        policy["vectors"]=v["irq_count"]
        policy["reference"]={"f401":"RM0368","f411":"RM0383"}[v["clock"]]
    return policy


def header_for(options, part, family):
    header = options.header
    if not header:
        return None
    known = next((v for v in variants.entries() if v["mcu"] == part), None)
    if header.is_dir():
        if known:
            header = header / known["header"]
        elif family in target_model.FAMILY_DEFAULTS:
            series = target_model.device_series(family, part)
            _, header = target_model.device_header(series, part, family, header=header)
        else:
            header = cmsis.header_candidate(header, part)
    # Density siblings can share one device header. Do not apply this rule across lines.
    stem = header.stem.lower()
    if stem.startswith("stm32"):
        require(part.lower().startswith(stem[:9]), "CMSIS header does not match target line")
        require(not known or header.name.lower()==known["header"], "CMSIS header does not match target density")
    return target_model.read_header(header, part)


def quad_alias(info, ioc, requested, svd):
    """Canonicalize G4's single QUADSPI1. Preserve the original input hashes."""
    def name(k):
        return "QUADSPI" if k=="QUADSPI1" else k

    def signal(s):
        return s.replace("QUADSPI1_","QUADSPI_",1) if s.startswith("QUADSPI1_") else s

    for source in (info["ip"],svd):
        if "QUADSPI1" in source:
            require("QUADSPI" not in source,"conflicting QUADSPI controller aliases")
            source["QUADSPI"]=source.pop("QUADSPI1")
    for pad in info["pads"].values():
        for pin in pad:
            pin["signal"]=signal(pin["signal"])
    for item in ("pins","dma"):
        for rec in info["ip"].get("QUADSPI",{}).get(item,[]):
            rec["signal"]=signal(rec["signal"])
    if ioc:
        ioc["instances"]=sorted(set(map(name,ioc["instances"])))
        ioc["pins"]={p:signal(s) for p,s in ioc["pins"].items()}
    return set(map(name,requested))


def collect(options):
    ioc = cube.parse_ioc(options.ioc) if options.ioc else None
    part = (options.mcu or (ioc or {}).get("part") or "").upper()
    require(re.fullmatch(r"STM32[A-Z0-9]{5,20}", part), "supply full part with --mcu or Mcu.CPN in --ioc")
    requested = set(options.select.split(",")) if options.select else set()
    require(all(IDENT.fullmatch(name) for name in requested), "invalid instance name")
    if options.no_db:
        info = dict(identity=dict(part=part, package=(ioc or {}).get("package")), ip={}, pads={}, clock_tree=None)
    else:
        info = cube.details(db_path(options.db), part, options.hal)
    cube.validate_ioc(ioc, part, info["identity"], None if options.no_db else info["pads"])
    profile = match_profile(part, info["identity"])
    header = header_for(options, part, info['identity'].get('family'))
    svd, svd_info = svd_model.parse(options.svd) if options.svd else ({}, None)
    if profile and profile["startup"]=="g474":
        requested=quad_alias(info,ioc,requested,svd)
    require(info["ip"] or svd or header, "no device information available")
    inputs = [version(), dict(source="SSRTOS silicon.toml", version=1, license="MIT",
                              sha256=digest(checked_file(silicon.CONFIG))),
              dict(source="SSRTOS variants.toml",version=1,license="MIT",sha256=digest(checked_file(variants.CONFIG)))]
    if info.get("data"):
        inputs.append(info["data"])
    if header:
        inputs.append(header.facts)
    if svd_info:
        inputs.append(svd_info)
    if ioc:
        inputs.append(ioc)
    hal = hal_inventory(options.hal, detail=True) if options.hal else None
    if hal:
        inputs.append(dict(source="STM32Cube HAL/LL headers", version=hal["version"], license=hal["license"],
                           header_set=hal["header_set"], headers=hal["headers"]))
    patch = {}
    if options.patch:
        body = checked_file(options.patch)
        patch = tomllib.loads(body.decode("utf8"))
        require(patch.get("part") == part and patch.get("schema") == 1 and patch.get("reference")
                and set(patch) <= {"part", "reference", "schema", "license", "registers", "ip", "limitations"},
                "patch must identify exact part and reference")
        inputs.append(dict(source="manual supplement", version=1, sha256=digest(body),
                           license=patch.get("license", "NOASSERTION"), reference=patch["reference"]))
    if not requested:
        requested = set(info["ip"]) | set(svd)
        if not requested and header:
            requested = set(header.alias)
    available = set(info["ip"]) | set(svd)
    if header:
        available.update(header.alias)
    require(requested and requested <= available, "missing instance " + ", ".join(sorted(requested-available)))
    devices = {}
    warnings = list(patch.get("limitations", []))
    all_rules = patch.get("registers", {})
    consumed = set()
    for name in sorted(requested):
        device = dict(info["ip"].get(name, dict(pins=[], dma=[], group=None, version=None)))
        if info["ip"] and name not in info["ip"]:
            warnings.append(name + " absent in package IP list")
        routed=profile and (name in profile["instances"] or name in profile.get("sdmmc",{}) or name=="QUADSPI" and "quad" in profile)
        if name=="QUADSPI" and profile and not routed:
            warnings.append("QUADSPI has no supported Bank 1 route in this package")
        if header:
            device.update(silicon.header_gates(profile["startup"],name,header) if routed else header.peripheral(name))
        else:
            device.update(base=None,irq={},registers={},rcc={})
        if name in svd:
            svd_model.merge(device, svd[name])
        device["route"] = None
        if routed and name in info["ip"]:
            if name=="QUADSPI":
                expected={"g474":"quadspi1_v4_1_Cube","h743":"quadspi1_v1_0_Cube"}
                require(device.get("version")==expected[profile["startup"]],"unsupported QUADSPI revision")
                required={"QUADSPI_CLK","QUADSPI_BK1_NCS",*(f"QUADSPI_BK1_IO{i}" for i in range(4))}
                require(required<={p["signal"] for p in device["pins"] if p["af"]},
                        "incomplete QUADSPI Bank 1 pins")
            if name in profile.get("sdmmc",{}):
                require(device.get("version")=="sdmmc2_v1_0_Cube","unsupported SDMMC revision")
                require({name+"_"+s for s in ("CK","CMD","D0")}<={p["signal"] for p in device["pins"] if p["af"]},
                        "incomplete SDMMC single-bit pins")
            route = silicon.route(profile, name)
            require(device["base"] in (None, route["base"]), "reviewed base conflict " + name)
            if device["irq"]:
                require(route["irq"] in device["irq"].values(), "reviewed IRQ conflict " + name)
            if header:
                for op in ("enable", "reset"):
                    require(any(r["address"] == route[op] and r["bit"] == route["reset_bit" if op=="reset" else "bit"]
                                for r in device["rcc"].get(op, [])), "reviewed gate conflict " + name)
            device["base"] = route["base"]
            device["route"] = route
        if name in patch.get("ip", {}):
            device["manual_ip"] = patch["ip"][name]
            warnings.append(name + " manual IP metadata requires separate adapter review")
        for key, reg in device["registers"].items():
            full = name + "." + key
            if full in all_rules:
                require(key not in device.get("incomplete_svd", []) and device.get("base") is not None,
                        "incomplete definition " + full)
                reg["reviewed"] = svd_model.reviewed(reg, all_rules[full])
                consumed.add(full)
        devices[name] = device
    require(set(all_rules) == consumed, "missing or unused register rule")
    memory, start = [], None
    if profile:
        memory = profile["domains"]
        start = {k: profile[k] for k in ("cpu", "hsi", "startup", "cache_line", "vectors", "mpu", "fpu", "reference")}
        start["flash_base"] = 0x08000000
        start["flash_bytes"] = int(info["identity"]["Flash"]) * 1024
        if header:
            require(header.facts["mpu"] == profile["mpu"] and header.facts["fpu"] in
                    ([1] if profile["fpu"] else [0, None]), "CPU feature conflict")
    else:
        warnings.append("No native device adapter. Check the target profile for CPU-only startup and linker limits.")
    standard_target = None
    if not options.no_db:
        standard_target = target_model.resolve(
            db_path(options.db), part, pack=getattr(options, "pack", None), header=options.header
        )
    return dict(schema=1, part=part, identity=info["identity"], pads=info["pads"], devices=devices, memory=memory,
                startup=start, target=standard_target, clock_tree=info["clock_tree"], hal=hal, ioc=ioc, warnings=warnings, inputs=inputs,
                authorization="inventory only", status=dict(recognized=True, generated=False,
                    build="UNKNOWN", physical="UNKNOWN", protected="UNKNOWN"))

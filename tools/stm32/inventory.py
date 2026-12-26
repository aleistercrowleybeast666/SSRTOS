"""Local STM32Cube input readers. No execution of vendor scripts or device access."""
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import xml.etree.ElementTree as ET

MAX_BYTES = 48 * 1024 * 1024
IDENT = re.compile(r"^[A-Za-z_][A-Za-z_0-9]{0,95}$")


def require(condition, why):
    if not condition:
        raise ValueError(why)


def checked_file(path):
    require(path.is_file() and not path.is_symlink() and 0 < path.stat().st_size <= MAX_BYTES,
            "missing, redirected, empty or oversized input " + path.name)
    return path.read_bytes()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(value):
    return (json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False, sort_keys=True) + "\n").encode()


def xml(path):
    raw = checked_file(path)
    require(b"\0" not in raw and not re.search(rb"<!\s*(?:DOCTYPE|ENTITY)\b", raw, re.I),
            "external definitions are not permitted")
    root = ET.fromstring(raw)
    for node in root.iter():
        node.tag = node.tag.split("}")[-1]
    return root


def license_info(path):
    files = sorted(f for f in path.glob("LICEN*") if f.is_file())
    if not files:
        return {"terms": "NOASSERTION", "redistribute": False}
    body = checked_file(files[0])
    label = body.decode("utf8", errors="replace").lower()
    terms = "upstream-see-notice"
    if "part of a software" in label and "package_license" in label:
        terms = "STM32Cube package terms (see upstream package)"
    elif "apache license" in label and "version 2.0" in label:
        terms = "Apache-2.0"
    elif "redistribution and use" in label and "endorse" in label:
        terms = "BSD-3-Clause"
    return dict(terms=terms, notice=files[0].name, sha256=digest(body), redistribute=False)


def db_path(path=None):
    import shutil
    which_mx = shutil.which("STM32CubeMX")
    mx_dir = Path(which_mx).resolve().parent if which_mx else None
    choices = [path] if path else [
        os.environ.get("STM32CUBEMX_DB"),
        os.environ.get("STM32CUBEMX_HOME"),
        mx_dir,
        Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "STMicroelectronics/STM32Cube/STM32CubeMX",
        Path.home() / "STM32CubeMX", "/opt/st/stm32cubemx"]
    for choice in filter(None, choices):
        for suffix in ("", "db/mcu", "mcu"):
            folder = Path(choice) / suffix
            if (folder / "families.xml").is_file():
                return folder.resolve()
    raise ValueError("no local CubeMX database, choose the folder containing db/mcu/families.xml")


def database_version(db):
    package = db.parent / "package.xml"
    if package.is_file():
        version = xml(package).find("PackDescription")
        if version is not None:
            return version.get("Release") or "unknown"
    return "unknown"


def products(db):
    families = xml(db / "families.xml")
    require(families.tag == "Families", "expected CubeMX families.xml")
    entries = {}
    for fam in families.findall("Family"):
        fam_name = fam.get("Name", "")
        for sub in fam.findall("SubFamily"):
            sub_name = sub.get("Name", "")
            for record in sub.findall("Mcu"):
                ref = record.get("RefName", "")
                name = record.get("Name", "")
                # The product index is descriptive. Resolution to a package and profile is separate.
                if not ref.startswith("STM32"):
                    continue
                require(re.fullmatch(r"[A-Za-z0-9._()+\-]+", name) and ".." not in name and ref not in entries,
                        "invalid or duplicate package " + ref)
                item = {k: record.findtext(k) for k in ("Ram", "Flash", "Frequency", "Core")}
                cores = [c.text.strip() for c in record.findall("Core") if c.text and c.text.strip()]
                entries[ref] = dict(part=ref, group=name, package=record.get("PackageName"),
                                    rpn=record.get("RPN"), family=fam_name, subfamily=sub_name,
                                    cores=cores, **item)
    require(entries, "empty CubeMX catalog")
    return entries


def lookup(products_by_part, request):
    """Only match a complete reference or a unique package wildcard. Never guess a package."""
    source = request.strip().upper()
    require(re.fullmatch(r"STM32[A-Z0-9_()+.\-]{4,40}", source), "an STM32 part or package reference is required")
    if request in products_by_part:
        return products_by_part[request]
    candidates = [row for ref, row in products_by_part.items() if len(ref) == len(source)
                  and all(x.upper() == y or (x == "x" and y.isalnum()) for x, y in zip(ref, source))]
    require(len(candidates) == 1, "unknown or ambiguous full ordering code " + request)
    return candidates[0]


def hal_version(folder):
    candidate = sorted((folder.parent / "Src").glob("stm32*_hal.c"))
    if len(candidate) != 1:
        return "unknown"
    text = checked_file(candidate[0]).decode("latin-1")
    parts = dict(re.findall(r"(?m)^#define\s+\w+_HAL_VERSION_(MAIN|SUB1|SUB2|RC)\s+\((0x[0-9a-fA-F]+)", text))
    if not {"MAIN", "SUB1", "SUB2"} <= parts.keys():
        return "unknown"
    return ".".join(str(int(parts[k], 16)) for k in ("MAIN", "SUB1", "SUB2"))


def c_source(path):
    src = checked_file(path).decode("latin-1").replace("\\\r\n", "").replace("\\\n", "")
    return re.sub(r"/\*.*?\*/|//[^\r\n]*", "", src, flags=re.S)


def hal_inventory(folder, detail=False):
    """Index declarations and definitions, without claiming that their #if branches are selected."""
    if (folder / "Inc").is_dir():
        folder = folder / "Inc"
    records, headers = {}, {}
    for path in sorted(folder.glob("stm32*.h")):
        match = re.fullmatch(r"stm32(\w+)xx_(hal|ll)(?:_([a-z0-9]+))?(?:_ex)?\.h", path.name)
        if not match:
            continue
        _, backend, suffix = match.groups()
        module = (suffix or "common").upper()
        content = c_source(path)
        identifiers = set(re.findall(r"(?m)^[ \t]*(?!#)[\w \t*]+\b(" + backend.upper() +
                                     r"_[A-Za-z0-9_]+)\s*\([^;{}]*?\)\s*(?=[;{])", content))
        identifiers.discard("HAL_StatusTypeDef")
        macros = set(re.findall(r"(?m)^[ \t]*#define\s+((?:__)?(?:LL_|HAL_)?[A-Z][A-Za-z0-9_]+)\b", content))
        structures = set(re.findall(r"}\s*(\w+TypeDef)\s*;", content))
        index = records.setdefault(module, {})
        group = index.setdefault(backend, dict(declarations=0, macros=0, structures=0))
        for tag, names in (("declarations", identifiers), ("macros", macros), ("structures", structures)):
            group[tag] += len(names)
            if detail:
                group.setdefault(tag + "_names", []).extend(sorted(names))
        headers[path.name] = digest(checked_file(path))
    require(headers, "no STM32 HAL/LL headers in selected Inc folder")
    return dict(version=hal_version(folder), license=license_info(folder.parent), headers=headers,
                header_set=digest(encode(headers)), modules=records,
                scope="lexical inventory before preprocessing, no claim of chip or backend support")


def summary(db, rows):
    return dict(format=1, version=database_version(db), count=len(rows),
                packages=len(set(r["group"] for r in rows.values())),
                families=dict(sorted(Counter(r["family"] for r in rows.values()).items())),
                source="local STM32CubeMX db/mcu/families.xml",
                sha256=digest(checked_file(db / "families.xml")),
                terms="local vendor data, redistribution excluded")


_GENERATED = b"// SSRTOS generated body SHA256 "


def checked_output(path, expected, write):
    """Never clobber hand edits, even if a generated header is still present."""
    import tempfile
    content = expected + _GENERATED + digest(expected).encode() + b"\n"
    require(not path.is_symlink(), "refusing redirected module " + path.name)
    original = None
    if path.exists():
        original = checked_file(path)
        if original == content:
            return
        body, sep, key = original.rpartition(_GENERATED)
        require(original == expected or (sep and digest(body).encode()+b"\n" == key
                and body.partition(b"\n")[0] == expected.partition(b"\n")[0]),
                "modified generated module, retain changes in a separate file " + path.name)
    require(write, "stale generated module " + path.name)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as temp:
        temp.write(content)
    tmp = Path(temp.name)
    try:
        current = checked_file(path) if path.exists() else None
        require(not path.is_symlink() and current == original, "output changed during generation")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)

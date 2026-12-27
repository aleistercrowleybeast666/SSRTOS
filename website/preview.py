"""Offline engineering preview. Keep the original Alpha decision bound to its own inputs."""
import json
import re
import sys

from binding import ROOT, digest, load, require

sys.path.insert(0, str(ROOT / "tests/alpha"))
sys.path.insert(0, str(ROOT / "scripts"))
import port_inputs
import stm32_observations


ARCHIVE = "tests/engineering/site-history.json"
HISTORY = "bad8383e13a02f99119fa3c6dbece77a8adab20a"
SHA = "11b45c80fb59d5ac3e03dbf61150b53a4ab25fe11f47533b8b23504e79f6861d"
# Three references now point at revised notes and the updated, smaller set of community examples.
# They are not substitutes for the original files in the replay.
REVISIONS = {
    "docs/acceptance/ENGINEERING.md": "bbf516687d5ac65ce1335f459bd3f240381ea5d0ca6528331c3cfef139b189bf",
    "docs/acceptance/MATRIX.md": "9367ef6edc90ab802a9993c231f03252986ae9069b05cbf073c75a6fd3550bd6",
    "tests/acceptance/engineering.py": "e3a5200cf82f53e5767ff5d4b6a7bebe8ad1760b3fcc59b5c46a302705c0d8ab",
}
SELECTOR = "docs/STM32_MODES.html"
FIXED = (
    "docs/PROTECTED_PORTS.md", "docs/STM32_STARTERS.md", "docs/STM32_REFERENCE.md",
    "docs/STM32_BINARIES.md", "tests/engineering/protected-layouts.json",
    "tests/engineering/protected-orders.json", "tests/acceptance/checkpoints/B3.json",
    "tests/alpha/PORT_NIGHT.md", "tests/alpha/G474_APPLICATION.md",
    "tests/engineering/reference-family.json", "tests/engineering/reference-images.json",
    "tests/engineering/reference-device-images.json", "tests/engineering/driver-slot-review.json",
    "tests/engineering/reference-drivers.json", "tests/engineering/reference-reset.json",
    "tests/engineering/port-interrupted.json", "tests/engineering/board-devices.json",
    "tests/alpha/PORT_DEVICES.md",
)


def selector():
    text = (ROOT / SELECTOR).read_text("utf8")
    prefix, suffix = '<script id="data" type="application/json">', "</script>"
    require(text.count(prefix) == 1, "missing catalog")
    source = text.split(prefix, 1)[1].split(suffix, 1)[0]
    template = (ROOT / "scripts/stm32_modes.html").read_text("utf8")
    require("<" not in source and template.replace("<!--STM32_DATA-->", source) == text,
            "unexpected catalog script or markup")
    data = json.loads(source)
    require(data["measured"] == stm32_observations.measured(), "stale board results")
    return text, data


def resources(data):
    paths = set(FIXED)
    for board in data["measured"].values():
        for run in board["runs"]:
            require(re.fullmatch("[a-z0-9-]+", run["source"]), "invalid station source")
            paths.add("tests/engineering/" + run["source"] + ".json")
    return sorted(paths)


def assets():
    # Externalize executable code so that the standalone selector also works under the site CSP.
    text, data = selector()
    begin, script = text.split("<script>\n")
    code, end = script.split("</script>")
    require("script-src 'unsafe-inline'" in begin, "standalone selector CSP changed")
    begin = begin.replace("script-src 'unsafe-inline'", "script-src 'self'")
    yield "manual/" + SELECTOR, (begin + '<script src="stm32-modes.js"></script>' + end).encode("utf8")
    yield "manual/docs/stm32-modes.js", code.encode("utf8")
    for path in resources(data):
        yield "manual/" + path, (ROOT / path).read_bytes()


def platforms(data):
    index = {part: data["definitions"][i] for part, i, _ in data["parts"]}
    boards = sorted(data["prior"])
    require(all(v[0] in (0, 1, 2) for v in index.values()) and
            all(p in index and index[p][0] == 2 for p in boards),
            "invalid capability or physical reference")
    require(len(index) == len(data["parts"]) and set(boards) == set(data["prior"]) == set(data["measured"]),
            "historical entries must match physical references")
    parts = data["reuse"]
    require(set(parts) == {part for part, v in index.items() if v[1] in ("F4", "G4", "H7")},
            "reference area changed")
    devices = load(ROOT / "tests/engineering/reference-device-images.json")["images"]
    require(all(v[9] == len(devices.get(p, {})) for p, v in parts.items()), "stale driver receipts")
    common = set(load(ROOT / "tests/engineering/reference-images.json")["images"])
    family = load(ROOT / "tests/engineering/reference-family.json")["groups"]
    compared = {part: row["base"] for row in family.values() for part in row["checked"]}
    require(common == {p for p, r in parts.items() if r[2]} and
            compared == {p: r[8] for p, r in parts.items() if r[8]} and
            set(compared) <= (set(data["orders"]) | set(data["builds"])), "rebuild STM32 selector")
    require(common <= set(compared) and len(boards) == 3 and
            all(re.fullmatch("STM32[A-Z][0-9A-Z]+", part) for part in boards)
            and re.fullmatch(r"DB[.0-9]+", data["db"]), "reference identifiers changed")
    rows = []
    for board in boards:
        name = board[5:7]
        local = {p for p in parts if index[p][1] == name}
        line = {p for p in local if p.startswith(board[:9])}
        rows.append(dict(board=board, family=name, total=len(local), line=len(line),
                         ready=sum(index[p][0] >= 2 for p in local), shared=len(common & local),
                         same_line=len(line & common), reset_line=sum(parts[p][7] for p in line),
                         checked=len(local & set(compared)), mhz=data["measured"][board]["cpu"] // 1000000))
    return dict(db=data["db"], total=len(index), rows=rows, groups=len(family))


# Only offline presentation may reconstruct the *historical* manifest.
# Original digests come from the bench descriptor's base commit. Re-read
# every unchanged SDK input, including the whole firmware and toolchain
# configuration. The actual bench still requires port_inputs.inputs().
ORIGINAL_CLI = {
    "tools/cli/src/bench.rs": "1600072a04893d9b80768dc44f0946263f5efd4a831dc93edcb43517869f248b",
    "tools/cli/src/build.rs": "0d13ab09d1ae3cec81a91ac0c391b8b10f2b6df86ad52efd2120dc0b09565b75",
    "tools/cli/src/editor.rs": "a30bf469900976668adad98282af4600afb874123c8240133da378b0a64a466a",
    "tools/cli/src/help.rs": "ea3ef3cd38a9bb203fe00e04cc6aa5b54ed28736cba136baa5a7fdf31072ca44",
    "tools/cli/src/main.rs": "f55189d9cc60f51a9f482c74457ba8a50b2b36299d5ade266181df0a69402e53",
    "tools/cli/src/port.rs": "c391ab6e4933faf9828f5b8f1602e4db7e6b6ccc3f9a57112a63a08a754bde76",
    "tools/cli/src/project.rs": "1b191133846552094068b3307f7e71f19741e314c4ed901fe766a2c2cbdc11d8",
    "tools/cli/src/project/start.rs": "5a9fb19fbf629b5efc06d9a0bc6d017cc61387bdec4a08d291879d24d48b8dc6",
    "tools/cli/src/source.rs": "d223818d18fbd0029cf7bf346247389cbd2c380617ed0afde1362ceba69ce51d",
    "tools/cli/src/stm32.rs": "e36dbdad0ee237411f346921ea8843e0fa6fd951dc487fb7175e8d8e8bbb15cb",
    "tools/cli/src/stm32/modes.rs": "7002750277503a52825c2a1c5b04f742e20904fba1034ffff4984c7d99800282"
}

ORIGINAL_CONFIG = {
    "tools/config/src/chip.rs": "f53f0c2e2ad8f7e0269f4eb3c6e7812c82fee4d8f0b5239b280d90f61dfcd445",
    "tools/config/src/lib.rs": "66b43d0ee23aa27073f775f96d528e80510f167dfa15ba0ea557fe1af1e17d6a",
    "tools/config/src/validate.rs": "9a7eeaeaac3f3a69866db9d10cb0b4cad16b0f9e8227e0310c610953c7d1fd81"
}


def historical_inputs():
    originals = {**ORIGINAL_CLI, **ORIGINAL_CONFIG}
    files = {}
    for name in port_inputs.descriptor()["files"]:
        path = (ROOT / name).resolve(strict=True)
        require(path == ROOT / name and path.is_file(), "redirected bench input")
        files[name] = originals.get(name) or digest(path)
    require(originals.keys() <= files.keys() and port_inputs.c.identity(files) == port_inputs.SDK,
            "port bench input no longer matches the recorded experiment")
    return files


def snapshot(meta, git, windows):
    require(meta["publication"] == "hold" and git and digest(ROOT / ARCHIVE) == SHA,
            "draft requires an identified working revision on hold and the original snapshot")
    data = load(ROOT / ARCHIVE)
    require(data["git"] == HISTORY and not data["draft"] and data["tag"] == meta["tag"] and
            data["firmware"] == meta["firmware_sdk"] and data["windows"] == windows and
            set(REVISIONS) <= set(data["inputs"]), "different reference revision")
    # Retain the historical input hashes verbatim and bind current file hashes separately.
    history = {k: data[k] for k in ("git", "firmware", "inputs")}
    inputs = {**data["inputs"], **REVISIONS}
    for name, expected in inputs.items():
        require(digest(ROOT / name) == expected, "unreviewed change to original reference " + name)
    historical_inputs()
    history["port_cli"] = ORIGINAL_CLI
    history["port_config"] = ORIGINAL_CONFIG
    # New CLI modules never contributed to the historical firmware identity.
    for name in (*ORIGINAL_CLI, *ORIGINAL_CONFIG, "tools/cli/src/project/entry.rs", "tools/cli/src/stm32/evidence.rs"):
        inputs[name] = digest(ROOT / name)
    _, catalog = selector()
    for name in (ARCHIVE, SELECTOR, "tests/alpha/port-night-sdk.json", *resources(catalog)):
        inputs[name] = digest(ROOT / name)
    return dict(data, history=history, inputs=inputs, draft=True, git=git, firmware=port_inputs.SDK,
                platforms=platforms(catalog))

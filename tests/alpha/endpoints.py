"""Rebuild the external endpoint projects without accessing a target or media."""
import argparse
from copy import deepcopy
from pathlib import Path
import alpha_support as c
from alpha_support import require, identity
import delta31
import field30
import four_results as four
import lab_cards
import lab_links
import links

SAVED = c.RECORDS / "endpoints.json"
PIN = "9a55bd2a87aac5d1a4b1b0d7a6aa113826ce7286913645d275f816e0b43542a1"
ROUTES = {"can": "can", "uart": "uartsync", "back": "back02"}
LEGACY = {f"first_{role}": path + "/" + role for group, path in ROUTES.items() for role in lab_links.PAIRS[group]}
LEGACY["tf_f4"] = "../links/tf_read"


def cases():
    early = c.read(four.SAVED)
    fixed = c.read(field30.SAVED)
    for pair, assignments in lab_links.PAIRS.items():
        for role in assignments:
            yield "first_" + role, lab_links.make, (role,), early["links"][pair][role]
    yield "tf_f4", lab_cards.make, ("f407ve", "Standard"), early["card_std"]["F4-A"]
    for key, (_, _, make, args, *_) in field30.CASES.items():
        yield key, make, args, fixed["records"][key]


def inspect(dest):
    row, extra, _, sdk = c.board_delta.inspect(dest)
    c.board_delta.verify_extra(row, extra)
    require(row["source"]["inputs"] == identity(dict(project=row["project"], sdk=sdk))
            and row["source"]["toolchain"] in field30.tool_ids(), "unbound or unreviewed build")
    route = extra["route"]
    return dict(sdk=identity(sdk), project=identity(row["project"]), config=row["config"],
                mode=row["mode"], elf=row["elf"], hex=extra["hex"], bin=extra["bin"],
                image=identity(row["image"]), clocks=identity(extra["rates"]), kernel=row["source"]["kernel"],
                tools=row["source"]["toolchain"], canonical=route["canonical"], rows=route["rows"],
                lean=extra["theorems"])


def compare(old, new):
    require(old.keys() == new.keys() and all(old[k] == new[k] for k in
            ("mode", "tools", "canonical", "rows", "lean", "project", "config", "clocks")),
            "different fixture, commands, policy, clock or tools")
    if old["elf"] == new["elf"]:
        require(all(old[k] == new[k] for k in ("hex", "bin", "image", "kernel")), "inconsistent artifact set")
        return "same-elf"
    return "needs-run"


METADATA = {"vcp", "restore_a", "owner_a"}


def positions(root, campaign, current):
    result = {}
    for k in sorted(METADATA):
        old = c.read(field30.SAVED)["records"][k]
        _, sdk, _, _, project, _ = field30.CASES[k]
        orig = dict(sdk=c.lineage.exact(sdk))
        saved = None if sdk == c.lineage.CAMPAIGN else campaign / "v4/sdk/platform/stm32/src/f407.rs"
        source = delta31.source_pair("f407ve-trial", orig, {"sdk": c.lineage.current()}, saved)
        model = old["program"]["model"]
        a = delta31.load_segments(campaign / project / ".ss/build", old["program"], old, model)
        b = delta31.load_segments(root / k / ".ss/build", current[k], current[k], model)
        result[k] = delta31.location_diff(a, b, source)
    return result


def collect(root, campaign=None, build=False):
    first = {}
    if campaign:
        first = {k: inspect((campaign / folder).resolve()) for k, folder in LEGACY.items()}
    else:
        require(c.digest(SAVED) == PIN, "unreviewed prior experiments")
        first = c.read(SAVED)["first"]
    current = {}
    for key, make, args, _ in cases():
        dest = (root / key).resolve()
        if build:
            require(not dest.exists(), "build in new folders only")
            make(dest, *args)
            links.ss("validate", dest)
            links.ss("build", dest)
        digest = c.digest(dest / ".ss/build/firmware.elf")
        c.confirmed(dest, c.describe(make, *args), digest)
        current[key] = inspect(dest)
    data = dict(schema="ssrtos-endpoint-transfer-1", first=first, current=current,
                original=c.digest(four.SAVED), field=c.digest(field30.SAVED))
    data["metadata"] = positions(root, campaign, current) if campaign else c.read(SAVED)["metadata"]
    return data


def prior(key, data, program):
    if key in LEGACY:
        old = data["first"][key]
        require(old["sdk"] == c.lineage.CAMPAIGN, "incorrect first campaign")
        return old
    src = program["source"]
    p = program["program"]
    return dict(sdk=src["sdk"], project=identity(src["project"]), config=p["config"],
                mode=p["mode"], elf=p["elf"], hex=program["hex"], bin=program["bin"],
                image=identity(program["image"]), clocks=identity(program["rates"]), kernel=src["kernel"],
                tools=src["toolchain"], canonical=src["normalized"]["canonical"],
                rows=src["normalized"]["rows"], lean=p["lean_theorems"])


def check(data):
    require(data["schema"] == "ssrtos-endpoint-transfer-1" and data["original"] == four.SHA == c.digest(four.SAVED)
            and data["field"] == field30.PIN == c.digest(field30.SAVED) and data["first"].keys() == LEGACY.keys()
            and data["current"].keys() == LEGACY.keys() | field30.CASES.keys(), "altered source or experiment list")
    four.replay(c.read(four.SAVED))
    field30.replay(c.read(field30.SAVED))
    sdk = identity(c.lineage.current())
    changed = set()
    for key, make, args, record in cases():
        new = data["current"][key]
        old = prior(key, data, record)
        p = record["program"]
        source, hw, system = c.describe(make, *args)
        require(new["sdk"] == sdk and new["project"] == identity(source) and new["mode"] == system["mode"]
                and hw["mcu"] == p["model"] and p["verified"] and p["artifact"] == "PASS"
                and (old["elf"], old["config"], old["mode"], old["lean"]) ==
                (p["elf"], p["config"], p["mode"], p["lean_theorems"]), "unbound trial " + key)
        require(new["tools"] in field30.tool_ids() and type(new["rows"]) is int and new["rows"] > 0
                and all(c.replay.digest(x) for k, x in new.items() if k not in ("mode", "rows", "lean")),
                "unreviewed identity")
        if compare(old, new) == "needs-run":
            changed.add(key)
    require(changed == {"tf_f4", "vcp", "owner_a", "restore_a"}, "review the exact set of differences")
    require(data["metadata"].keys() == METADATA, "lost location differences")
    for k, d in data["metadata"].items():
        positions = d["locations"]
        offsets = [o for o, x, y, col in positions]
        require(d["kind"] == "source-location" and len(positions) <= d["changed_bytes"] <= 4*len(positions)
                and len(positions) == (12 if k == "vcp" else 9) and offsets == sorted(set(offsets))
                and all(0 <= o <= 131072-16 and not o % 4 and 0 < x < y and col > 0 for o, x, y, col in positions),
                "invalid location proof")
    require(data["current"]["owner_a"] == data["current"]["owner_c"], "not the same application")
    return changed


def negative(data):
    total = 0
    for key, make, args, record in cases():
        old = prior(key, data, record)
        for field in ("project", "tools", "canonical", "config", "clocks"):
            tampered = dict(data["current"][key], **{field: "0"*64})
            try:
                compare(old, tampered)
            except ValueError:
                total += 1
            else:
                raise ValueError("accepted mismatch " + field)
    for key in ("tf_h7", "can_reply", "first_uart_send", "first_back_receive", "twins"):
        changed = deepcopy(data)
        changed["current"][key]["elf"] = "0"*64
        try:
            check(changed)
        except ValueError:
            total += 1
        else:
            raise ValueError("overstated transfer " + key)
    print("PASS", total, "invalid transfers rejected")


def load():
    require(c.digest(SAVED) == PIN, "unreviewed endpoint comparison")
    data = c.read(SAVED)
    check(data)
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--compare", type=Path, help="directory of rebuilt experiments")
    parser.add_argument("--build", type=Path, help="reconstruct the endpoint projects in new folders")
    parser.add_argument("--negative", action="store_true")
    args = parser.parse_args()
    require(not (args.compare and args.build), "select one source")
    data = load()
    if args.compare or args.build:
        require(data == collect(args.compare or args.build, build=bool(args.build)), "nonreproducible endpoints")
    print("PASS 16 endpoint builds, 12 unchanged. Historical results only for tf_f4, vcp, owner_a and restore_a.")
    if args.negative:
        negative(data)

"""Export a review dossier. No signature, privilege grant, deployment or release decision."""
import argparse
from copy import deepcopy
import json
import os
from pathlib import Path
from common import ROOT, LOCAL, fingerprints, require, run, save, sha

MARK = "PROTECTED"


def digest(data):
    return sha(json.dumps(data, sort_keys=True, separators=(",", ":")).encode())


def read(folder, name):
    path = folder / name
    require(path.resolve(strict=True) == path.absolute() and path.is_file(), "non-local artifact")
    return path.read_bytes()


def load(project):
    require(project.resolve(strict=True) == project.absolute(), "redirected project")
    folder = project / ".ss/build"
    cli = ROOT / "target/debug" / ("ss.exe" if os.name == "nt" else "ss")
    check = json.loads(run(cli, "verify", project, "--json",
                           env=dict(os.environ, SSRTOS_SDK=str(ROOT))))
    require(check["ok"], "independent CLI verification failed")
    manifest = read(folder, "evidence.json")
    require(sha(manifest) == read(folder, ".complete").decode().strip(), "incomplete evidence")
    data = json.loads(manifest)
    assets = {name: read(folder, name) for name in (
        "firmware.bin", "firmware.elf", "toolchain.json", "commands.json",
        "image.json", "resolved.json", "proof.json", "Evidence.lean")}
    for i, _ in enumerate(data["project"]["system"]["apps"]):
        for ext in ("elf", "bin"):
            name = f"app_{i}/app.{ext}"
            assets[name] = read(folder, name)
    return data, assets, check["data"]


def validate_policy(system, tool, proof):
    k = system["kernel"]
    b = system["build"]
    require(system["mode"] == "Protected" and k["mpu"] and k["recovery"] and k["enforce_permissions"]
            and k["frame_ticks"] > 0 and system["windows"], "unpartitioned execution")
    require(b["opt"] == "0" and not b["lto"] and b["lean"] and b["impact"], "build policy")
    require(tool["policy"] == "protected-v1" and tool["direct_rustc"]
            and not tool["third_party_firmware_extensions"]
            and not tool["project_cargo_configs"] and not tool["environment_keys"]
            and tool["profile_sha256"] == sha((ROOT / "tools/profiles/protected-v1.toml").read_bytes()),
            "unapproved build context")
    require(proof["status"] == "MODEL_AND_NUMERIC_CHECKS_PASSED" and proof["theorems"] > 0
            and all(proof[k] == "UNKNOWN" for k in ("hardware_time_status", "binary_semantics_status",
                                           "implementation_refinement_status", "schedulability_status")),
            "missing proof or unsupported claim")


def take_range(base, size, memory, occupied):
    end = base + size
    require(type(base) is int and type(size) is int and size >= 1024 and (size & (size-1)) == 0 and base % size == 0 and
            memory["base"] <= base < end <= min(2**32, memory["base"] + memory["capacity"]),
            "bad partition range")
    require(all(end <= lo or base >= hi for lo, hi in occupied), "overlapping partitions")
    occupied.append((base, end))


def check_partitions(project, image):
    # Independently pack each power-of-two allocation from the upper end.
    maximum = {}
    floor = {"flash": 0x4000, "ram": 0x6000}
    for key in floor:
        target = image[key]
        require(target["capacity"] == project["hardware"][key+"_bytes"], "wrong memory size")
        maximum[key] = target["base"] + target["capacity"]
    for spec, item in zip(project["system"]["apps"], image["applications"], strict=True):
        region = item["partition"]
        for key in maximum:
            length = spec[key + "_bytes"]
            require(type(length) is int and length >= 1024, "partition size")
            maximum[key] = (maximum[key] // length - 1) * length
            require(region[key] == maximum[key] >= image[key]["base"] + floor[key], "partition layout")
        top = maximum["ram"] + spec["ram_bytes"]
        require(len(region["stacks"]) == len(spec["threads"]) > 0, "stack count")
        for base, thread in zip(region["stacks"], spec["threads"], strict=True):
            n = thread["stack_bytes"]
            top -= n
            require(top == base and n >= 512 and n % 32 == 0, "stack placement")
        require(top >= maximum["ram"] + max(32, item["private_data_bss"]), "data overlaps stack")
    ram = image["ram"]
    require(image["flash"]["kernel_limit"] == maximum["flash"] and ram["msp"] == 16384 and
            ram["base"] + ram["kernel_and_unpartitioned_segments"] <= maximum["ram"] - ram["msp"],
            "privileged reservation")


def dossier(data, assets, checked):
    image, tools, proof, project = (json.loads(assets[name + ".json"]) for name in
                                    ("image", "toolchain", "proof", "resolved"))
    require(data["schema"] == 2 and data["project"] == project, "configuration conflict")
    system = project["system"]
    validate_policy(system, tools, proof)
    require(checked["status"] == MARK and checked["image"] == image["outcome"] == "IMAGE_CONSISTENT"
            and not any((data["simulation"], image["simulation"], checked["simulation"]))
            and checked["mode"] == image["mode"] == system["mode"]
            and checked["verification"]["scope"] == "artifact"
            and checked["verification"]["status"] == "PASS" and checked["lean_theorems"] == proof["theorems"],
            "profile mismatch")
    for filename, content in assets.items():
        require(data["files"].get(filename) == sha(content), "artifact digest mismatch " + filename)
    for ext in ("elf", "bin"):
        require(sha(assets["firmware." + ext]) == checked[ext+"_sha256"] == image[ext+"_sha256"],
                "firmware identity")
    require(data["toolchain"] == sha(assets["toolchain.json"]) and
            data["command_digest"] == sha(assets["commands.json"]), "recipe mismatch")
    full = assets["firmware.bin"]
    flash, ram = image["flash"], image["ram"]
    size = flash["kernel_limit"] - flash["base"]
    require(0 < size <= len(full) <= flash["capacity"] and sha(full[:size]) == data["kernel"],
            "privileged load mismatch")
    flash_used = [(flash["base"], flash["kernel_limit"])]
    ram_used = []
    count = len(system["apps"])
    require(count == len(image["applications"]) == len(data["images"]) == len(data["dependencies"]) > 0,
            "incomplete set")
    check_partitions(project, image)
    apps = {}
    for i, (app, part) in enumerate(zip(system["apps"], image["applications"], strict=True)):
        name, region = app["name"], part["partition"]
        require(name not in apps and name == part["name"] == region["app"], "identity mismatch")
        for key, memory, occupied in (("flash", flash, flash_used), ("ram", ram, ram_used)):
            require(app[key + "_bytes"] == region[key + "_bytes"], "reservation differs")
            take_range(region[key], region[key+"_bytes"], memory, occupied)
        offset = region["flash"] - flash["base"]
        blob = assets[f"app_{i}/app.bin"]
        elf = assets[f"app_{i}/app.elf"]
        require(sha(blob) == part["bin_sha256"] == data["images"][name] and
                sha(elf) == part["elf_sha256"], "application image mismatch")
        require(0 < len(blob) <= region["flash_bytes"] and blob == full[offset:offset+len(blob)],
                "application not present verbatim at declared address")
        deps = data["dependencies"][name]
        require(all(deps.get("project/"+s) == data["inputs"]["project"][s] for s in app["sources"]),
                "missing source")
        apps[name] = {
            "elf": sha(elf), "bin": sha(blob), "contract": digest(app), "dependencies": digest(deps),
            "partition": region, "permissions": app["permissions"], "supervises": app["supervises"],
            "budget_ticks": app["budget_ticks"], "replenish_ticks": app["replenish_ticks"],
            "drivers": [d["name"] for d in app.get("drivers", [])], "origin_reviewed": False,
            "assumptions_reviewed": False, "privilege": "unprivileged application",
        }
    return {
        "status": MARK, "mcu": project["hardware"]["mcu"], "kernel_load": data["kernel"],
        "project": sha(assets["resolved.json"]), "firmware_elf": checked["elf_sha256"],
        "toolchain": data["toolchain"], "commands": data["command_digest"],
        "model": sha(assets["Evidence.lean"]), "windows": system["windows"],
        "apps": apps, "isolation_review_input_only": True, "approved": False, "automatic_credit": False,
    }


def expect_denial(fn):
    try:
        fn()
    except (ValueError, KeyError, TypeError):
        return
    raise AssertionError("incomplete dossier accepted")


def controls(data, assets, checked):
    first, _ = data["project"]["system"]["apps"]
    name = first["name"]
    for key, value in (("status", "STANDARD"), ("simulation", True), ("mode", "Standard"),
                       ("lean_theorems", 0), ("verification", {"scope":"artifact", "status":"UNKNOWN"})):
        expect_denial(lambda: dossier(data, assets, checked | {key:value}))
    for key in ("kernel", "toolchain", "command_digest"):
        expect_denial(lambda: dossier(data | {key:"0"*64}, assets, checked))
    expect_denial(lambda: dossier(data | {"images": {name:data["images"][name]}}, assets, checked))
    for key in ("app_0/app.elf", "app_1/app.bin", "proof.json"):
        expect_denial(lambda: dossier(data, assets | {key:assets[key]+b" "}, checked))
    system = data["project"]["system"]
    proof = json.loads(assets["proof.json"])
    tool = json.loads(assets["toolchain.json"])
    for key in ("mpu", "recovery", "enforce_permissions"):
        bad = system | {"kernel": system["kernel"] | {key:False}}
        expect_denial(lambda: validate_policy(bad, tool, proof))
    expect_denial(lambda: validate_policy(system | {"mode":"Standard"}, tool, proof))
    expect_denial(lambda: validate_policy(system, tool, proof | {"hardware_time_status":"PASS"}))
    # Even internally rehashed inputs must not hide a partition overlap or
    # a difference between a standalone app and its embedded copy.
    for edit in ("overlap", "byte", "kernel_ram", "stack", "msp", "capacity"):
        test, items, summary = deepcopy(data), dict(assets), dict(checked)
        image = json.loads(items["image.json"])
        parts = [p["partition"] for p in image["applications"]]
        if edit == "overlap":
            parts[1]["ram"] = parts[0]["ram"]
        elif edit == "kernel_ram":
            parts[0]["ram"] = image["ram"]["base"]
        elif edit == "stack":
            parts[0]["stacks"][0] -= 32
        elif edit == "msp":
            image["ram"]["msp"] = 0
        elif edit == "capacity":
            image["flash"]["capacity"] *= 2
        else:
            blob = bytearray(items["firmware.bin"])
            blob[parts[0]["flash"] - image["flash"]["base"]] ^= 1
            items["firmware.bin"] = bytes(blob)
            summary["bin_sha256"] = image["bin_sha256"] = sha(blob)
            test["files"]["firmware.bin"] = sha(blob)
        items["image.json"] = json.dumps(image).encode()
        test["files"]["image.json"] = sha(items["image.json"])
        expect_denial(lambda: dossier(test, items, summary))


def main(args):
    if args.project:
        print(json.dumps(dossier(*load(args.project.absolute())), ensure_ascii=False, indent=2))
        return
    results = {}
    for board in ("f407ve", "g474rc", "h743zi"):
        source = load(LOCAL / "current" / (board + "-lifecycle"))
        results[board] = dossier(*source)
        controls(*source)
        print("PASS", board, "two application byte comparisons and 23 denial controls", flush=True)
    save("current/admission.json", {"fixtures":results, "inputs":fingerprints(["tests/assurance/admission.py",
         "tools/profiles/protected-v1.toml"]), "automatic_credit":False}, args.check)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--project", type=Path)
    options.add_argument("--check", action="store_true")
    main(parser.parse_args())

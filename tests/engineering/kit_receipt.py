"""Replay the local 6e9e42a kit handoff. No compiler, probe or installer is invoked."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from zipfile import ZipFile

from port_evidence import negative
from kit_layout import require

LAB = Path(__file__).resolve().parent
GIT = "6e9e42a0f8a8c22778224f7f1723cdf8a31f012c"
NAMES = {"STM32F407VET6": "f407ve", "STM32H743ZIT6": "h743zi", "STM32G474RET6": "g474re",
         "STM32G474RCT6": "g474rc", "STM32L476RGT6": "l476-ioc"}
SNAPSHOT = "a01326d5730707573943a6a2982a5adf5fc15701f3c7df6da863b696bcc2621a"
NATIVE = {"STM32F407VET6", "STM32H743ZIT6", "STM32G474RET6"}
WINDOWS = "SSRTOS-0.1.0-windows-x64.zip"
SETUP = "SSStudio-Setup-0.1.0-6e9e42a.exe"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def check(data):
    host = data["host"]
    release, test, extra, setup, source, comparison = (host[k] for k in
        ("release", "mode-kit", "mode-reference", "setup", "source", "sdk-layouts"))
    require(all(item["git"] == GIT for item in (release, test, extra, comparison, release["installer"]))
            and setup["source"] == source["revision"] == GIT, "mixed revisions")
    require(release["authorization"] == "HOLD" and release["public"] is False
            and release["hardware"] == source["hardware"] == "NOT_RUN"
            and release["historical_alpha"] == "NOT_TRANSFERRED"
            and test["physical"] == extra["physical"] == comparison["hardware"] == "NOT RUN",
            "unexpected evidence transfer")
    packages, tools = release["packages"], release["distribution_assets"]
    require(set(packages) == {WINDOWS, SETUP, "ssrtos-0.1.0.vsix", "SSRTOS-0.1.0-sdk.zip",
                              "SSRTOS-0.1.0-examples.zip"}, "wrong package set")
    require(release["installer"]["signed"] is False and setup["installer"] ==
            dict(packages[SETUP], archive=packages[WINDOWS]["sha256"])
            and all(release["installer"][k] == v for k, v in setup["installer"].items())
            and setup["WebView2"]["status"] == setup["status"] == "PASS"
            and {"new", "source-edit", "build", "verify", "identify-plan"} <= set(setup["WebView2"]["steps"])
            and source["sdk"] == packages["SSRTOS-0.1.0-sdk.zip"]["sha256"]
            and set(source["targets"]) == {"F407", "L476"}
            and all(v["status"] == "PASS" for v in source["targets"].values()), "host scope")
    prior = json.loads((LAB/"mode-kit.json").read_bytes())
    require(test["cli"] == tools["dist/ss.exe"]["sha256"] == comparison["cli"] == prior["cli"]
            and test["verifier"] == tools["dist/ss-verify.exe"]["sha256"]
            and test["starter_comparison"] == prior["starter_comparison"]
            and test["test"] == extra["test"] == prior["test"]
            and test["status"] == extra["status"] == comparison["status"] == "PASS", "tool mismatch")
    rows = test["projects"] + extra["projects"]
    by_part = {p["mcu"]: p for p in rows}
    require(len(rows) == len(NAMES) and by_part.keys() == NAMES.keys()
            and set(comparison["cases"]) == NATIVE, "unexpected target")
    for part, row in by_part.items():
        sim = row.get("simulation")
        require(row["embedded"] and row["moved"] and not row["external_devices"] and row["build"]["checks"] > 0
                and (sim is None if part == "STM32G474RCT6" else sim and sim["result"] == "TICKS 3"),
                "different starter scope")
    images = json.loads((LAB/"reference-images.json").read_bytes())["images"]
    for part, case in comparison["cases"].items():
        a, b = case["shared"], case["embedded"]
        actual = by_part[part]["build"]
        require(all(case[k] is True for k in ("same_client", "same_project_name", "identical_config_files",
                    "rust_path_set_after_remap_equal", "shared_matches_reference_excluding_stamp"))
                and all(a[k] == images[part][k] for k in ("offset", "program", "report"))
                and all(b[k] == actual[k] for k in ("elf", "flash", "ram"))
                and b["bin"] == actual["binary"] and a["configuration"] == b["configuration"]
                and a["program"] != b["program"] and a["bin"] != b["bin"]
                and b["ram"] == a["ram"] and a["paths"] == b["paths"] == 36
                and b["path_bytes"] - a["path_bytes"] == b["flash"] - a["flash"] ==
                case["flash_delta_bytes"] == 396, "layout comparison mismatch")


def check_local(data, preview, review, projects):
    host = data["host"]
    if preview:
        require(json.loads((preview/"release.json").read_bytes()) == host["release"], "different release")
        for name, asset in host["release"]["packages"].items():
            path = preview/name
            require(path.stat().st_size == asset["bytes"] and digest(path) == asset["sha256"], name)
        with ZipFile(preview/WINDOWS) as z:
            manifest = z.read("SSRTOS-0.1.0-windows-x64/project-sdk.json")
            require(sha256(manifest).hexdigest() == SNAPSHOT, "different embedded SDK")
    if review:
        require(digest(review) == data["review_sha256"], "different review archive")
        with ZipFile(review) as z:
            for key, item in host.items():
                require(json.loads(z.read("SSRTOS-6e9e42a-review/host/"+key+".json")) == item, key)
    if projects:
        for row in host["mode-kit"]["projects"] + host["mode-reference"]["projects"]:
            path = projects/NAMES[row["mcu"]]
            lock = json.loads((path/"ssrtos.lock").read_bytes())
            sdk = path/"ssrtos"
            manifest = (sdk/"project-sdk.json").read_bytes()
            require(all(digest(path/(k+".toml")) == row[k] for k in ("system", "hardware"))
                    and lock["origin"] == GIT and lock["layout"] == "embedded"
                    and lock["snapshot"] == sha256(manifest).hexdigest() == SNAPSHOT, "changed project")
            files = json.loads(manifest)["files"]
            require(digest(path/"client.c") == files["examples/protected_app/client.c"]
                    and all(digest(sdk/k) == v for k, v in files.items()), "changed SDK or client")
            for label in ("build", "simulation"):
                if label in row:
                    folder = path/".ss"/label
                    require(digest(folder/"firmware.elf") == row[label]["elf"] and
                            digest(folder/"firmware.bin") == row[label]["binary"], "different image")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for flag in ("--preview", "--review", "--projects"):
        parser.add_argument(flag, type=Path)
    args = parser.parse_args()
    require(__debug__, "use Python with assertions enabled")
    saved = json.loads((LAB/"preview-6e9e42a.json").read_bytes())
    checks = [(("host", "release", "public"), True), (("host", "mode-kit", "physical"), "PASS"),
              (("host", "setup", "source"), "0"*40), (("host", "source", "sdk"), "0"*64),
              (("host", "mode-reference", "projects", 0, "moved"), False)]
    for name in sorted(NATIVE):
        key = ("host", "sdk-layouts", "cases", name)
        for layout, field, value in [("shared", "program", "0"*64), ("embedded", "bin", "0"*64),
                                     ("embedded", "configuration", "0"*64), ("shared", "paths", 0),
                                     ("embedded", "flash", 1)]:
            checks.append((key + (layout, field), value))
    total = negative(check, saved, checks)
    check_local(saved, args.preview, args.review, args.projects)
    print("PASS historical kit receipts, 5 projects, 3 SDK comparisons,", total, "rejected changes")
    print("Compared local inputs:", ", ".join(k for k, v in vars(args).items() if v) or "records only")

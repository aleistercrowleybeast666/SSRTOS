"""Create editable copies of the three STM32 demos. Never opens a probe or serial port."""
import argparse
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import quote

import release

ROOT = Path(__file__).resolve().parents[1]
ACCEPTANCE = ROOT / "tests/acceptance"
sys.path.insert(0, str(ACCEPTANCE))
import board_delta as delta
from board_delta import require

PROJECTS = {
    "f407ve-multiboard": "multiboard_demo",
    "g474rc-multiboard": "multiboard_demo",
    "h743zi-multiboard": "multiboard_demo",
    "f407ve-display_demo": "display_demo",
    "h743zi-storage_demo": "storage_demo",
}


def link(folder, target):
    """Use portable relative links on one volume, file URIs between volumes."""
    try:
        relative = os.path.relpath(target, folder)
    except ValueError:
        return target.as_uri()
    return quote(Path(relative).as_posix())


def invoke(tool, *args):
    binary = delta.baseline.accept.tool(tool)
    command = [binary, *args]
    if tool == "ss":
        command.append("--json")
    result = subprocess.run(command, cwd=ROOT, capture_output=True, stdin=subprocess.DEVNULL, timeout=900)
    if result.returncode:
        detail = (result.stdout + result.stderr).decode("utf-8", "replace")[-1400:]
        raise ValueError(f"{binary.name} {args[0]} exited {result.returncode}\n{detail}")
    response = json.loads(result.stdout)
    if tool == "ss":
        require(response["ok"] is True, "CLI returned an unsuccessful result")
        return response["data"]
    return response


def create(output, key):
    template = PROJECTS[key]
    board = key.split("-")[0]
    mcu = delta.replay.prepare.BOARDS[board][0]
    folder = output / mcu / template
    override = ("--mcu", mcu) if template == "multiboard_demo" else ()
    invoke("ss", "new", folder, template, *override)
    # Only adjust links in the new copy. Application and SDK sources remain untouched.
    readme = folder / "README.md"
    text = readme.read_text("utf8")
    updated = re.sub(r"\]\(\.\./\.\./(?=(?:docs|tests)/)", "](" + link(folder, ROOT) + "/", text)
    if updated != text:
        readme.write_text(updated, encoding="utf8", newline="\n")
    config = invoke("ss", "validate", folder)
    require(config["system"]["name"] == template and config["hardware"]["mcu"] == mcu,
            "wrong template or MCU " + key)
    mode = config["system"]["mode"]
    require(mode == ("Protected" if override else "Standard"), "unexpected mode " + key)
    return dict(project=folder.relative_to(output).as_posix(), mcu=mcu, mode=mode,
                clock_hz=config["hardware"]["cpu_hz"], artifact="UNKNOWN", reference="UNKNOWN")


def build(output, key, project, builds):
    """Credit only the existing board comparison and independent image verification."""
    folder = output / project["project"]
    invoke("ss", "build", folder)
    delta.check_project(builds, key, folder)
    image = invoke("ss-verify", folder, "build")
    out = folder / ".ss/build"
    report = delta.replay.read(out / "report.json")
    scopes = report["verification"]["scopes"]
    row, extra = builds["runs"][key], builds["extra"][key]
    hashes = {ext: delta.digest(out / ("firmware." + ext)) for ext in ("elf", "hex", "bin")}
    require(image == report["image"] and image["outcome"] == "IMAGE_CONSISTENT"
            and image["simulation"] is False and scopes["artifact"] == "PASS"
            and image["mode"] == row["mode"] == project["mode"]
            and image["clock_tree"]["cpu_hz"] == project["clock_hz"]
            and hashes == dict(elf=row["elf"], hex=extra["hex"], bin=extra["bin"])
            and all(image[k + "_sha256"] == v for k, v in hashes.items()), "unexpected image " + key)
    project.update(artifact=scopes["artifact"], reference="PASS", verification=scopes, artifact_sha256=hashes,
                   flash_bytes=image["flash"]["programmed_bytes"], ram_bytes=image["ram"]["loaded_or_reserved"],
                   commands_compared=extra["route"]["rows"], configuration_sha256=image["configuration_sha256"],
                   normalized_commands_sha256=extra["route"]["canonical"], toolchain_sha256=row["source"]["toolchain"],
                   evidence_sha256=delta.digest(out / "evidence.json"))


def publish(output, revision, projects):
    bundle = dict(schema=1, sdk=link(output, ROOT), git=revision, projects=projects,
                  hardware_run=False, reference="tests/alpha/results/rebuild.json",
                  observations="tests/alpha/results/retest.json")
    cli = delta.baseline.accept.tool("ss")
    studio = ROOT / ("dist" if revision else "tools/studio/out") / "SSStudio.exe"
    data = dict(bundle, cli=link(output, cli),
                studio=link(output, studio) if os.name == "nt" and studio.is_file() else None)
    template = (ACCEPTANCE / "projects.html.in").read_text("utf8")
    require(template.count("@@DATA@@") == 1 and "@@SDK@@" in template, "invalid project page template")
    page = template.replace("@@SDK@@", bundle["sdk"]).replace(
        "@@DATA@@", json.dumps(data, ensure_ascii=True, separators=(",", ":")).replace("<", r"\u003c"))
    for name, content in (("PROJECTS.json", json.dumps(bundle, indent=2) + "\n"), ("START.html", page)):
        with (output / name).open("x", encoding="utf8", newline="\n") as stream:
            stream.write(content)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("output", type=Path, help="new folder to create, never an existing workspace")
    parser.add_argument("--only", action="append", choices=PROJECTS, help="select a configuration, repeatable")
    parser.add_argument("--sources-only", action="store_true", help="create and validate without building or comparing")
    args = parser.parse_args()
    output = args.output.absolute()
    keys = args.only or list(PROJECTS)
    if len(keys) != len(set(keys)):
        parser.error("each configuration may be selected only once")
    if output.exists() or output.is_symlink():
        parser.error("output already exists, choose a new directory")
    os.environ["SSRTOS_SDK"] = str(ROOT)
    os.environ.pop("SSRTOS_CLI", None)
    revision = release.check_installed(ROOT)["git"] if (ROOT / "manifest.json").is_file() else None
    if not args.sources_only:
        sys.path.insert(0, str(ROOT / "tests/alpha"))
        from retest import full_set
        # Archive replay also prints historical device operations. Keep them out of
        # the preparation log so they cannot be mistaken for activity on a board.
        print("Checking existing board records offline", flush=True)
        with redirect_stdout(StringIO()):
            builds, matches = full_set()
            require(all(matches[k][0] == "PASS" for k in keys), "missing Alpha reference")
    output.mkdir(parents=True, exist_ok=False)
    output = output.resolve(strict=True)
    projects = {key: create(output, key) for key in keys}
    if not args.sources_only:
        for key, project in projects.items():
            print("Building", key, flush=True)
            build(output, key, project, builds)
    publish(output, revision, projects)
    status = "sources only, no artifact checks" if args.sources_only else "verified and matched to recorded images"
    print(f"{len(projects)} projects, {status}, no board access\n{output / 'START.html'}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as error:
        raise SystemExit(f"Preparation failed. Keep any created files for diagnosis. {error}") from None

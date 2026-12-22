"""Check a clean standalone source SDK and the published first steps. No board access."""
import argparse
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile

import alpha_release as a
from alpha_release import require, binding, kit

SMOKE = runpy.run_path(str(a.ROOT / "scripts/check-release.py"))


def test(src, examples, work):
    env = SMOKE["environment"](src / "target/debug")
    env.update(SSRTOS_SDK=str(src), CARGO_BUILD_JOBS="2", CARGO_NET_OFFLINE="true")
    require(not (src / ".git").exists() and not (src / "dist").exists(), "source archive must stand alone")

    def run(*args, cwd=work, limit=600):
        proc = subprocess.run(args, cwd=cwd, env=env, capture_output=True, timeout=limit, stdin=subprocess.DEVNULL)
        require(proc.returncode == 0, f"{args[0]} {args[1]} exited {proc.returncode}\n" +
                (proc.stdout + proc.stderr).decode("utf8", "replace")[-1400:])
        return proc.stdout

    tools = src / "target/debug"

    def cli(*args):
        r = json.loads(run(tools / "ss.exe", *args, "--json"))
        require(r["ok"], args[0])
        return r["data"]

    run(sys.executable, src / "scripts/build-cli.py", cwd=src)
    require(Path(cli("doctor")["sdk"]).samefile(src), "CLI selected a different SDK")
    cli_count = SMOKE["check_catalog"](src, cli("catalog"))
    print("PASS offline source-only CLI and verifier,", cli_count, "templates", flush=True)
    references = {(r["example"], r["output"]): r for r in
                  binding.load(src / a.FIXTURES / "templates.json")["images"]}
    images = []
    for name, template, options, mode in [
            ("SSRTOS-Sampler", "components", ("--mcu", "STM32F407VET6"), "Standard"),
            ("SSRTOS-Storage", "dual_storage", (), "Protected")]:
        project = work / name
        cli("new", project, template, *options)
        now = cli("validate", project)
        expected = (mode, "STM32F407VET6")
        require((now["system"]["mode"], now["hardware"]["mcu"]) == expected, "wrong starter")
        for member in (project / "system.toml", *project.glob("*.c"), *project.glob("*.rs")):
            require(member.read_bytes() == examples["examples/" + template + "/" + member.name],
                    "different standalone example " + member.name)
        for command, key in [("build", "build"), ("test", "simulation")]:
            output = cli(command, project)
            checked = cli("verify", project, *(["--simulation"] if key == "simulation" else []))
            run(tools / "ss-verify.exe", project, key)
            directory = project / ".ss" / key
            elf = binding.digest(directory / "firmware.elf")
            require(checked["verification"]["status"] == "PASS" and checked["elf_sha256"] == elf
                    and output["image"] == "IMAGE_CONSISTENT", "inconsistent starter artifacts")
            if key == "build":
                cli("report", project)
                require((directory / "report.md").is_file(), "missing report")
            else:
                require("RESULT 0 FAULTS 0" in output["simulation"], "unexpected startup")
            if mode == "Protected":
                ref = references[(template, key)]
                require(output["status"] == "PROTECTED" and elf == ref["elf_sha256"]
                        and output["lean_theorems"] == ref["theorems"] > 0
                        and checked["bin_sha256"] == ref["bin_sha256"], "changed Protected image or theorem count")
            images.append(dict(template=template, mcu=expected[1], output=key, mode=mode, elf=elf,
                               bin=checked["bin_sha256"], theorems=output.get("lean_theorems")))
            print("PASS", template, key, elf, flush=True)
    return dict(images=images, templates=cli_count)


def check(folder, save=None):
    a.verify(folder)
    meta, git = a.identity()
    names = binding.names(meta)
    files = binding.verify_files(folder, git, meta)
    source = a.read_subset(folder / names["sdk"])
    examples = a.read_subset(folder / names["examples"])
    for key, items in (("sdk", source), ("examples", examples)):
        record = json.loads(items[a.PACKAGE])
        require(record["release"] == meta and record["git"] == git and record["role"] == key,
                "different SDK revision")
    with tempfile.TemporaryDirectory(prefix="ss-source-") as tmp:
        work = Path(tmp).resolve()
        src = work / "源代码 SDK"
        for name, raw in source.items():
            dest = src / name
            dest.parent.mkdir(exist_ok=True, parents=True)
            with dest.open("xb") as out:
                out.write(raw)
        result = test(src, examples, work)
        require(all((src / k).read_bytes() == v for k, v in source.items()), "modified SDK files")
        if save:
            with save.open("xb") as out:
                out.write(a.encode(dict(schema="ssrtos-source-smoke-1", git=git, hardware=False,
                                        inputs={k: files[names[k]] for k in ("sdk", "examples")}, **result)))
        print("PASS standalone SDK, examples and dual storage, no probes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path, required=True)
    parser.add_argument("--save", type=Path)
    opts = parser.parse_args()
    check(opts.assets.resolve(), opts.save)

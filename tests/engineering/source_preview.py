"""Rebuild the local source-only preview and use it outside Git. No devices or global installation."""
from argparse import ArgumentParser
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from independent_sdk import environment, hashfile, need, call
import local_preview as preview


def compile_cli(root, env):
    need(not any((p/".git").exists() for p in (root, *root.parents)), "test needs isolation from Git")
    need(not (root/"dist").exists() and not (root/"target").exists(), "binary output in source SDK")
    need(not Path(env["CARGO_HOME"]).exists(), "expected an empty Cargo home")
    subprocess.run([sys.executable, root/"scripts/build-cli.py"],
                   cwd=root, env=env, check=True, timeout=600)
    return root/"target/debug/ss.exe"


def create(root, work, env, cli, db):
    args = (["--ioc", root/"tests/host/fixtures/l476-reference.ioc", "--db", db] if db
            else ["--mcu", "STM32F407VET6"])
    target = work/("L476" if db else "F407")
    command = ["new", target, "minimal", *args]
    plan = call(cli, env, *command, "--preview", cwd=work)
    need(not target.exists() and plan["sdk"]["layout"] == "embedded", "default layout")
    call(cli, env, *command, "--review", plan["review"], cwd=work)
    sdk = target/"ssrtos"
    lock = json.loads((target/"ssrtos.lock").read_bytes())
    need(lock["snapshot"] == hashfile(sdk/preview.kit.sdk.MANIFEST) and
         lock["layout"] == "embedded", "snapshot mismatch")
    for key in ("LICENSE", "THIRD_PARTY.md", "Cargo.lock", "docs/dependencies.json"):
        need(hashfile(root/key) == hashfile(sdk/key), key)
    need(not (target/"LICENSE").exists(), "application license changed")
    if db:
        need((target/"cubemx/board.ioc").read_bytes() == args[1].read_bytes(), "lost IOC reference")
    return target


def check(folder, db):
    git = preview.verify(folder)
    pack = folder/preview.zip_name("sdk")
    files = preview.subsets.read_subset(pack)
    with tempfile.TemporaryDirectory(prefix="ss-source-") as tmp:
        base = Path(tmp).resolve()
        work = base/"交接 示例"
        work.mkdir()
        root = base/"离线 SDK"
        for name, data in files.items():
            out = root/name
            out.parent.mkdir(exist_ok=True, parents=True)
            out.write_bytes(data)
        env = environment(base)
        for key in list(env):
            if (key.startswith("SSRTOS_") and key != "SSRTOS_HOME") or key in (
                    "CARGO_TARGET_DIR", "CARGO_ENCODED_RUSTFLAGS", "RUSTFLAGS"):
                del env[key]
        env.update(CARGO_PROFILE_DEV_DEBUG="0", CARGO_BUILD_JOBS="4", PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1")
        cli = compile_cli(root, env)
        need(Path(call(cli, env, "doctor", cwd=work)["sdk"]).samefile(root), "unexpected SDK")
        projects = [create(root, work, env, cli, None)]
        if db is not None:
            projects.append(create(root, work, env, cli, db))
        need(all((root/name).read_bytes() == data for name, data in files.items()),
             "building the tools or project changed a source SDK file")
        # Both failures must leave no partial application behind.
        receipt = root/preview.subsets.PACKAGE
        displaced = receipt.with_suffix(".old")
        receipt.rename(displaced)
        for key in ("no_receipt", "changed_notice"):
            if key == "changed_notice":
                displaced.rename(receipt)
                notice = root/"notices/rust/licenses/MIT.txt"
                notice.write_bytes(notice.read_bytes() + b"test")
            call(cli, env, "new", work/key, "minimal", cwd=work, reject="SS640")
            need(not (work/key).exists(), key)
        root.rename(base/"原安装已移走")
        env.update(STM32CUBEMX_DB=str(base/"no-database"), STM32CUBEMX_HOME=str(base/"no-database"))
        report = dict(revision=git, sdk=hashfile(pack), hardware="NOT_RUN",
                      rejections=["no_receipt", "changed_notice"], targets={})
        for project in projects:
            launcher = project/"ss.cmd"
            status = call(launcher, env, "sdk", "status", cwd=project)
            need(status["status"] == "MATCH" and status["compatible_cli"], "embedded SDK mismatch")
            build = call(launcher, env, "build", cwd=project)
            verify = call(launcher, env, "verify", cwd=project)
            need(verify["verification"]["status"] == "PASS" and
                 verify["verification"]["scope"] == "artifact", "verification")
            report["targets"][project.name] = dict(status="PASS", elf=verify["elf_sha256"],
                flash=build["flash_programmed"], ram=build["ram_reserved"])
        return report


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("preview", type=Path)
    parser.add_argument("--db", type=Path, help="include local CubeMX L476 IOC migration")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    result = check(args.preview.resolve(strict=True), args.db.resolve(strict=True) if args.db else None)
    if args.out:
        with args.out.open("x", encoding="utf8", newline="\n") as out:
            json.dump(result, out, sort_keys=True, indent=2)
            out.write("\n")
    print("PASS standalone source preview", result)

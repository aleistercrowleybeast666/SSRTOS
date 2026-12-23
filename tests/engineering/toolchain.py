"""Windows-only acceptance for tool discovery and explicitly reviewed installs.
Downloads are opt-in. Tests operate inside a disposable external tool directory.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]


def verify(opts):
    ss = opts.cli.resolve(strict=True)
    ambient = os.environ.copy()

    def cli(*args, env=ambient, error=None):
        cp = subprocess.run([ss, "toolchain", *args, "--json"], env=env,
                            capture_output=True, timeout=1700, stdin=subprocess.DEVNULL)
        reply = json.loads(cp.stdout)
        if error:
            assert cp.returncode and reply.get("code") == error, reply
            return
        assert cp.returncode == 0 and reply["ok"], reply
        return reply["data"]

    result = {"schema": 1, "scope": "host only, no connected devices",
              "cli": hashlib.file_digest(ss.open("rb"), "sha256").hexdigest(), "tested": {}}
    for part, target in (("STM32F407VET6", "thumbv7em-none-eabihf"), ("STM32F103C8T6", "thumbv7m-none-eabi")):
        d = cli("list", "--mcu", part)
        assert d["rust_target"] == target and d["target_installed"] and d["standard_tools_present"], d
        result[part] = {"target": target, "protected_tools": d["protected_versions_match"],
                        "components": {c["name"]: c["state"] for c in d["components"]}}
    cli("install", "unsupported", error="SS650")
    cli("list", "--mcu", "UNKNOWN", error="SS650")
    with tempfile.TemporaryDirectory(prefix="独立 工具-") as tmp:
        home = Path(tmp)
        env = {**ambient, "SS_TOOLS": str(home / "工具 链"), "PATH": os.path.join(os.environ["SystemRoot"], "System32")}
        for key in ("RUSTUP_HOME", "CARGO_HOME", "SSRTOS_PATH_ONLY"):
            env.pop(key, None)
        missing = cli("list", env=env)
        assert not missing["standard_tools_present"] and not missing["target_installed"]
        assert all(c["state"] == "MISSING" for c in missing["components"]), missing
        pin = home / "local.zip"
        pin.write_bytes(b"deliberate bad digest")
        args = ("install", "arm", "--archive", str(pin))
        plan = cli(*args, env=env)
        assert not plan["downloads"] and not plan["applied"] and not Path(env["SS_TOOLS"]).exists()
        cli(*args, "--apply", env=env, error="SS650")
        cli(*args, "--apply", "--review", "a"*64, env=env, error="SS650")
        cli(*args, "--apply", "--review", plan["review"], env=env, error="SS651")
        assert not Path(plan["destination"]).exists()
        occupied = Path(plan["destination"])
        occupied.mkdir()
        keep = occupied / "keep"
        keep.write_text("preserve")
        cli(*args, "--apply", "--review", plan["review"], env=env, error="SS650")
        assert keep.read_text() == "preserve"
        result["unavailable_empty_path"] = result["review_rejection"] = result["bad_digest_rejection"] = result["occupied_preserved"] = "PASS"
        print("PASS unavailable, review, SHA-256 and previous folder checks", flush=True)
        for name in opts.install:
            with tempfile.TemporaryDirectory(prefix="组件 ", dir=tmp) as folder:
                env["SS_TOOLS"] = folder
                if name == "qemu":
                    # Fresh PATH; expose only the supported Rust GNU installation.
                    env["RUSTUP_HOME"] = ambient["RUSTUP_HOME"]
                else:
                    env.pop("RUSTUP_HOME", None)
                args = ["install", name]
                if opts.cache:
                    plan = cli(*args, env=env)
                    path = opts.cache / plan["source"].split("/")[-1]
                    if path.is_file():
                        args += ["--archive", str(path)]
                plan = cli(*args, env=env)
                assert not plan["applied"] and not plan["occupied"] and not Path(plan["destination"]).exists()
                assert Path(plan["destination"]).resolve().is_relative_to(Path(folder))
                ready = cli(*args, "--apply", "--review", plan["review"], env=env)
                assert ready["applied"] and Path(ready["bin"]).is_dir()
                info = cli("list", env=env)
                item = next(c for c in info["components"] if c["name"] == name)
                assert item["state"] == "FOUND", item
                assert Path(item["path"]).is_relative_to(Path(folder))
                if name == "rust":
                    assert info["target_installed"]
                    for mcu in ("STM32F103C8T6", "STM32F407VET6"):
                        assert cli("list", "--mcu", mcu, env=env)["target_installed"]
                if name == "qemu":
                    result["qemu_runtime"] = "Rust 1.90.0 GNU bin via RUSTUP_HOME"
                    before = {**env}
                    before.pop("RUSTUP_HOME", None)
                    standalone = next(c for c in cli("list", env=before)["components"] if c["name"] == name)
                    result["without_rust_or_path"] = standalone["state"]
                cli(*args, "--apply", "--review", plan["review"], env=env, error="SS650")
                result["tested"][name] = {"sha256": item["sha256"], "version": item["version"],
                                          "source": "local" if plan["local_archive"] else "upstream", "status": "PASS"}
                print("PASS", name, item["version"], flush=True)
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--cli", type=Path, default=ROOT / "target/debug/ss.exe")
    p.add_argument("--install", nargs="*", choices=["arm", "rust", "lean", "openocd", "python", "qemu"], default=[])
    p.add_argument("--cache", type=Path)
    p.add_argument("--out", type=Path)
    options = p.parse_args()
    if options.out and options.out.exists():
        p.error("choose a new result path")
    result = verify(options)
    if options.out:
        options.out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")

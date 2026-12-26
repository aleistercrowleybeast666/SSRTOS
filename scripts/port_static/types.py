"""Type-check the five no_std library roots with local, offline target libraries."""
import os
from pathlib import Path
import shutil
from subprocess import run
from tempfile import TemporaryDirectory

from . import require
from .source import manifest


# Topological order and permitted direct dependencies. Runtime-generated
# SS_BINDINGS belongs to the normal project build, not these library checks.
LIBRARIES = {
    "core": (),
    "kernel": ("ss-core",),
    "arch/arm": ("ss-core",),
    "driver": ("ss-core", "ss-kernel"),
    "platform/stm32": ("ss-core", "ss-driver", "ss-arm"),
}


def rustc(work, *args):
    env = dict(os.environ, RUSTUP_AUTO_INSTALL="0")
    return run(["rustc", *args], cwd=work, env=env, capture_output=True, text=True,
               encoding="utf-8", errors="replace", timeout=90)


def version(root):
    if not shutil.which("rustc"):
        raise ImportError("rustc is unavailable")
    compiler = rustc(root, "--version")
    if compiler.returncode:
        raise ImportError("install a local Rust toolchain")
    return compiler.stdout.strip()


def compile_lib(root, tmp, target, folder, features, enabled, irq=None):
    pkg = manifest(root, folder + "/Cargo.toml")
    deps = {name: {"workspace": True} for name in LIBRARIES[folder]}
    require(pkg.get("dependencies", {}) == deps, f"library dependency drift: {folder}")
    crate = pkg["package"]["name"].replace("-", "_")
    src = root / folder / ("lib.rs" if folder == "arch/arm" else "src/lib.rs")
    flags = ["--edition=2021", "--target", target, "--crate-name", crate, "--crate-type=lib",
             "--emit=metadata", "-Copt-level=0", "-Clto=off", "-Cpanic=abort", "-Dwarnings",
             "--check-cfg", "cfg(test)", "-Ldependency=."]
    if folder == "platform/stm32":
        declared = pkg["lints"]["rust"]["unexpected_cfgs"]["check-cfg"]
        require(declared == ['cfg(ss_budget_irq, values("15", "27", "41", "45", "46", "54"))'], "unexpected budget selector")
        flags.extend(["--check-cfg", declared[0]])
        if irq is not None:
            flags.extend(["--cfg", f'ss_budget_irq="{irq}"'])
    if features:
        values = ",".join(f'"{f}"' for f in features)
        flags.extend(["--check-cfg", f"cfg(feature,values({values}))"])
    for feature in enabled:
        flags.extend(["--cfg", f'feature="{feature}"'])
    for name in deps:
        dep = name.replace("-", "_")
        flags.extend(["--extern", f"{dep}=lib{dep}.rmeta"])
    result = rustc(tmp, *flags, str(src))
    detail = result.stderr.strip().replace(str(root), ".").replace(str(tmp), "<tmp>")
    require(result.returncode == 0 and (tmp / f"lib{crate}.rmeta").is_file(), f"{target}/{crate}: {detail[:800]}")


def check(root, target):
    compiler = version(root)
    available = rustc(root, "--print", "target-libdir", "--target", target)
    folder = Path(available.stdout.strip())
    if available.returncode or not any(folder.glob("libcore-*.rlib")):
        raise ImportError(f"missing local target library for {target}")
    options = {}
    with TemporaryDirectory(prefix="port-metadata-") as tmp:
        require(version(tmp) == compiler, "compiler selection differs in the temporary directory")
        for package in LIBRARIES:
            features = sorted(manifest(root, package + "/Cargo.toml").get("features", {}))
            compile_lib(root, Path(tmp), target, package, features, [])
            if features:
                options[package] = features
                compile_lib(root, Path(tmp), target, package, features, features)
            if package == "platform/stm32":
                for irq in (15, 27, 41, 45, 46, 54):
                    selected = ["budget-tim2"] if irq in (15, 27, 41, 45) else []
                    compile_lib(root, Path(tmp), target, package, features, selected, irq)
    return {"rustc": compiler, "target": target, "libraries": list(LIBRARIES),
            "default_and_all_features": options, "emit": "metadata"}

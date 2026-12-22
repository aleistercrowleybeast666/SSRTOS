"""Run unmodified ARM lifecycle and driver adapters on traced host registers."""
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
CASE = Path(__file__).resolve().parent / "fixtures/retirement.rs"


def run():
    # Keep Cargo metadata and build output out of the SDK and the source tree.
    with tempfile.TemporaryDirectory(prefix="ssrtos-retirement-") as tmp:
        root = Path(tmp)
        manifest = root / "Cargo.toml"
        deps = {name: (ROOT / name).as_posix() for name in ("core", "app", "kernel", "driver")}
        paths = "\n".join(f'ss-{k} = {{ path = "{v}" }}' for k, v in deps.items())
        manifest.write_text(f"""[workspace]
[package]
name = "ssrtos-retirement"
edition = "2021"
version = "0.0.0"
publish = false
[[bin]]
name = "trace"
path = "{CASE.as_posix()}"
[dependencies]
{paths}
ss-stm32 = {{ path = "{ROOT.as_posix()}/platform/stm32", features = [
    "timer-control", "ip-can", "guarded-control"
] }}
""", encoding="utf8", newline="\n")
        for board in ("f407", "g474", "h743"):
            args = ["cargo", "rustc", "--offline", "--quiet", "--target-dir", str(root / "target"),
                    "--manifest-path", str(manifest), "--bin", "trace", "--", "-Dwarnings"]
            for flag in (board, "lifecycle", "timer_control", "own_tim", "own_can"):
                args += ["--cfg", "ss_" + flag]
            subprocess.run(args, check=True, cwd=root)
            print(board, end=" ", flush=True)
            subprocess.run([root / "target/debug/trace"], check=True, cwd=root)


if __name__ == "__main__":
    run()

"""Compile-only checks for public Rust SDK ownership and lifetime contracts."""
import json
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
CASES = [
    ("borrow", "let b=a.bytes_mut()?; b[0]=7; a.release()?;", None),
    ("double", "let b=a.bytes_mut()?; let _c=a.bytes_mut()?; b[0]=1;", "E0499"),
    ("free", "let b=a.bytes_mut()?; a.release()?; b[0]=1;", "E0499"),
    ("drop", "let b=a.bytes_mut()?; drop(a); b[0]=1;", "E0505"),
    ("moved", "let _b=a; a.release()?;", "E0382"),
    ("send", "fn require<T:Send>() {} require::<Allocation>();", "E0277"),
    ("sync", "fn require<T:Sync>() {} require::<Allocation>();", "E0277"),
    ("clone", "let _copy=a.clone();", "E0599"),
    ("ticket", "let _ticket=a.ticket;", "E0616"),
    ("response", 'let mut out=[0u8;64]; let text=ss::service::shell_execute(c"help", &mut out)?; '
                 'out[0]=0; let _=text.to_bytes();', "E0506"),
]


def check(work):
    built = subprocess.run(["cargo", "build", "--locked", "-p", "ss-sdk", "--message-format=json"],
                           cwd=ROOT, capture_output=True, text=True, check=True)
    messages = [json.loads(line) for line in built.stdout.splitlines()]
    lib, = [Path(f) for row in messages if row.get("reason") == "compiler-artifact"
            and row["target"]["name"] == "ss" for f in row["filenames"] if f.endswith(".rlib")]
    source = work / "client.rs"
    for name, body, diagnostic in CASES:
        source.write_text('#![no_std]\nuse ss::dynamic::Allocation;\n'
                          'pub fn test(mut a:Allocation) -> ss::Result {\n' + body + '\nOk(())\n}\n',
                          encoding="utf-8")
        result = subprocess.run(["rustc", "--edition=2021", "--crate-type=lib", "--emit=metadata",
                                 "--error-format=json", "--extern", f"ss={lib}", "-L",
                                 f"dependency={lib.parent / 'deps'}", str(source)],
                                cwd=work, capture_output=True, text=True)
        errors = [json.loads(line) for line in result.stderr.splitlines()]
        codes = [e["code"]["code"] for e in errors if e["level"] == "error" and e.get("code")]
        if (diagnostic is None and result.returncode) or (diagnostic and (not result.returncode or
                                                                         codes != [diagnostic])):
            raise AssertionError((name, diagnostic, result.stderr))
    print(f"PASS {len(CASES)} Rust borrow, drop, ownership and reply checks")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="ss-sdk-") as temp:
        check(Path(temp))

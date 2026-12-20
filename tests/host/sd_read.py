"""Read-only native SD contracts and linked images. Never contacts a probe."""
from copy import deepcopy
from pathlib import Path
import subprocess
import tempfile

from device_grants import board, grant, project
from editor import ROOT, run
from image_check import alter


def edit(path):
    initial = run("editor", path)
    cases = [
        ("hardware", "read_blocks = 1", "read_blocks = 0", "SS316"),
        ("hardware", "read_blocks = 1", "read_blocks = 2", "SS208"),
        ("hardware", "init = 1", "init = 0", "SS208"),
        ("hardware", ', "PD2"]', ']', "SS208"),
        ("system", "exclusive = true", "exclusive = false", "SS316"),
        ("system", '["read"]', '["read", "write"]', "SS316"),
        ("system", '["read"]', '["manage"]', "SS316"),
        ("system", "first = 0", "first = 1", "SS316"),
        ("system", "enforce_permissions = true", "enforce_permissions = false", "SS208"),
        ("system", "tick_hz = 1000", "tick_hz = 50", "SS208"),
        ("system", "tick_hz = 1000", "tick_hz = 20000", "SS208"),
    ]
    for side, old, new, code in cases:
        raw = deepcopy(initial["raw"])
        assert old in raw[side]
        raw[side] = raw[side].replace(old, new, 1)
        run("draft", path, data=dict(raw=raw, revision=initial["revision"]), error=code)
    for invalid in [[], [dict(device="SDIO", rights=["reset"], first=0, last=0, exclusive=True)]]:
        model = deepcopy(initial["model"])
        model["system"]["apps"][0]["permissions"] = invalid
        run("save", path, data=dict(model=model, base=initial["raw"], revision=initial["revision"]),
            error="SS316" if invalid else "SS208")
    assert run("editor", path) == initial
    print(f"PASS {len(cases)+2} SD configuration and unchanged editor checks", flush=True)


def build(path, lean=False):
    image = run("build", path)
    check = run("verify", path)
    assert image["image"] == check["image"] == "IMAGE_CONSISTENT"
    assert check["verification"]["status"] == "PASS" and check["verification"]["scope"] == "artifact"
    if lean:
        assert run("report", path)["lean"]["facts"]["Endpoints"] >= 1
    run("test", path, error="SS512")
    out = path / ".ss/build"
    verifier = ROOT / "target/debug/ss-verify"
    subprocess.run([verifier, path], capture_output=True, check=True)
    original = (out / "firmware.elf").read_bytes()
    for table, delta, reason in [
        ("ss_driver_sd_read_try", 2, b"unexpected Thumb SVC instruction"),
        ("ss_table_DEVICES", 4, b"device table mismatch"),
        ("ss_table_GRANTS", 8, b"device authority mismatch"),
        ("ss_table_GRANTS", 12, b"device authority mismatch"),
        ("ss_table_GRANTS", 16, b"device authority mismatch"),
        ("ss_table_PINS", 3, b"pad table mismatch"),
    ]:
        alter(out, original, table, delta)
        fail = subprocess.run([verifier, path], capture_output=True)
        assert fail.returncode == 4 and reason in fail.stdout + fail.stderr, fail
    print(f"PASS {path.name} linked SD read with {image['flash_programmed']} bytes Flash, "
          f"{image['ram_reserved']} bytes RAM, six verifier controls, simulation refused", flush=True)


def main(root):
    entry, = [p for p in run("catalog")["templates"] if p["id"] == "sd_read"]
    assert entry["requires_board"]
    c = root / "CardF407"
    run("new", c, "sd_read")
    edit(c)
    build(c)
    h = root / "CardH743"
    # A separate DMA device exercises the joint cancellation hooks.
    hw = board("h743", "SDMMC1 USART2").replace("init=1", "init=1,read_blocks=1", 1)
    sd = grant("SDMMC1", "read", 100, 110, exclusive=True)
    project(h, hw, [sd, grant("USART2", "write dma")])
    sys = h / "system.toml"
    config = sys.read_text().replace('work0.c', 'card.rs').replace("stack_bytes=1024", "stack_bytes=2048")
    sys.write_text(config, encoding="utf-8", newline="\n")
    (h / "card.rs").write_text("""#![no_std]
include!(env!("SS_APP_CONFIG"));
#[no_mangle]
pub extern "C" fn Probe0_Run() -> ! {
    let mut sector = [0; 512];
    loop {
        let status = HANDLE_SDMMC1.sd_read_try(100, &mut sector);
        let delay = if status == Err(ss::Error::WOULD_BLOCK) {1} else {1000};
        let _ = ss::sleep(delay);
    }
}
""", encoding="utf-8", newline="\n")
    build(h, lean=True)
    for owner in [grant("SDMMC1", "read", 111, 111, exclusive=True),
                  grant("SDMMC1", "read", 110, 111)]:
        other = root / "Shared"
        project(other, hw, [sd], [owner])
        run("validate", other, error="SS316")
    print("PASS exclusive controller cannot be granted to a peer even for disjoint LBAs")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="ss-card-") as scratch:
        main(Path(scratch))

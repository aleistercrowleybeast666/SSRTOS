"""Portable source checks and offline ARM link fixtures. No target access."""
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path


class Violation(ValueError):
    """A present source or linked fixture violates a reviewed invariant."""


def require(ok, message):
    if not ok:
        raise Violation(message)


@dataclass(frozen=True)
class Reference:
    driver: str
    cpu: str
    clock_hz: int
    flash_bytes: int
    ram: int
    ram_bytes: int
    irq_count: int
    fpu: str | None

    @property
    def target(self):
        return "thumbv7em-none-eabihf" if self.fpu else "thumbv7m-none-eabi"

    @property
    def protected(self):
        return self.driver in {"f407", "g474", "h743"}


# Reviewed SSRTOS usable regions, not a census of all silicon resources.
FLASH = 0x08000000
REFERENCES = {
    "STM32F103C8T6": Reference("f103", "cortex-m3", 8_000_000, 65536, 0x20000000, 20480, 43, None),
    "STM32F407VET6": Reference("f407", "cortex-m4", 16_000_000, 524288, 0x20000000, 131072, 82, "fpv4-sp-d16"),
    "STM32G474RCT6": Reference("g474", "cortex-m4", 16_000_000, 262144, 0x20000000, 98304, 102, "fpv4-sp-d16"),
    "STM32H743ZIT6": Reference("h743", "cortex-m7", 64_000_000, 2097152, 0x24000000, 524288, 150, "fpv5-d16"),
}


def paths(root: Path):
    yield from ("Cargo.toml", "core/Cargo.toml", "kernel/Cargo.toml",
                "tools/config/src/chip.rs", "tools/config/src/chip/variants.rs", "tools/config/src/validate.rs",
                "tools/config/src/chip/reset.rs", "tools/config/src/chip/reset/parts.rs",
                "tools/cli/src/build.rs", "tools/cli/src/gen/selection.rs",
                "arch/arm/Cargo.toml", "platform/stm32/Cargo.toml", "driver/Cargo.toml",
                "arch/arm/entry.S", "arch/arm/syscalls.S", "arch/arm/media.S", "arch/arm/link.ld.in")
    for folder in ("core/src", "kernel/src", "arch/arm", "platform/stm32/src", "driver/src"):
        yield from (p.relative_to(root).as_posix() for p in (root / folder).rglob("*.rs"))
    yield from (p.relative_to(root).as_posix() for p in (root / "sdk/c/include").rglob("*.h"))
    for package in ("core", "kernel"):
        if (root / package / "build.rs").exists():
            yield package + "/build.rs"


def digest(root: Path):
    manifest = sha256()
    for name in sorted(paths(root)):
        raw = (root / name).read_bytes()
        manifest.update(name.encode("utf-8") + b"\0" + sha256(raw).digest())
    return manifest.hexdigest()

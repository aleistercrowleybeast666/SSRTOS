//! Explicit reference profiles. Capacities describe a contiguous usable
//! region, not every memory domain advertised for a device family.
use crate::{validate::error, Diagnostic, Hardware, Serialize};
use schemars::JsonSchema;
use serde::Deserialize;

/// Host-generated target geometry for CubeMX Cortex-M STM32 parts outside the
/// compiled native family table. A descriptor alone grants no protection.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct TargetProfile {
    pub source: String,
    pub family: String,
    pub series: String,
    pub cmsis_define: String,
    pub cpu: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub fpu: Option<String>,
    pub flash_base: u32,
    pub flash_max_bytes: u32,
    pub ram_base: u32,
    pub ram_max_bytes: u32,
    pub irq_count: u16,
    pub reset_clock_hz: u32,
    /// Board declaration for H72x/73x. Never reads or writes option bytes.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub tcm_axi_shared: Option<u8>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub db_version: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub db_sha256: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub header_sha256: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub profile_sha256: Option<String>,
}

impl TargetProfile {
    /// The physical split belongs to the board. Its TOML is an input to each
    /// build, independent of the generated CubeMX descriptor fingerprint.
    pub fn ram_window(&self, mcu: &str) -> Result<u32, Diagnostic> {
        let field = "target.tcm_axi_shared";
        if !mcu.starts_with("STM32H72") && !mcu.starts_with("STM32H73") {
            return if self.tcm_axi_shared.is_some() {
                Err(error("SS203", field, "TCM_AXI_SHARED applies only to STM32H72x/73x"))
            } else {
                Ok(self.ram_max_bytes)
            };
        }
        if self.ram_base != 0x2400_0000 || self.ram_max_bytes > 320 * 1024 {
            return Err(error("SS203", "target.ram_base", "review STM32H72x/73x AXI SRAM geometry"));
        }
        // RM0468 Table 8. Only the first 128 KiB is independent of option bytes.
        let kib = match self.tcm_axi_shared {
            None | Some(3) => 128,
            Some(2) => 192,
            Some(1) => 256,
            Some(0) => 320,
            _ => return Err(error("SS203", field, "expected a verified two-bit value (0..3)")),
        };
        Ok(self.ram_max_bytes.min(kib * 1024))
    }

    /// Content identity of a generated descriptor, independent of the board's
    /// smaller usable RAM/Flash limits. Keep the ordered tuple in sync with
    /// tools/stm32/target.py. This detects stale inputs, it is not a signature.
    fn identity(&self, mcu: &str, package: &str) -> String {
        use sha2::{Digest, Sha256};
        let fields = serde_json::json!([
            "ssrtos-cubemx-profile-1", mcu, package, self.source, self.family, self.series,
            self.cmsis_define, self.cpu, self.fpu, self.flash_base, self.flash_max_bytes,
            self.ram_base, self.ram_max_bytes, self.irq_count, self.reset_clock_hz,
            self.db_version, self.db_sha256, self.header_sha256
        ]);
        format!("{:x}", Sha256::digest(fields.to_string().as_bytes()))
    }

    fn check_identity(&self, mcu: &str, package: &str) -> Result<(), Diagnostic> {
        let stale = || error("SS203", "target",
            "CubeMX profile does not match this part, package or generated target. Regenerate with ss new in a separate directory and review hardware.toml");
        let family = self.family.trim_end_matches('+');
        let line = mcu.get(..9).ok_or_else(stale)?;
        if !mcu.is_ascii() || !mcu.bytes().all(|b| b.is_ascii_alphanumeric())
            || package.trim().is_empty() || package.len() > 64 || package.chars().any(char::is_control)
            || !mcu.starts_with(family)
            || !self.series.starts_with(&family.to_ascii_lowercase())
            || !(self.cmsis_define.starts_with(line)
                || matches!((line, self.cmsis_define.as_str()),
                    ("STM32F768", "STM32F769xx") | ("STM32F778", "STM32F779xx")))
        {
            return Err(stale());
        }
        let expected = match self.family.as_str() {
            "STM32F0" => "cortex-m0",
            "STM32C0" | "STM32G0" | "STM32L0" | "STM32U0" | "STM32WB0" | "STM32WL3" => "cortex-m0plus",
            "STM32F1" | "STM32F2" | "STM32L1" => "cortex-m3",
            "STM32F3" | "STM32F4" | "STM32G4" | "STM32L4" | "STM32L4+" | "STM32WB" | "STM32WL" => "cortex-m4",
            "STM32F7" | "STM32H7" => "cortex-m7",
            "STM32H5" | "STM32L5" | "STM32U3" | "STM32U5" | "STM32WBA" => "cortex-m33",
            "STM32N6" => "cortex-m55",
            _ => return Err(stale()),
        };
        if self.cpu != expected || (expected.starts_with("cortex-m0") && self.irq_count > 32)
            || (self.family == "STM32WL" && self.fpu.is_some())
            || (matches!(line, "STM32F413"|"STM32F423") && self.irq_count < 102)
            || (matches!(line, "STM32U599"|"STM32U5A9") && self.irq_count < 139)
            || ((line.starts_with("STM32U5F") || line.starts_with("STM32U5G")) && self.irq_count < 141)
            || (line == "STM32WBA6" && self.irq_count < 82)
        {
            return Err(stale());
        }
        // A pre-fix descriptor may still have a matching digest for the old
        // generator. These families boot at HSI64 and MSI12 respectively.
        if (family == "STM32H5" && self.reset_clock_hz != 64_000_000)
            || (family == "STM32U3" && self.reset_clock_hz != 12_000_000)
        {
            return Err(error("SS203", "target.reset_clock_hz",
                "stale reset clock. Regenerate this H5 or U3 profile and review hardware.toml"));
        }
        // Old generators counted non-contiguous banks in these windows.
        // Do not keep an unsafe RAM ceiling when reopening such a project.
        let limit_kib = match line {
            "STM32F328" => 12,
            "STM32G411" if mcu.as_bytes().get(10) == Some(&b'C') => 96,
            "STM32G411" => 22,
            "STM32G414" => 40,
            "STM32WB10" | "STM32WB15" | "STM32WB1M" => 12,
            "STM32WB30" | "STM32WB35" => 32,
            "STM32WB50" => 64,
            "STM32WB55" if mcu.as_bytes().get(10) == Some(&b'C') => 64,
            "STM32WB55" | "STM32WB5M" => 192,
            "STM32WLE4" | "STM32WLE5" if mcu.as_bytes().get(10) == Some(&b'8') => 16,
            "STM32U535" | "STM32U545" => 256,
            "STM32U575" | "STM32U585" => 768,
            "STM32U595" | "STM32U599" | "STM32U5A5" | "STM32U5A9" => 2496,
            "STM32U5F7" | "STM32U5F9" | "STM32U5G7" | "STM32U5G9" => 3008,
            _ if line.starts_with("STM32H7R") || line.starts_with("STM32H7S") => {
                if self.ram_base != 0x2402_0000 || self.series != "stm32h7rsxx" {
                    return Err(stale());
                }
                128
            }
            _ => u32::MAX / 1024,
        };
        if self.ram_max_bytes > limit_kib * 1024 {
            return Err(stale());
        }
        // Pre-binding v1 projects keep the structural checks. Never infer a
        // matching database or header for them from the MCU name alone.
        if let Some(saved) = &self.profile_sha256 {
            if self.db_version.is_none() || self.db_sha256.is_none()
                || self.header_sha256.is_some() != (self.source == "cubemx+cmsis")
                || saved != &self.identity(mcu, package)
            {
                return Err(stale());
            }
        } else if self.header_sha256.is_some() {
            return Err(stale());
        }
        Ok(())
    }

    pub fn resolve<'a>(&'a self, mcu: &'a str, package: &'a str) -> Result<Chip<'a>, Diagnostic> {
        let bad = |field: &str, msg: &str| error("SS203", format!("target.{field}"), msg);
        if !mcu.starts_with("STM32") || mcu.starts_with("STM32MP") {
            return Err(error(
                "SS202",
                "mcu",
                "CubeMX target profiles apply to Cortex-M STM32 MCUs only",
            ));
        }
        if !matches!(self.source.as_str(), "cubemx" | "cubemx+cmsis") {
            return Err(bad("source", "expected cubemx or cubemx+cmsis"));
        }
        if !self.family.starts_with("STM32") || self.family.starts_with("STM32MP") || self.family.len() > 16 {
            return Err(bad("family", "expected a Cortex-M STM32 family"));
        }
        if !self.series.starts_with("stm32")
            || !(7..=12).contains(&self.series.len())
            || !self
                .series
                .bytes()
                .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit())
        {
            return Err(bad("series", "invalid STM32 series prefix"));
        }
        if !self.cmsis_define.starts_with("STM32")
            || !(8..=24).contains(&self.cmsis_define.len())
            || !self
                .cmsis_define
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b == b'_')
        {
            return Err(bad("cmsis_define", "invalid CMSIS device macro"));
        }
        let (cpu, target, driver, fpu): (&'static str, &'static str, &'static str, Option<&'static str>) =
            match (self.cpu.as_str(), self.fpu.as_deref()) {
                ("cortex-m0", None) => ("cortex-m0", "thumbv6m-none-eabi", "v6m", None),
                ("cortex-m0plus", None) => ("cortex-m0plus", "thumbv6m-none-eabi", "v6m", None),
                ("cortex-m3", None) => ("cortex-m3", "thumbv7m-none-eabi", "v7m", None),
                ("cortex-m4", None) if self.family == "STM32WL" =>
                    ("cortex-m4", "thumbv7em-none-eabi", "v7em", None),
                ("cortex-m4", Some("fpv4-sp-d16")) => {
                    ("cortex-m4", "thumbv7em-none-eabihf", "v7em", Some("fpv4-sp-d16"))
                }
                ("cortex-m7", Some("fpv5-sp-d16")) => {
                    ("cortex-m7", "thumbv7em-none-eabihf", "v7em", Some("fpv5-sp-d16"))
                }
                ("cortex-m7", Some("fpv5-d16")) => {
                    ("cortex-m7", "thumbv7em-none-eabihf", "v7em", Some("fpv5-d16"))
                }
                ("cortex-m33", None) => ("cortex-m33", "thumbv8m.main-none-eabi", "v8m", None),
                ("cortex-m33", Some("fpv5-sp-d16")) => (
                    "cortex-m33",
                    "thumbv8m.main-none-eabihf",
                    "v8m",
                    Some("fpv5-sp-d16"),
                ),
                ("cortex-m55", Some("fpv5-sp-d16")) => (
                    "cortex-m55",
                    "thumbv8m.main-none-eabihf",
                    "v81m",
                    Some("fpv5-sp-d16"),
                ),
                ("cortex-m55", Some("fpv5-d16")) => (
                    "cortex-m55",
                    "thumbv8m.main-none-eabihf",
                    "v81m",
                    Some("fpv5-d16"),
                ),
                _ => {
                    return Err(bad(
                        "cpu",
                        "unsupported Cortex-M CPU or FPU combination",
                    ))
                }
            };
        self.check_identity(mcu, package)?;
        // VTOR must cover the complete table including system exceptions.
        let bytes = (16 + u32::from(self.irq_count)) * 4;
        let vtor_align = bytes.next_power_of_two().max(if cpu.starts_with("cortex-m0") { 256 } else { 512 });
        let Some(flash_end) = self.flash_base.checked_add(self.flash_max_bytes) else {
            return Err(bad("flash_base", "flash region overflows 32-bit address space"));
        };
        let Some(ram_end) = self.ram_base.checked_add(self.ram_max_bytes) else {
            return Err(bad("ram_base", "RAM region overflows 32-bit address space"));
        };
        if !self.flash_base.is_multiple_of(vtor_align)
            || self.flash_max_bytes < 4096
            || !self.ram_base.is_multiple_of(8)
            || self.ram_max_bytes < 4096
            || !self.ram_max_bytes.is_multiple_of(8)
            || (self.flash_base < ram_end && self.ram_base < flash_end)
        {
            return Err(bad(
                "ram_base",
                "flash and RAM regions must be aligned, at least 4 KiB and disjoint",
            ));
        }
        if !(1..=240).contains(&self.irq_count) {
            return Err(bad("irq_count", "expected 1..=240 external IRQ vectors"));
        }
        if self.reset_clock_hz < 100_000 {
            return Err(bad("reset_clock_hz", "reset clock must be at least 100 kHz"));
        }
        if let Some(sha) = &self.db_sha256 {
            if sha.len() != 64 || !sha.bytes().all(|b| b.is_ascii_hexdigit()) {
                return Err(bad("db_sha256", "expected 64-character hex SHA-256"));
            }
        }
        let reviewed = reset::approved(self, mcu, package);
        Ok(Chip {
            mcu,
            package,
            cpu,
            target,
            clock_hz: self.reset_clock_hz,
            flash: self.flash_base,
            flash_bytes: self.flash_max_bytes,
            ram: self.ram_base,
            ram_bytes: self.ram_window(mcu)?,
            irq_count: self.irq_count,
            fpu,
            mpu: reviewed,
            protected: reviewed,
            simulation: if reviewed && self.flash_max_bytes <= 4 * 1024 * 1024
                && self.ram_max_bytes <= 4 * 1024 * 1024
            {
                match cpu {
                    "cortex-m0plus" | "cortex-m3" => Some("mps2-an385"),
                    "cortex-m4" => Some("mps2-an386"),
                    "cortex-m7" => Some("mps2-an500"),
                    "cortex-m33" => Some("mps2-an505"),
                    _ => None,
                }
            } else {
                None
            },
            simulation_scope: if reviewed && cpu == "cortex-m0plus" {
                "Armv6-M firmware on Cortex-M3 ISA proxy, single HardFault path, no M0+ silicon, STM32 peripheral or timing evidence"
            } else if reviewed {
                "MPS2 CPU/MPU proxy, remapped memory, software ticks, no STM32 peripherals or physical timing"
            } else {
                "CubeMX reset-clock target; no built-in QEMU peripheral proxy"
            },
            driver,
            gpio: &[0; 7],
        })
    }
}

#[derive(Debug, Clone, Copy, Serialize)]
pub struct Chip<'a> {
    pub mcu: &'a str,
    pub package: &'a str,
    pub cpu: &'static str,
    pub target: &'static str,
    pub clock_hz: u32,
    pub flash: u32,
    pub flash_bytes: u32,
    pub ram: u32,
    pub ram_bytes: u32,
    pub irq_count: u16,
    pub fpu: Option<&'static str>,
    pub mpu: bool,
    pub protected: bool,
    pub simulation: Option<&'static str>,
    pub simulation_scope: &'static str,
    pub driver: &'static str,
    /// Pads exposed in this reference package. Reserve SWD and board clocks.
    pub gpio: &'static [u16],
}

const F407_VG: Chip<'static> = Chip {
    mcu: "STM32F407VGT6",
    package: "LQFP100",
    cpu: "cortex-m4",
    target: "thumbv7em-none-eabihf",
    clock_hz: 16_000_000,
    flash: 0x0800_0000,
    flash_bytes: 1_048_576,
    ram: 0x2000_0000,
    ram_bytes: 131_072,
    irq_count: 82,
    fpu: Some("fpv4-sp-d16"),
    mpu: true,
    protected: true,
    simulation: Some("netduinoplus2"),
    simulation_scope: "STM32F405 Cortex-M4F proxy, no board or timing validation",
    driver: "f407",
    gpio: &[0x9fff, 0xffff, 0xffff, 0xffff, 0xffff, 0, 0],
};

const G474_RE: Chip<'static> = Chip {
    mcu: "STM32G474RET6",
    package: "LQFP64",
    cpu: "cortex-m4",
    target: "thumbv7em-none-eabihf",
    clock_hz: 16_000_000,
    flash: 0x0800_0000,
    flash_bytes: 512 * 1024,
    ram: 0x2000_0000,
    ram_bytes: 96 * 1024,
    irq_count: 102,
    fpu: Some("fpv4-sp-d16"),
    mpu: true,
    protected: true,
    simulation: Some("netduinoplus2"),
    simulation_scope: "STM32F405 Cortex-M4F proxy, no G4 peripheral, board or timing validation",
    driver: "g474",
    gpio: &[0x9fff, 0xffff, 0x3fff, 0x0004, 0, 0, 0],
};

// CPU reference layout. No board peripheral initialization or live flash plan.
const NRF51_MODEL: Chip<'static> = Chip {
    mcu: "QEMU_NRF51",
    package: "VIRTUAL",
    cpu: "cortex-m0",
    target: "thumbv6m-none-eabi",
    clock_hz: 16_000_000,
    flash: 0,
    flash_bytes: 256 * 1024,
    ram: 0x2000_0000,
    ram_bytes: 16 * 1024,
    irq_count: 32,
    fpu: None,
    mpu: false,
    protected: false,
    simulation: Some("microbit"),
    simulation_scope: "nRF51 QEMU Cortex-M0, CPU and SysTick only, no hardware time evidence",
    driver: "v6m",
    gpio: &[0; 7],
};

// Secure reset aliases on AN505 and the internal TCMs on AN547.
// These profiles run in one domain, with no TrustZone or MPU transition.
const AN505: Chip<'static> = Chip {
    mcu: "QEMU_AN505",
    cpu: "cortex-m33",
    target: "thumbv8m.main-none-eabihf",
    clock_hz: 20_000_000,
    flash: 0x1000_0000,
    flash_bytes: 512 * 1024,
    ram: 0x3000_0000,
    ram_bytes: 32 * 1024,
    irq_count: 124,
    fpu: Some("fpv5-sp-d16"),
    simulation: Some("mps2-an505"),
    simulation_scope: "MPS2 AN505 Cortex-M33, single domain, no board timing evidence",
    driver: "v8m",
    ..NRF51_MODEL
};
const AN547: Chip<'static> = Chip {
    mcu: "QEMU_AN547",
    cpu: "cortex-m55",
    clock_hz: 32_000_000,
    flash: 0x0000_0000,
    ram: 0x2000_0000,
    ram_bytes: 512 * 1024,
    irq_count: 128,
    simulation: Some("mps3-an547"),
    simulation_scope: "MPS3 AN547 Cortex-M55, scalar FP only, no board timing evidence",
    driver: "v81m",
    ..AN505
};

// Armv6-M exception entry is shared with the CPU proxy. An implemented
// MPU alone does not enable protection. C071 and G071 override the default only
// with the separately checked TIM2 route and 256-byte stack guards.
const STM32_COMPACT: Chip<'static> = Chip {
    cpu:"cortex-m0plus", flash:0x0800_0000, mpu:true, protected:false,
    simulation_scope:"Cortex-M0 ISA proxy only. No peripherals, board or physical timing evidence.",
    ..NRF51_MODEL
};
const BASE_PROFILES: &[Chip<'static>] = &[
    F407_VG,
    Chip {
        mcu: "STM32F407VET6",
        flash_bytes: 512 * 1024,
        ..F407_VG
    },
    Chip {
        mcu: "STM32F407ZET6",
        package: "LQFP144",
        flash_bytes: 512 * 1024,
        gpio:&[0x9fff,0xffff,0xffff,0xffff,0xffff,0xffff,0xffff],
        ..F407_VG
    },
    Chip {
        mcu: "STM32F103C8T6",
        package: "LQFP48",
        cpu: "cortex-m3",
        target: "thumbv7m-none-eabi",
        clock_hz: 8_000_000,
        flash: 0x0800_0000,
        flash_bytes: 64 * 1024,
        ram: 0x2000_0000,
        ram_bytes: 20 * 1024,
        irq_count: 43,
        fpu: None,
        mpu: false,
        protected: false,
        simulation: Some("netduino2"),
        simulation_scope: "STM32F205 Cortex-M3 proxy, no F1 peripheral, board or timing validation",
        driver: "f103",
        gpio: &[0x1fff, 0xffe3, 0x2000, 0, 0, 0, 0],
    },
    G474_RE,
    Chip {
        mcu: "STM32G474RCT6",
        flash_bytes: 256 * 1024,
        ..G474_RE
    },
    Chip {
        mcu:"STM32H743ZIT6",
        package:"LQFP144",
        cpu:"cortex-m7",
        target:"thumbv7em-none-eabihf",
        clock_hz:64_000_000,
        flash:0x0800_0000, flash_bytes:2*1024*1024,
        ram:0x2400_0000, ram_bytes:512*1024,
        irq_count:150,fpu:Some("fpv5-d16"),
        mpu:true,protected:true,
        simulation:Some("mps2-an500"),
        simulation_scope:"MPS2 AN500 Cortex-M7, remapped RAM and code; no STM32 peripherals, caches, board or timing validation",
        driver:"h743",
        gpio:&[0x9fff,0xffff,0x3ff3,0xffff,0xffff,0xffff,0xffff],
    },
    Chip {
        mcu:"STM32C031C6T6", driver:"c031", package:"LQFP48", clock_hz:12000000,
        flash_bytes:32*1024,ram_bytes:12*1024,
        gpio:&[0x9fff,0xffff,0x20c0,0x000f,0,0,0],
        ..STM32_COMPACT
    },
    Chip {
        mcu:"STM32C071RBT6", driver:"c071", package:"LQFP64_GP", clock_hz:12000000,
        protected:true,
        flash_bytes:128*1024,ram_bytes:24*1024,
        gpio:&[0x9fff,0xffff,0x3fff,0x037f,0,0,0],
        ..STM32_COMPACT
    },
    Chip {
        mcu:"STM32G071RBT6", driver:"g071", package:"LQFP64", clock_hz:16000000,
        protected:true,
        flash_bytes:128*1024,ram_bytes:36*1024,
        gpio:&[0x9fff,0xffff,0x3fff,0x037f,0,0,0],
        ..STM32_COMPACT
    },
    NRF51_MODEL,
    Chip {
        mcu: "ARM_M0PLUS_REF",
        cpu: "cortex-m0plus",
        simulation_scope: "Cortex-M0+ cross-build, Cortex-M0 ISA proxy, no M0+ performance or board evidence",
        ..NRF51_MODEL
    },
    Chip {
        mcu: "ARM_M1_REF",
        cpu: "cortex-m1",
        simulation_scope: "Cortex-M1 cross-build, Cortex-M0 instruction proxy only",
        ..NRF51_MODEL
    },
    Chip {
        mcu: "ARM_M23_REF",
        cpu: "cortex-m23",
        driver: "v8base",
        target: "thumbv8m.base-none-eabi",
        fpu: None,
        simulation_scope: "Cortex-M23 cross-build, M33 instruction proxy in one domain",
        ..AN505
    },
    AN505,
    Chip {
        mcu: "ARM_M35P_REF",
        cpu: "cortex-m35p",
        simulation_scope: "Cortex-M35P cross-build, M33 instruction proxy in one domain",
        ..AN505
    },
    Chip {
        mcu: "ARM_M52_REF",
        cpu: "cortex-m52",
        simulation_scope: "Cortex-M52 scalar cross-build, M55 instruction proxy, MVE not used",
        ..AN547
    },
    AN547,
    Chip {
        mcu: "ARM_M85_REF",
        cpu: "cortex-m85",
        simulation_scope: "Cortex-M85 scalar cross-build, M55 instruction proxy, MVE not used",
        ..AN547
    },
    Chip {
        mcu:"QEMU_RV32_VIRT", package:"VIRTUAL", cpu:"rv32imac",
        target:"riscv32imac-unknown-none-elf",
        // CLINT frequency. No cycle-time claim about emulated instructions.
        clock_hz:10_000_000, flash:0x8000_0000, flash_bytes:1024*1024,
        ram:0x8010_0000, ram_bytes:1024*1024, irq_count:0, fpu:None,mpu:false,
        protected:false,simulation:Some("virt"),
        simulation_scope:"Two RV32 harts in QEMU virt, M mode, coherent shared RAM, no physical MCU",
        driver:"rvvirt", gpio:&[0;7],
    },
    Chip {
        mcu:"ESP32C3", package:"QFN32", cpu:"rv32imc",
        target:"riscv32imc-unknown-none-elf",clock_hz:40_000_000,
        flash:0,flash_bytes:2*1024*1024,ram:0x3fca_0000,ram_bytes:128*1024,
        irq_count:31, fpu:None,mpu:false,protected:false,simulation:Some("esp32c3"),
        simulation_scope:"Espressif QEMU ESP32-C3, M mode, TIMG0, UART0. No radio, flash writing or board validation.",
        driver:"esp32c3",gpio:&[0;7],
    },
    Chip {
        mcu:"ESP32S3",package:"QFN56",cpu:"xtensa-lx7",target:"xtensa-esp32s3-none-elf",
        clock_hz:40_000_000,flash:0,flash_bytes:2*1024*1024,ram:0x3fcb_0000,ram_bytes:128*1024,
        irq_count:32,fpu:Some("xtensa-fp"),mpu:false,protected:false,simulation:Some("esp32s3"),
        simulation_scope:"Espressif QEMU ESP32-S3, two LX7 cores and TIMG0/1, no radio or physical validation",
        driver:"esp32s3",gpio:&[0;7],
    },
];
// Reviewed family descriptions are compiled into the host, never the target.
// A derivative cannot supply new code, IRQ limits or protection mechanisms.
pub mod reset;
mod variants;
#[derive(Clone, Copy, Debug, Serialize)]
pub struct Variant {
    /// RM0440 category (0 outside G4). Die-specific flash and DMA geometry.
    pub g4_category: u8,
    /// Compare instance number. Zero means the target has no selected budget timer.
    pub budget_timer: u8,
    /// Series include prefix and exact CMSIS device define.
    pub cmsis: (&'static str, &'static str),
    /// Optional alternate clock profile, contiguous SRAM bytes and vector count.
    pub layout: Option<(&'static str, u32, u16)>,
    pub mcu: &'static str,
    pub reference: &'static str,
    pub package: &'static str,
    pub flash_bytes: u32,
    pub gpio: &'static [u16],
    pub tied: &'static [&'static [&'static str]],
    pub omit: &'static [&'static str],
    pub fixed: bool,
}
pub fn variant(name: &str) -> Option<&'static Variant> {
    variants::GROUPS.iter().find(|v| v.mcu == name)
}
const fn extended_count() -> usize {
    let mut n = 0;
    let mut i = 0;
    while i < variants::GROUPS.len() {
        if !variants::GROUPS[i].fixed {
            n += 1;
        }
        i += 1
    }
    n
}
const fn same_code(a: &str, b: &str) -> bool {
    if a.len() != b.len() {
        return false;
    }
    let mut i = 0;
    while i < a.len() {
        if a.as_bytes()[i] != b.as_bytes()[i] {
            return false;
        }
        i += 1
    }
    true
}
const COUNT: usize = BASE_PROFILES.len() + extended_count();
const fn assemble() -> [Chip<'static>; COUNT] {
    let mut result = [BASE_PROFILES[0]; COUNT];
    let mut n = 0;
    while n < BASE_PROFILES.len() {
        result[n] = BASE_PROFILES[n];
        n += 1;
    }
    let mut i = 0;
    while i < variants::GROUPS.len() {
        let row = variants::GROUPS[i];
        if !row.fixed {
            let mut j = 0;
            while j < BASE_PROFILES.len() && !same_code(BASE_PROFILES[j].mcu, row.reference) {
                j += 1
            }
            assert!(j < BASE_PROFILES.len(), "missing driver prototype");
            let base = BASE_PROFILES[j];
            let (ram_bytes, irq_count) = match row.layout {
                Some((_, bytes, irqs)) => (bytes, irqs),
                None => (base.ram_bytes, base.irq_count),
            };
            result[n] = Chip {
                ram_bytes,
                irq_count,
                mcu: row.mcu,
                package: row.package,
                flash_bytes: row.flash_bytes,
                gpio: row.gpio,
                protected: base.protected && row.budget_timer != 0,
                ..base
            };
            n += 1;
        }
        i += 1;
    }
    result
}
pub const PROFILES: &[Chip<'static>] = &assemble();

pub fn profile(name: &str) -> Option<&'static Chip<'static>> {
    PROFILES.iter().find(|c| c.mcu == name)
}
#[derive(Clone, Copy, Debug, Serialize)]
pub struct Mapping {
    pub flash: u32,
    pub ram: u32,
}
impl<'a> Chip<'a> {
    /// Tier B CubeMX-derived targets outside the native peripheral database.
    /// The historical field name is kept for SDK clients. Check protected separately.
    pub fn cubemx_standard(&self) -> bool {
        self.mcu.starts_with("STM32") && profile(self.mcu).is_none()
    }
    /// C071 and G071 have native Standard devices. Their Protected ports
    /// deliberately share the reset-only CPU contract.
    pub fn reset_protected(&self) -> bool {
        self.cubemx_standard() || matches!(self.driver, "c071" | "g071")
    }
    /// Only exact reset-only targets with the smaller contiguous SRAM window.
    /// Their kernel still reserves 16 KiB for exception frames. Link and final
    /// verification independently reject data or idle stack overlap.
    pub fn compact_protected_ram(&self) -> bool {
        self.protected && self.reset_protected() && matches!(
            (self.mcu.get(..9), self.ram_bytes),
            (Some("STM32C071" | "STM32F373"), 24576) | (Some("STM32G411"), 22528)
        )
    }
    /// Keep the full 16 KiB MSP plus at least 4 KiB of kernel data and
    /// idle stack. Preserve the established 24 KiB floor on other ports.
    pub fn isolated_kernel_reserve(&self, mode: crate::Mode) -> u32 {
        if mode == crate::Mode::Protected && self.compact_protected_ram() {
            20 * 1024
        } else {
            24 * 1024
        }
    }
    /// A declared, privileged compare source, never a CPU proxy.
    pub fn budget_timer(&self) -> Option<(&'static str, u16)> {
        if matches!(self.driver, "v6m" | "v7m" | "v7em" | "v8m") {
            return reset::timer(self);
        }
        match (self.driver, variant(self.mcu)?.budget_timer) {
            ("f407" | "g474" | "h743", 5) if self.protected && self.irq_count > 50 => Some(("TIM5", 50)),
            ("g474", 2) if self.protected && self.irq_count > 28 => Some(("TIM2", 28)),
            ("c071" | "g071", 2) if self.protected && self.irq_count > 15 => Some(("TIM2", 15)),
            _ => None,
        }
    }
    pub fn cores(&self) -> u8 {
        match self.driver {
            "rvvirt" | "esp32s3" => 2,
            _ => 1,
        }
    }
    pub(crate) fn small_package(&self) -> bool {
        ["TSSOP20","UFQFPN28","LQFP32","UFQFPN32"].iter().any(|p|self.package.starts_with(p))
    }
    pub fn compact_stm32(&self) -> bool {
        matches!(self.driver,"c031"|"c071"|"g071")
    }
    /// Portion of each configured thread stack reserved by the MPU.
    /// It does not include exception frames, saved registers or caller usage.
    pub fn mpu_guard_bytes(&self) -> u32 {
        if self.thumb1() { 256 } else { 32 }
    }
    pub fn supports_mpu(&self) -> bool {
        self.mpu && (!self.thumb1() || (self.cpu == "cortex-m0plus" && self.protected))
    }
    pub fn thumb1(&self) -> bool {
        matches!(
            self.target,
            "thumbv6m-none-eabi" | "thumbv8m.base-none-eabi"
        )
    }
    pub fn cpu_reference(&self) -> bool {
        self.package == "VIRTUAL" && !self.bare()
    }
    /// The QEMU CPU proxy cannot run a program that initializes this MCU's IP.
    pub fn proxy_excludes_devices(&self) -> bool {
        self.driver != "f407" && !self.bare()
    }
    pub fn bare(&self) -> bool {
        matches!(self.driver, "rvvirt" | "esp32c3" | "esp32s3")
    }
    /// The Armv6-M CPU-only proxy has 16 KiB, even on larger targets.
    pub fn ram_limit(&self,simulation:bool,configured:u32)->u32{
        if simulation && self.compact_stm32() && self.simulation==Some("microbit"){configured.min(NRF51_MODEL.ram_bytes)}else{configured}
    }
    pub fn memory(&self, simulation: bool, bank: crate::RamBank) -> Mapping {
        if simulation && self.compact_stm32() {
            Mapping{flash:0,ram:0x2000_0000}
        } else if simulation && self.driver == "v8m" && self.cubemx_standard()
            && self.simulation == Some("mps2-an505") {
            // AN505 has only 32 KiB at 0x30000000. Use the contiguous
            // secure aliases of SSRAM1/2, without changing the physical map.
            Mapping { flash: 0x1000_0000, ram: 0x3800_0000 }
        } else if simulation && matches!(self.simulation, Some("mps2-an385" | "mps2-an386" | "mps2-an500")) {
            Mapping {
                flash: 0,
                ram: 0x2000_0000,
            }
        } else {
            Mapping {
                flash: self.flash,
                ram: if bank == crate::RamBank::Dtcm {
                    0x2000_0000
                } else {
                    self.ram
                },
            }
        }
    }
    /// Port omissions are applied before group aliases, including clock-only requests.
    pub fn excludes(&self, name: &str) -> bool {
        variant(self.mcu).is_some_and(|v| v.omit.contains(&name))
    }

    pub fn allows_pad(&self, bank: u8, index: u8) -> bool {
        index < 16
            && self
                .gpio
                .get(bank as usize)
                .is_some_and(|m| m & (1 << index) != 0)
    }
    pub fn reference(&self, board: &str) -> Hardware {
        Hardware {
            version: 1,
            mcu: self.mcu.into(),
            package: self.package.into(),
            board: board.into(),
            cpu_hz: self.clock_hz,
            target: None,
            platform: None,
            clock: None,
            sleep_clocks: None,
            flash_offset_bytes: None,
            flash_bytes: self.flash_bytes,
            ram_bytes: self.ram_bytes,
            ram_bank: crate::RamBank::Main,
            icache: false,
            dcache: false,
            sdram: None,
            remap: vec![],
            pins: Default::default(),
            devices: vec![],
            bindings: Default::default(),
            vendor: None,
            external: Default::default(),
        }
    }
}

pub(crate) fn i2c_filter_register(profile: &str) -> Option<&'static str> {
    match profile {
        "f401" | "f411" => Some("FLTR"),
        "g474" | "h743" | "c031" | "c071" | "g071" => Some("CR1"),
        _ => None,
    }
}

impl<'a> Chip<'a> {
    pub fn clock_key(&self) -> &'static str {
        variant(self.mcu)
            .and_then(|v| v.layout)
            .map_or(self.driver, |p| p.0)
    }
    /// Filter register access varies within the legacy F4 I2C block.
    pub fn i2c_filter_register(&self) -> Option<&'static str> {
        i2c_filter_register(self.clock_key())
    }
    pub fn g4_category(&self) -> u8 {
        variant(self.mcu).map_or(0, |v| v.g4_category)
    }
    pub fn dma_key(&self) -> &'static str {
        if self.g4_category() == 2 { "g431" } else { self.clock_key() }
    }
    pub fn small_axi(&self) -> bool {
        self.driver=="h743" && self.ram_bytes==384*1024
    }
    pub fn banks(&self) -> Vec<serde_json::Value> {
        use serde_json::json;
        if self.driver == "h743" {
            use ss_stm32::h7_memory::{Master, BANKS_384, BANKS_512};
            let banks = if self.small_axi() { BANKS_384 } else { BANKS_512 };
            return banks.iter().map(|bank|json!({
                "name":bank.name,"domain":bank.domain,"base":bank.range.base,"capacity":bank.range.size,
                "link": match bank.name{"AXI SRAM"=>Some("Main"),"DTCM"=>Some("DTCM"),_=>None},
                "tcm":bank.tcm,"reserved":bank.retained,
                "dma12":bank.reachable(Master::Dma12),
                "mdma":bank.reachable(Master::Mdma),
                "bdma":bank.reachable(Master::Bdma)
            })).collect();
        }
        let mut list =
            vec![json!({"name":"SRAM","base":self.ram,"capacity":self.ram_bytes,"link":"Main"})];
        if self.g4_category() == 2 {
            // RM0440. Only the contiguous system-bus view enters the linker or DMA.
            list[0]["dma12"] = json!(true);
            list[0]["ccm_alias"] = json!(0x2000_5800u32);
            list[0]["ccm_bytes"] = json!(10 * 1024);
            list[0]["ccm_direct_excluded"] = json!(0x1000_0000u32);
        } else if matches!(self.clock_key(), "g474" | "f407") {
            let capacity = match self.g4_category() {
                3 => 32,
                4 => 16,
                _ => 64,
            } * 1024;
            list.push(json!({"name":"CCM","base":0x1000_0000u32,"capacity":capacity,"link":null}));
        }
        list
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn die_level_memory_and_budget_source_follow_device_not_core() {
        for (mcu, cat, main, ccm, tim5) in [
            ("STM32G431KBT6", 2, 32, 10, false),
            ("STM32G441KBU6", 2, 32, 10, false),
            ("STM32G471RET6", 3, 96, 32, false),
            ("STM32G474RET6", 3, 96, 32, true),
            ("STM32G491RET6", 4, 96, 16, false),
            ("STM32G4A1RET6", 4, 96, 16, false),
        ] {
            let p = profile(mcu).unwrap();
            assert!(p.mpu);
            let timer = if tim5 { Some(("TIM5", 50)) }
                else { Some(("TIM2", 28)) };
            assert_eq!(p.protected, timer.is_some());
            assert_eq!(p.budget_timer(), timer);
            assert_eq!(p.g4_category(), cat);
            assert_eq!(p.ram_bytes, main * 1024);
            if cat == 2 {
                let banks = p.banks();
                assert_eq!(banks.len(), 1);
                assert_eq!(banks[0]["ccm_alias"], 0x2000_5800);
                assert_eq!(banks[0]["ccm_bytes"], ccm * 1024);
                assert_eq!(banks[0]["capacity"], 32 * 1024);
            } else {
                assert_eq!(p.banks()[1]["capacity"], ccm * 1024);
            }
            assert_eq!(p.dma_key(), if cat == 2 { "g431" } else { "g474" });
        }
    }
    #[test]
    fn h742_banks_do_not_inherit_larger_capacity_or_phantom_sram3() {
        let small=profile("STM32H742ZIT6").unwrap();
        let full=profile("STM32H743ZIT6").unwrap();
        assert!(small.small_axi() && !full.small_axi());
        assert_eq!(small.ram_bytes,384*1024);
        let layout=small.banks();
        let regions:Vec<_>=layout.iter().map(|b|(b["base"].as_u64().unwrap(),b["capacity"].as_u64().unwrap())).collect();
        assert!(regions.contains(&(0x24000000,384*1024)));
        assert!(regions.contains(&(0x30000000,32*1024)));
        assert!(regions.contains(&(0x30020000,16*1024)));
        assert!(!regions.iter().any(|(addr,_)| *addr==0x30040000));
        assert_eq!(regions.iter().map(|r|r.1).sum::<u64>(),692*1024);
        assert_eq!(full.banks().len(),layout.len()+1);
    }
    #[test]
    fn registered_variants_agree_with_the_catalog() {
        let mut names = std::collections::BTreeSet::new();
        for part in PROFILES {
            assert!(names.insert(part.mcu));
            if !part.mcu.starts_with("STM32") {
                continue;
            }
            let row = variant(part.mcu).expect("missing variant");
            let source = profile(row.reference).unwrap();
            assert_eq!(part.driver, source.driver);
            assert_eq!(
                (part.gpio, part.flash_bytes, part.package),
                (row.gpio, row.flash_bytes, row.package),
                "{}",
                part.mcu
            );
            let db = crate::hardware::database(part.mcu);
            for name in row.omit {
                assert!(!db.contains_key(*name))
            }
            for pad in db.values().flat_map(|v| v.pins.keys()) {
                let (b, i) = crate::hardware::pin_id(pad).unwrap();
                assert!(part.allows_pad(b, i))
            }
        }
        for row in variants::GROUPS {
            assert!(names.contains(row.mcu))
        }
        for mcu in ["STM32H743ZIT6", "STM32H743ZGT6", "STM32H743IIT6", "STM32H743BIT6"] {
            let db=crate::hardware::database(mcu);
            assert_eq!(db["SDMMC2"].pin_af["PG11"],10);
            assert_eq!(db["SDMMC2"].pins["PG11"],"SDMMC2_D2");
        }
        let small=crate::hardware::database("STM32H743VIT6");
        assert!(!small["SDMMC2"].pins.contains_key("PG11"));
        assert_eq!(small["SDMMC2"].pin_af["PB3"],9);
        assert!(!profile("STM32H743ZGT6").unwrap().allows_pad(2, 2));
        assert!(!profile("STM32F103CBT6").unwrap().protected);
        assert!(profile("STM32G474CBT6").unwrap().protected);
    }

    #[test]
    fn unreviewed_cubemx_target_profile_does_not_grant_protected() {
        let valid = TargetProfile {
            source: "cubemx".into(),
            family: "STM32L4".into(),
            series: "stm32l4xx".into(),
            cmsis_define: "STM32L476xx".into(),
            cpu: "cortex-m4".into(),
            fpu: Some("fpv4-sp-d16".into()),
            flash_base: 0x0800_0000,
            flash_max_bytes: 1024 * 1024,
            ram_base: 0x2000_0000,
            ram_max_bytes: 96 * 1024,
            irq_count: 82,
            reset_clock_hz: 4_000_000,
            tcm_axi_shared: None,
            db_version: Some("DB.6.0.150".into()),
            db_sha256: None,
            profile_sha256: None,
            header_sha256: None,
        };
        let chip = valid.resolve("STM32L476RGT6", "LQFP64").unwrap();
        assert!(chip.cubemx_standard());
        assert!(!chip.protected && !chip.mpu && chip.budget_timer().is_none());
        assert_eq!(chip.driver, "v7em");
        assert_eq!(chip.target, "thumbv7em-none-eabihf");
        assert_eq!(chip.fpu, Some("fpv4-sp-d16"));

        // Reject Cortex-A MPUs, bad CPU/FPU, overlapping memory, invalid IRQ counts.
        assert_eq!(valid.resolve("STM32MP157AAC3", "TFBGA361").unwrap_err().code, "SS202");
        let mut bad_cpu = valid.clone();
        bad_cpu.cpu = "cortex-a7".into();
        assert_eq!(bad_cpu.resolve("STM32L476RGT6", "LQFP64").unwrap_err().code, "SS203");
        let mut bound = valid.clone();
        bound.db_sha256 = Some("a".repeat(64));
        bound.profile_sha256 = Some(bound.identity("STM32L476RGT6", "LQFP64"));
        assert!(bound.resolve("STM32L476RGT6", "LQFP64").is_ok());
        assert!(bound.resolve("STM32L476RET6", "LQFP64").is_err());
        assert!(bound.resolve("STM32L476RGT6", "LQFP100").is_err());
        bound.ram_max_bytes += 1024;
        assert!(bound.resolve("STM32L476RGT6", "LQFP64").is_err());
        let mut offset = valid.clone();
        offset.flash_base += 256;
        assert!(offset.resolve("STM32L476RGT6", "LQFP64").is_err());
        offset.flash_base += 256;
        assert!(offset.resolve("STM32L476RGT6", "LQFP64").is_ok());
        offset.irq_count = 113;
        assert!(offset.resolve("STM32L476RGT6", "LQFP64").is_err());
        let mut u5 = valid.clone();
        u5.family = "STM32U5".into();
        u5.series = "stm32u5xx".into();
        u5.cpu = "cortex-m33".into();
        u5.fpu = Some("fpv5-sp-d16".into());
        u5.cmsis_define = "STM32U575xx".into();
        u5.ram_max_bytes = 770 * 1024;
        assert!(u5.resolve("STM32U575ZIT6", "LQFP144").is_err());
        u5.ram_max_bytes = 768 * 1024;
        assert!(u5.resolve("STM32U575ZIT6", "LQFP144").is_ok());
        let mut bad_overlap = valid.clone();
        bad_overlap.ram_base = 0x0800_1000;
        assert_eq!(bad_overlap.resolve("STM32L476RGT6", "LQFP64").unwrap_err().code, "SS203");
        let mut bad_irq = valid.clone();
        bad_irq.irq_count = 0;
        assert_eq!(bad_irq.resolve("STM32L476RGT6", "LQFP64").unwrap_err().code, "SS203");
    }
}

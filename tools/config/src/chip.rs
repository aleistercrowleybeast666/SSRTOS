//! Explicit reference profiles. Capacities describe a contiguous usable
//! region, not every memory domain advertised for a device family.
use crate::{Hardware, Serialize};

#[derive(Debug, Clone, Copy, Serialize)]
pub struct Chip {
    pub mcu: &'static str,
    pub package: &'static str,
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
    pub gpio: [u16; 7],
}

const F407_VG: Chip = Chip {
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
    gpio: [0x9fff, 0xffff, 0xffff, 0xffff, 0xffff, 0, 0],
};

const G474_RE: Chip = Chip {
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
    gpio: [0x9fff, 0xffff, 0x3fff, 0x0004, 0, 0, 0],
};

// CPU reference layout. No board peripheral initialization or live flash plan.
const NRF51_MODEL: Chip = Chip {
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
    gpio: [0; 7],
};

// Secure reset aliases on AN505 and the internal TCMs on AN547.
// These profiles run in one domain, with no TrustZone or MPU transition.
const AN505: Chip = Chip {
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
const AN547: Chip = Chip {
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

pub const PROFILES: &[Chip] = &[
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
        gpio: [0x1fff, 0xffe3, 0x2000, 0, 0, 0, 0],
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
        gpio:[0x9fff,0xffff,0x3fff,0xffff,0xffff,0x07c0,0x0040],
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
        driver:"rvvirt", gpio:[0;7],
    },
    Chip {
        mcu:"ESP32C3", package:"QFN32", cpu:"rv32imc",
        target:"riscv32imc-unknown-none-elf",clock_hz:40_000_000,
        flash:0,flash_bytes:2*1024*1024,ram:0x3fca_0000,ram_bytes:128*1024,
        irq_count:31, fpu:None,mpu:false,protected:false,simulation:Some("esp32c3"),
        simulation_scope:"Espressif QEMU ESP32-C3, M mode, TIMG0, UART0. No radio, flash writing or board validation.",
        driver:"esp32c3",gpio:[0;7],
    },
    Chip {
        mcu:"ESP32S3",package:"QFN56",cpu:"xtensa-lx7",target:"xtensa-esp32s3-none-elf",
        clock_hz:40_000_000,flash:0,flash_bytes:2*1024*1024,ram:0x3fcb_0000,ram_bytes:128*1024,
        irq_count:32,fpu:Some("xtensa-fp"),mpu:false,protected:false,simulation:Some("esp32s3"),
        simulation_scope:"Espressif QEMU ESP32-S3, two LX7 cores and TIMG0/1, no radio or physical validation",
        driver:"esp32s3",gpio:[0;7],
    },
];
pub fn profile(name: &str) -> Option<&'static Chip> {
    PROFILES.iter().find(|c| c.mcu == name)
}
#[derive(Clone, Copy, Debug, Serialize)]
pub struct Mapping {
    pub flash: u32,
    pub ram: u32,
}
impl Chip {
    /// A declared, privileged compare source, never a CPU proxy.
    pub fn budget_timer(&self) -> Option<(&'static str, u16)> {
        match self.driver {
            "f407" | "g474" | "h743" if self.irq_count > 50 => Some(("TIM5", 50)),
            _ => None,
        }
    }
    pub fn cores(&self) -> u8 {
        match self.driver {
            "rvvirt" | "esp32s3" => 2,
            _ => 1,
        }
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
    pub fn memory(&self, simulation: bool, bank: crate::RamBank) -> Mapping {
        if simulation && self.simulation == Some("mps2-an500") {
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
            platform: None,
            clock: None,
            flash_bytes: self.flash_bytes,
            ram_bytes: self.ram_bytes,
            ram_bank: crate::RamBank::Main,
            icache: false,
            dcache: false,
            sdram: None,
            pins: Default::default(),
            devices: vec![],
            bindings: Default::default(),
            vendor: None,
            external: Default::default(),
        }
    }
}

impl Chip {
    pub fn banks(&self) -> Vec<serde_json::Value> {
        use serde_json::json;
        if self.driver == "h743" {
            use ss_stm32::h7_memory::{Master, BANKS};
            return BANKS.iter().map(|bank|json!({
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
        if self.driver == "g474" || self.driver == "f407" {
            let capacity = if self.driver == "g474" {
                32 * 1024
            } else {
                64 * 1024
            };
            list.push(json!({"name":"CCM","base":0x1000_0000u32,"capacity":capacity,"link":null}));
        }
        list
    }
}

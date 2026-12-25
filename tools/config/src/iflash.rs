//! Explicit data-only region of internal flash. The image (including all
//! unused bytes in its link reservation) can never overlap this capability.
use crate::{chip, validate::error, Device, Diagnostic, Hardware, Mode, Project, Right};

const BASE: u32 = 0x0800_0000;
const K: u32 = 1024;
pub(crate) fn setting(name: &str) -> bool {
    matches!(
        name,
        "write_start" | "write_bytes" | "maintenance" | "vdd_min_mv"
    )
}

impl Hardware {
    pub fn flash_writable(&self) -> bool {
        self.devices
            .iter()
            .any(|d| d.name == "FLASH" && d.settings.keys().any(|k| setting(k)))
    }
}

/// ABI words 0..6 are consumed by both the driver and the artifact check.
/// Do not infer flash density from the device ID read on a development board.
#[derive(Clone, Debug, serde::Serialize)]
pub struct Partition {
    pub start: u32,
    pub bytes: u32,
    pub erase_bytes: u32,
    pub program_bytes: u32,
    pub rww: bool,
    pub rated_bytes: u32,
    pub busy_ticks: u32,
}
impl Partition {
    pub fn words(&self) -> [u32; 7] {
        [
            self.start,
            self.bytes,
            self.erase_bytes,
            self.program_bytes,
            u32::from(self.rww),
            self.rated_bytes,
            self.busy_ticks,
        ]
    }
}
fn geometry(chip: &chip::Chip<'_>, start: u32, end: u32) -> Result<(u32, u32, bool), &'static str> {
    if chip.driver == "g474" && chip.g4_category() != 3 {
        return Err("FLASH write service needs the reviewed dual-bank G4 layout");
    }
    let half = chip.flash_bytes / 2;
    // Only dense, contiguous, non-swapped bank 2 profiles. For smaller
    // G4/H7 density codes, don't infer the second bank from a larger die.
    let separate=match chip.driver {
        "h743"|"g474" if end<=half => false,
        "h743" if start>=half&&chip.flash_bytes==2048*K => true,
        "g474" if start>=half&&chip.flash_bytes==512*K => true,
        "h743"|"g474"=>return Err("FLASH range crosses banks or needs an unmodelled second bank. Use bank 1 or a full-density bank 2"),
        _=>false,
    };
    let (erase, unit) = match chip.driver {
        "f103" if chip.flash_bytes <= 128 * K => (K, 2),
        // Homogeneous subrange of the F4 sector layout.
        "f407" if end <= 64 * K => (16 * K, 4),
        "f407" if start >= 64 * K && end <= 128 * K => (64 * K, 4),
        "f407" if start >= 128 * K => (128 * K, 4),
        "f407" => return Err(
            "FLASH partition must remain in a uniform sector group (0..64, 64..128 or 128+ KiB)",
        ),
        "g474" => (2 * K, 8),
        "h743" => (128 * K, 32),
        _ => return Err("no installed internal FLASH geometry for this chip"),
    };
    if start % erase != 0 || end % erase != 0 {
        return Err("FLASH write_start and write_bytes must delimit complete erase units");
    }
    Ok((erase, unit, separate))
}

impl Project {
    pub fn flash_partition(&self) -> Result<Option<Partition>, Diagnostic> {
        if !self.hardware.flash_writable() {
            return Ok(None);
        }
        let chip = chip::profile(&self.hardware.mcu)
            .ok_or_else(|| error("SS208", "mcu", "unknown FLASH adapter"))?;
        self.hardware
            .devices
            .iter()
            .find(|d| d.name == "FLASH")
            .map(|d| {
                self.flash_range(d, chip)
                    .map_err(|s| error("SS208", "devices.FLASH", s))
            })
            .transpose()
    }
    pub(crate) fn flash_range(
        &self,
        d: &Device,
        chip: &chip::Chip<'_>,
    ) -> Result<Partition, &'static str> {
        let h = &self.hardware;
        let s = &self.system;
        let k = &s.kernel;
        if s.mode != Mode::Standard
            || k.mpu
            || !k.enforce_permissions
            || k.tickless
            || k.tick_hz == 0
            || d.settings.get("init") != Some(&1)
            || d.irq.is_some()
            || d.dma.is_some()
            || !d.pins.is_empty()
        {
            return Err("FLASH writes require explicit init, flat Standard, periodic ticks and permissions. No IRQ, DMA or pins");
        }
        if chip.flash != BASE || h.dcache || h.vendor.is_some() {
            return Err("FLASH writes require the native reset mapping without data cache or a vendor backend");
        }
        let p = |key: &str| {
            d.settings.get(key).copied().ok_or("FLASH writes require write_start, write_bytes, vdd_min_mv and explicit maintenance=0 or 1")
        };
        let start = p("write_start")?;
        let bytes = p("write_bytes")?;
        let vdd = p("vdd_min_mv")?;
        if !(2700..=3600).contains(&vdd)
            || h.clock
                .as_ref()
                .and_then(|c| c.options.vdd_min_mv)
                .is_some_and(|n| n != vdd)
        {
            return Err("FLASH programming requires a declared guaranteed 2700..3600 mV floor matching the clock plan");
        }
        let Some(offset) = start.checked_sub(BASE) else {
            return Err("FLASH write_start must be an absolute internal address");
        };
        let Some(end) = offset.checked_add(bytes) else {
            return Err("FLASH partition overflows");
        };
        if offset < h.flash_bytes || bytes == 0 || end > chip.flash_bytes {
            return Err("FLASH write area must begin after the complete firmware reservation and end within the rated Flash");
        }
        let (erase_bytes, program_bytes, rww) = geometry(chip, offset, end)?;
        if p("maintenance")? != u32::from(!rww) {
            return Err("FLASH requires maintenance=1 on the execution bank or maintenance=0 for a separate data bank");
        }
        if !rww {
            if s.apps.len() != 1
                || s.apps[0].threads.len() != 1
                || s.apps[0].dynamic.is_some()
                || !s.windows.is_empty()
                || s.services.watchdog_ticks != 0
                || h.devices.iter().any(|d| {
                    matches!(d.name.as_str(), "WWDG" | "IWDG") && d.settings.get("init") == Some(&1)
                })
            {
                return Err("same-bank FLASH can stall the processor. Use a single static maintenance thread without time windows or watchdog");
            }
            let t = &s.apps[0].threads[0];
            if t.period_ticks != 0
                || t.deadline_ticks != 0
                || t.budget_ticks != 0
                || t.wcet_ticks.is_some()
            {
                return Err(
                    "same-bank FLASH maintenance cannot promise a period, budget, deadline or WCET",
                );
            }
        }
        let busy_ticks = k
            .tick_hz
            .checked_mul(5)
            .ok_or("FLASH timeout tick overflow")?;
        Ok(Partition {
            start,
            bytes,
            erase_bytes,
            program_bytes,
            rww,
            rated_bytes: chip.flash_bytes,
            busy_ticks,
        })
    }
    pub(crate) fn check_flash_owner(&self) -> Result<(), Diagnostic> {
        if let Some(p) = self.flash_partition()? {
            let writes = self
                .system
                .apps
                .iter()
                .flat_map(|a| &a.permissions)
                .filter(|g| {
                    self.hardware.controller(&g.device) == "FLASH"
                        && g.rights.contains(&Right::Write)
                })
                .collect::<Vec<_>>();
            if writes.len() != 1
                || writes[0].first != p.start
                || writes[0].last != p.start + p.bytes - 1
            {
                return Err(error("SS208","devices.FLASH","one exclusive read + write grant must cover exactly the declared data partition"));
            }
        }
        Ok(())
    }
}

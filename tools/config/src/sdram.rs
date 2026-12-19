//! External RAM is a planning input. The internal SRAM limit, linker,
//! boot path, MPU and DMA grants must not depend on this estimate.
use super::*;
use crate::validate::error;
use serde_json::{json, Value};
use ss_stm32::sdram::{Geometry, Requirements};

#[derive(Debug, Copy, Clone, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Sdram {
    pub bank: u8,
    pub width: u8,
    pub rows: u8,
    pub columns: u8,
    pub internal_banks: u8,
    pub cas: u8,
    pub divider: u8,
    pub max_clock_hz: u32,
    pub refresh_window_us: u32,
    pub refresh_cycles: u16,
    pub startup_us: u32,
    pub tmrd_clocks: u8,
    pub txsr_ns: u32,
    pub tras_ns: u32,
    pub trc_ns: u32,
    pub trfc_ns: u32,
    pub twr_ns: u32,
    pub trp_ns: u32,
    pub trcd_ns: u32,
}
impl Hardware {
    pub fn sdram_plan(&self) -> Result<Option<Value>, Diagnostic> {
        let Some(x) = self.sdram else { return Ok(None) };
        if self.mcu != "STM32H743ZIT6" || self.cpu_hz != 64_000_000 {
            return Err(error(
                "SS210",
                "sdram",
                "SDRAM planning requires the H743 reset-clock profile",
            ));
        }
        let geometry = Geometry {
            bank: x.bank,
            width: x.width,
            rows: x.rows,
            columns: x.columns,
            internal_banks: x.internal_banks,
            cas: x.cas,
            divider: x.divider,
        };
        let requirements = Requirements {
            max_clock_hz: x.max_clock_hz,
            refresh_window_us: x.refresh_window_us,
            refresh_cycles: x.refresh_cycles,
            startup_us: x.startup_us,
            tmrd_clocks: x.tmrd_clocks,
            txsr_ns: x.txsr_ns,
            tras_ns: x.tras_ns,
            trc_ns: x.trc_ns,
            trfc_ns: x.trfc_ns,
            twr_ns: x.twr_ns,
            trp_ns: x.trp_ns,
            trcd_ns: x.trcd_ns,
        };
        let p = geometry.plan(self.cpu_hz, requirements).map_err(|_| {
            error(
                "SS210",
                "sdram",
                "invalid FMC geometry, source clock, timing or refresh interval",
            )
        })?;
        Ok(Some(json!({
            "scope":"planning_only","pins_validated":false,"linked_bytes":0,"startup_enabled":false,
            "base":p.base,"bytes":p.bytes,"fmc_source_hz":self.cpu_hz,"divider":x.divider,
            "sdclk_floor_hz":p.clock_floor_hz,"sdrtr_count":p.refresh_count,
            "sdcr_mask_value":p.control,"sdtr_mask_value":p.timing,"cycles":p.cycles,
            "sdcmr_sequence":p.commands,"delay_after_clock_enable_us":p.startup_us
        })))
    }
}

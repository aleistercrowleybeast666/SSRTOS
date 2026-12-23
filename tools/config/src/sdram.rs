//! SDRAM is opt-in, never counted in the internal SRAM limit, boot stack,
//! MPU map or DMA grants. An inert planning input alone cannot enable a pad.
use super::*;
use crate::validate::error;
use serde_json::{json, Value};
use ss_stm32::sdram::{Geometry, Requirements};
use std::collections::BTreeSet;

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

    #[serde(default)]
    pub read_pipe: u8,
    #[serde(default)]
    pub read_burst: u8,
    /// Bound both the source and CPU clocks even without an explicit tree.
    #[serde(default)]
    pub tolerance_ppm: u32,
}

fn issue(why: &str) -> Diagnostic {
    error("SS210", "sdram", why)
}

impl Sdram {
    pub fn signals(&self) -> Result<BTreeSet<String>, Diagnostic> {
        if !matches!(self.width, 8 | 16)
            || !(11..=13).contains(&self.rows)
            || !matches!(self.internal_banks, 2 | 4)
            || !(1..=2).contains(&self.bank)
        {
            return Err(issue(
                "FMC native routing requires 8 or 16 data lines, 11..13 row bits and bank 1 or 2",
            ));
        }
        let mut required = BTreeSet::from([
            "FMC_SDCLK".to_owned(),
            "FMC_SDNRAS".to_owned(),
            "FMC_SDNCAS".to_owned(),
            "FMC_SDNWE".to_owned(),
            format!("FMC_SDCKE{}", self.bank - 1),
            format!("FMC_SDNE{}", self.bank - 1),
        ]);
        for (role, n) in [
            ("A", self.rows),
            ("BA", self.internal_banks / 2),
            ("D", self.width),
            ("NBL", self.width / 8),
        ] {
            required.extend((0..n).map(|i| format!("FMC_{role}{i}")));
        }
        Ok(required)
    }
}

struct Layout {
    plan: ss_stm32::sdram::Plan,
    words: [u32; 19],
    source: u32,
    minimum: u32,
    maximum: u32,
    ppm: u32,
    active: bool,
}

impl Hardware {
    pub fn fmc_enabled(&self) -> bool {
        self.devices
            .iter()
            .any(|d| d.name == "FMC" && d.settings.get("init") == Some(&1))
    }

    fn validate_sdram_pads(&self, x: Sdram) -> Result<(), Diagnostic> {
        let d = self
            .devices
            .iter()
            .find(|d| d.name == "FMC")
            .ok_or_else(|| issue("missing FMC device"))?;
        let db = hardware::database(&self.mcu);
        let fmc = db
            .get("FMC")
            .ok_or_else(|| issue("no SDRAM routing for this package"))?;
        let mut remaining = x.signals()?;
        for pad in &d.pins {
            let signal = self
                .pins
                .get(pad)
                .ok_or_else(|| issue("unassigned FMC pad"))?;
            if fmc.pins.get(pad) != Some(signal) || !remaining.remove(signal) {
                return Err(issue(&format!(
                    "unexpected or repeated FMC signal {pad} {signal}"
                )));
            }
        }
        if remaining.is_empty() {
            Ok(())
        } else {
            Err(issue(&format!(
                "missing FMC signals {}",
                remaining.into_iter().collect::<Vec<_>>().join(", ")
            )))
        }
    }

    fn layout(&self) -> Result<Option<Layout>, Diagnostic> {
        let active = self.fmc_enabled();
        let Some(x) = self.sdram else {
            if active {
                return Err(issue(
                    "enabled FMC requires explicit [sdram] part geometry and timing",
                ));
            }
            return Ok(None);
        };
        let chip = chip::profile(&self.mcu)
            .filter(|c| c.driver == "h743")
            .ok_or_else(|| issue("FMC SDRAM requires an H743 profile"))?;
        if x.read_pipe > 2 || x.read_burst > 1 || x.tolerance_ppm >= 1_000_000 {
            return Err(issue("invalid RPIPE, RBURST or clock tolerance"));
        }
        let rates = self.clock_rates(chip)?;
        let source = rates
            .driver_hz("FMC", chip.driver)
            .ok_or_else(|| issue("no FMC clock"))?;
        let selected = rates.selected.get("FMC").map_or("HCLK", String::as_str);
        let selector = clock::selectors("h743")
            .and_then(|map| map.get("FMC"))
            .and_then(|s| s.sources.iter().position(|n| n == selected))
            .ok_or_else(|| issue("unknown FMC clock selector"))? as u32;
        let ppm = x.tolerance_ppm.max(
            self.clock
                .as_ref()
                .and_then(|clk| clk.options.tolerance_ppm)
                .unwrap_or(0),
        );
        let [minimum, maximum] = clock::profile::interval(source, ppm);
        let cpu_max = clock::profile::interval(rates.cpu_hz, ppm)[1];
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

        let mut plan = geometry
            .plan_range(minimum, maximum, requirements)
            .map_err(|_| issue("invalid FMC geometry, source clock, timing or refresh interval"))?;
        if active {
            self.validate_sdram_pads(x)?;
            if maximum > 200_000_000 || maximum.div_ceil(u32::from(x.divider)) > 100_000_000 {
                return Err(issue(
                    "FMC source or SDCLK exceeds the adapter limit (200 / 100 MHz)",
                ));
            }
        }
        plan.control[0].1 |= (u32::from(x.read_pipe) << 13) | (u32::from(x.read_burst) << 12);
        // 256 SDCLKs cover the slowest 8-refresh sequence at 16 cycles per
        // refresh, with a further margin for synchronization.
        if plan.clock_floor_hz == 0 {
            return Err(issue("FMC clock below 1 Hz"));
        }
        let guard = (256 * u64::from(cpu_max))
            .div_ceil(u64::from(plan.clock_floor_hz))
            .max(256);
        if guard > 1_000_000 {
            return Err(issue("FMC command guard exceeds startup limit"));
        }
        let words = plan.words(cpu_max.div_ceil(1_000_000), guard as u32, selector);
        Ok(Some(Layout {
            plan,
            words,
            source,
            minimum,
            maximum,
            ppm,
            active,
        }))
    }

    pub fn fmc_words(&self) -> Result<Option<[u32; 19]>, Diagnostic> {
        Ok(self.layout()?.filter(|s| s.active).map(|s| s.words))
    }

    pub fn sdram_plan(&self) -> Result<Option<Value>, Diagnostic> {
        let Some(s) = self.layout()? else {
            return Ok(None);
        };
        let p = s.plan;
        let mut db = hardware::database(&self.mcu);
        let pin_choices = db.remove("FMC").and_then(|device| {
            let mut choices = BTreeMap::new();
            for signal in self.sdram?.signals().ok()? {
                let pins = device
                    .pins
                    .iter()
                    .filter(|(_, role)| **role == signal)
                    .map(|(pad, _)| pad.clone())
                    .collect::<Vec<_>>();
                if pins.is_empty() {
                    return None;
                }
                choices.insert(signal, pins);
            }
            Some(choices)
        });
        Ok(Some(json!({
            "pin_choices":pin_choices,
            "scope":if s.active{"standard_mapped"}else{"planning_only"},
            "pins_validated":s.active,"linked_bytes":0,"startup_enabled":s.active,"physical":"UNKNOWN",
            "base":p.base,"bytes":p.bytes,"fmc_source_hz":s.source,"divider":self.sdram.unwrap().divider,
            "fmc_interval_hz":[s.minimum,s.maximum],"tolerance_ppm":s.ppm,
            "sdclk_floor_hz":p.clock_floor_hz,"sdrtr_count":p.refresh_count,
            "sdcr_mask_value":p.control,"sdtr_mask_value":p.timing,"cycles":p.cycles,
            "sdcmr_sequence":p.commands,"delay_after_clock_enable_us":p.startup_us,
            "command_guard_cycles":s.words[4],"controller_selector":s.words[5]
        })))
    }
}

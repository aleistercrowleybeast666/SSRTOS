//! Translate only a complete, consistent RCC proposal. No automatic fallback
//! from a selected, unsupported PLL to the reset oscillator.
use super::Import;
use crate::{
    chip::Chip,
    clock::{Clock, Pll, Source},
    Hardware,
};
use serde::Serialize;
use std::collections::BTreeMap;

#[derive(Debug, Default, Serialize)]
pub struct ClockImport {
    pub status: &'static str,
    pub message: String,
    pub assumptions: Vec<String>,
}

type Result<T> = std::result::Result<T, String>;

pub(super) fn known(k: &str) -> bool {
    matches!(
        k,
        "RCC.SYSCLKSource"
            | "RCC.SYSCLKSourceVirtual"
            | "RCC.PLLSource"
            | "RCC.PLLSourceVirtual"
            | "RCC.PLL1Source"
            | "RCC.PLLM"
            | "RCC.PLL1M"
            | "RCC.PLLM_VALUE"
            | "RCC.PLLN"
            | "RCC.PLL1N"
            | "RCC.PLLN_VALUE"
            | "RCC.PLLR"
            | "RCC.PLLR_VALUE"
            | "RCC.PLLP"
            | "RCC.PLL1P"
            | "RCC.PLLP_VALUE"
            | "RCC.PLLFRACN"
            | "RCC.PLL1FRACN"
            | "RCC.HSE_VALUE"
            | "RCC.HSE_VALUE_Value"
            | "RCC.HSEFreq_Value"
            | "RCC.HSEState"
            | "RCC.HSE"
            | "RCC.D1CPRE"
            | "RCC.SYSCLKDivider"
            | "RCC.HSIDiv"
            | "RCC.TIMPresSelection"
            | "RCC.TIMPRE"
            | "RCC.AHBCLKDivider"
            | "RCC.HPRE"
            | "RCC.APB1CLKDivider"
            | "RCC.D2PPRE1"
            | "RCC.APB2CLKDivider"
            | "RCC.D2PPRE2"
            | "RCC.APB3CLKDivider"
            | "RCC.APB4CLKDivider"
            | "RCC.VoltageScale"
            | "RCC.PWRVoltageScale"
            | "PWR.VoltageScaling"
            | "RCC.FlashLatency"
            | "FLASH.Latency"
            | "RCC.SYSCLKFreq_Value"
            | "RCC.SYSCLKFreq_VALUE"
            | "RCC.CortexFreq_Value"
            | "RCC.CPUFreq_Value"
            | "RCC.HCLKFreq_Value"
            | "RCC.AHBFreq_Value"
            | "RCC.APB1Freq_Value"
            | "RCC.PCLK1Freq_Value"
            | "RCC.APB2Freq_Value"
            | "RCC.PCLK2Freq_Value"
            | "RCC.APB1TimFreq_Value"
            | "RCC.APB2TimFreq_Value"
            | "RCC.HSI_VALUE"
    )
}

struct Input<'a>(&'a BTreeMap<String, String>);

impl Input<'_> {
    fn value(&self, keys: &[&str]) -> Result<Option<&str>> {
        let mut selected = None;
        for key in keys {
            if let Some(raw) = self.0.get(*key) {
                if selected.is_some_and(|s| s != raw.as_str()) {
                    return Err(format!("conflicting clock properties {}", keys.join(", ")));
                }
                selected = Some(raw.as_str());
            }
        }
        Ok(selected)
    }

    fn number(&self, keys: &[&str], prefixes: &[&str]) -> Result<Option<u32>> {
        let Some(raw) = self.value(keys)? else {
            return Ok(None);
        };
        let text = prefixes
            .iter()
            .find_map(|p| raw.strip_prefix(p))
            .unwrap_or(raw);
        text.parse::<u32>()
            .map(Some)
            .map_err(|_| format!("invalid {} = {raw}", keys[0]))
    }

    fn check(&self, keys: &[&str], expected: u32) -> Result<()> {
        if let Some(n) = self.number(keys, &[])? {
            if n != expected {
                return Err(format!(
                    "{} declares {n} Hz, derived {expected} Hz",
                    keys[0]
                ));
            }
        }
        Ok(())
    }

    fn pll(&self, part: &Chip) -> Result<(Source, Pll)> {
        let src = match self.value(&["RCC.PLLSource", "RCC.PLLSourceVirtual", "RCC.PLL1Source"])? {
            Some("RCC_PLLSOURCE_HSI" | "HSI") => Source::PllHsi,
            Some("RCC_PLLSOURCE_HSE" | "HSE") => Source::PllHse,
            _ => return Err("missing or unsupported PLL input source".into()),
        };
        let m = self
            .number(
                &["RCC.PLLM", "RCC.PLL1M", "RCC.PLLM_VALUE"],
                &["RCC_PLLM_DIV"],
            )?
            .ok_or("missing PLLM")?;
        let n = self
            .number(&["RCC.PLLN", "RCC.PLL1N", "RCC.PLLN_VALUE"], &[])?
            .ok_or("missing PLLN")?;
        let div = if part.driver == "g474" {
            self.number(&["RCC.PLLR", "RCC.PLLR_VALUE"], &["RCC_PLLR_DIV"])?
        } else {
            self.number(
                &["RCC.PLLP", "RCC.PLL1P", "RCC.PLLP_VALUE"],
                &["RCC_PLLP_DIV"],
            )?
        }
        .ok_or("missing output divisor PLLP (F4/H7) or PLLR (G4)")?;
        if self
            .number(&["RCC.PLLFRACN", "RCC.PLL1FRACN"], &[])?
            .unwrap_or(0)
            != 0
        {
            return Err("fractional PLL not supported".into());
        }
        Ok((src, Pll { m, n, div }))
    }

    fn plan(
        &self,
        part: &Chip,
        hw: &mut Hardware,
        source: &str,
        notes: &mut Vec<String>,
    ) -> Result<()> {
        let (source, pll) = match source {
            "HSI" | "RCC_SYSCLKSOURCE_HSI" => (Source::Hsi, None),
            "HSE" | "RCC_SYSCLKSOURCE_HSE" => (Source::Hse, None),
            "PLLCLK" | "RCC_SYSCLKSOURCE_PLLCLK" | "RCC_SYSCLKSOURCE_PLL1" => {
                let (source, factors) = self.pll(part)?;
                (source, Some(factors))
            }
            _ => return Err(format!("unsupported system source {source}")),
        };
        let external = matches!(source, Source::Hse | Source::PllHse);
        let hse_hz = if external {
            Some(
                self.number(
                    &["RCC.HSE_VALUE", "RCC.HSE_VALUE_Value", "RCC.HSEFreq_Value"],
                    &[],
                )?
                .ok_or("missing external oscillator frequency")?,
            )
        } else {
            None
        };
        let bypass = if external {
            match self.value(&["RCC.HSEState", "RCC.HSE"])? {
                Some("RCC_HSE_BYPASS" | "Bypass" | "BYPASS") => true,
                Some("RCC_HSE_ON" | "Oscillator" | "ON") => false,
                _ => {
                    return Err("confirm crystal or bypass in RCC.HSEState before using HSE".into())
                }
            }
        } else {
            false
        };
        if self
            .number(&["RCC.D1CPRE", "RCC.SYSCLKDivider"], &["RCC_SYSCLK_DIV"])?
            .unwrap_or(1)
            != 1
            || self.number(&["RCC.HSIDiv"], &["RCC_HSI_DIV"])?.unwrap_or(1) != 1
            || !matches!(
                self.value(&["RCC.TIMPresSelection", "RCC.TIMPRE"])?,
                None | Some("RCC_TIMPRES_DESACTIVATED" | "0")
            )
        {
            return Err("non-default CPU, HSI or TIMPRE divider".into());
        }
        let ahb_div = self
            .number(
                &["RCC.AHBCLKDivider", "RCC.HPRE"],
                &["RCC_SYSCLK_DIV", "RCC_HCLK_DIV"],
            )?
            .unwrap_or(1);
        let apb1_div = self
            .number(
                &["RCC.APB1CLKDivider", "RCC.D2PPRE1"],
                &["RCC_HCLK_DIV", "RCC_APB1_DIV"],
            )?
            .unwrap_or(1);
        let apb2_div = self
            .number(
                &["RCC.APB2CLKDivider", "RCC.D2PPRE2"],
                &["RCC_HCLK_DIV", "RCC_APB2_DIV"],
            )?
            .unwrap_or(1);
        if part.driver == "h743" {
            for k in ["RCC.APB3CLKDivider", "RCC.APB4CLKDivider"] {
                if self
                    .number(&[k], &["RCC_HCLK_DIV"])?
                    .is_some_and(|d| d != apb1_div)
                {
                    return Err(format!("{k} must match APB1 in this adapter"));
                }
            }
        }
        let scale = self.number(
            &[
                "RCC.VoltageScale",
                "RCC.PWRVoltageScale",
                "PWR.VoltageScaling",
            ],
            &["PWR_REGULATOR_VOLTAGE_SCALE"],
        )?;
        let ws = self.number(&["RCC.FlashLatency", "FLASH.Latency"], &["FLASH_LATENCY_"])?;
        let (default_scale, bound, step) =
            crate::clock::power_limits(part.driver).ok_or("no static RCC adapter on this part")?;
        let voltage_scale = scale
            .unwrap_or(default_scale)
            .try_into()
            .map_err(|_| "invalid voltage scale")?;
        let flash_wait_states = ws
            .unwrap_or(bound)
            .try_into()
            .map_err(|_| "invalid FLASH latency")?;
        hw.clock = Some(Clock {
            options: Default::default(),
            source,
            hse_hz,
            bypass,
            pll,
            ahb_div,
            apb1_div,
            apb2_div,
            voltage_scale,
            flash_wait_states,
        });
        let rates = hw.clock_rates(part).map_err(|e| e.to_string())?;
        self.check(
            &["RCC.SYSCLKFreq_Value", "RCC.SYSCLKFreq_VALUE"],
            rates.sys_hz,
        )?;
        self.check(&["RCC.CortexFreq_Value", "RCC.CPUFreq_Value"], rates.cpu_hz)?;
        self.check(&["RCC.HCLKFreq_Value", "RCC.AHBFreq_Value"], rates.ahb_hz)?;
        self.check(
            &["RCC.APB1Freq_Value", "RCC.PCLK1Freq_Value"],
            rates.apb1_hz,
        )?;
        self.check(
            &["RCC.APB2Freq_Value", "RCC.PCLK2Freq_Value"],
            rates.apb2_hz,
        )?;
        self.check(&["RCC.APB1TimFreq_Value"], rates.tim_apb1_hz)?;
        self.check(&["RCC.APB2TimFreq_Value"], rates.tim_apb2_hz)?;
        if matches!(source, Source::Hsi | Source::PllHsi) {
            self.check(&["RCC.HSI_VALUE"], part.clock_hz)?;
        }
        if scale.is_none() {
            notes.push(format!(
                "use adapter voltage scale {voltage_scale}, verify board supply"
            ));
        }
        if ws.is_none() {
            let n = rates.ahb_hz.max(part.clock_hz).div_ceil(step) - 1;
            hw.clock.as_mut().unwrap().flash_wait_states = n as u8;
            notes.push(format!(
                "derive {n} flash wait states from the platform limits"
            ));
        }
        hw.cpu_hz = rates.cpu_hz;
        hw.clock_rates(part).map_err(|e| e.to_string())?;
        notes.push(
            "omitted AHB/APB1/APB2 dividers use 1, review all kernel clocks before use".into(),
        );
        Ok(())
    }
}

pub(super) fn classify(import: &mut Import, part: &Chip) {
    let fields = Input(&import.requested_clocks);
    let mut proposal = import.hardware.clone();
    let review = &mut import.clock_review;
    let result = match fields.value(&["RCC.SYSCLKSource", "RCC.SYSCLKSourceVirtual"]) {
        Ok(None) => {
            review.status = if fields.0.is_empty() {
                "absent"
            } else {
                "incomplete"
            };
            review.message =
                "No explicit SYSCLK source. Keep project clocks, review requested frequencies."
                    .into();
            if !fields.0.is_empty() {
                import.warnings.push(review.message.clone());
            }
            return;
        }
        Ok(Some(source)) => fields.plan(part, &mut proposal, source, &mut review.assumptions),
        Err(why) => Err(why),
    };
    match result {
        Ok(()) => {
            import.hardware = proposal;
            review.status = "derived";
            review.message = "Static RCC proposal agrees with supported frequency fields. Board confirmation required.".into();
        }
        Err(why) => {
            review.status = "unsupported";
            review.message = why;
            import.warnings.push(review.message.clone());
        }
    }
}

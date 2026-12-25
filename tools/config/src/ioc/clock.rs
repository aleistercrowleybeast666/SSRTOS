//! Translate only a complete, consistent RCC proposal. No automatic fallback
//! from a selected, unsupported PLL to the reset oscillator.
mod board;
mod factors;
mod selectors;
use super::Import;
use crate::{
    chip::Chip,
    clock::{profile, Clock, Options, Pll, Source},
    Hardware,
};
pub use board::Board;
use board::{agree, Wiring};
use serde::Serialize;
use std::collections::BTreeMap;

#[derive(Debug, Default, Serialize)]
pub struct ClockImport {
    pub status: &'static str,
    pub message: String,
    pub assumptions: Vec<String>,
    pub board: Board,
}

type Result<T> = std::result::Result<T, String>;

pub(super) fn known(part: &Chip, k: &str) -> bool {
    part.compact_stm32() && matches!(k,"RCC.APBCLKDivider"|"RCC.APBFreq_Value"|"RCC.APBTimFreq_Value"|"RCC.HSISYSCLKDivider"|"RCC.HSIKERCLKDivider"|"RCC.SysclkDivider"|"RCC.FCLKCortexFreq_Value") || part.driver == "h743"
        && matches!(
            k,
            "RCC.APB3Freq_Value"
                | "RCC.APB4Freq_Value"
                | "RCC.CpuClockFreq_Value"
                | "RCC.D1CPREFreq_Value"
                | "RCC.AXIClockFreq_Value"
                | "RCC.AHB12Freq_Value"
                | "RCC.AHB4Freq_Value"
                | "RCC.HCLK3ClockFreq_Value"
        )
        || selectors::known(part, k)
        || matches!(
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
                | "RCC.HSEPredivValue"
                | "RCC.PREDIV1"
                | "RCC.PLLXTPRE"
                | "RCC.PLLMUL"
                | "RCC.PLLMul"
                | "RCC.PLLM1"
                | "RCC.PLLN1"
                | "RCC.PLLP1"
                | "RCC.PLLFRACN1"
                | "RCC.RVoltage"
                | "RCC.VCOInputFreq_Value"
                | "RCC.VCOInput1Freq_Value"
                | "RCC.VCOOutputFreq_Value"
                | "RCC.VCO1OutputFreq_Value"
                | "RCC.PLLCLKFreq_Value"
                | "RCC.PLLQCLKFreq_Value"
                | "RCC.PLL1QFreq_Value"
                | "RCC.D1PPRE"
                | "RCC.D3PPRE"
        )
}

struct Input<'a>(&'a BTreeMap<String, String>, &'a Board, Wiring);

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

    fn plan(
        &self,
        part: &Chip,
        hw: &mut Hardware,
        source: &str,
        notes: &mut Vec<String>,
        raw: &super::Fields,
    ) -> Result<()> {
        let (source, pll) = match source {
            "HSI" | "RCC_SYSCLKSOURCE_HSI" => (Source::Hsi, None),
            "CSI" | "RCC_SYSCLKSOURCE_CSI" => (Source::Csi, None),
            "HSE" | "RCC_SYSCLKSOURCE_HSE" => (Source::Hse, None),
            "PLLCLK" | "RCC_SYSCLKSOURCE_PLLCLK" | "RCC_SYSCLKSOURCE_PLL1" => {
                let (source, factors) = self.factors(part, notes)?;
                (source, Some(factors))
            }
            _ => return Err(format!("unsupported system source {source}")),
        };
        let external = matches!(source, Source::Hse | Source::PllHse);
        let hse_hz = if external {
            Some(
                self.hse_hz()?
                    .ok_or("missing external oscillator frequency. Confirm --hse-hz")?,
            )
        } else {
            None
        };
        let bypass = external && self.osc(false)?;
        if external {
            notes.push(format!(
                "check HSE {} at {} Hz against the board",
                if bypass { "bypass" } else { "crystal" },
                hse_hz.unwrap()
            ));
        }
        if pll.is_none() && self.1.pll_source.is_some() {
            return Err("unused --pll-source with direct SYSCLK".into());
        }
        let sys_div=self.number(&["RCC.D1CPRE","RCC.SYSCLKDivider","RCC.SysclkDivider"],&["RCC_SYSCLK_DIV","RCC_SYSCLKDIVIDER_DIV"])?;
        let hsi_div=self.number(&["RCC.HSIDiv","RCC.HSISYSCLKDivider"],&["RCC_HSI_DIV","RCC_PLLSAIDIVR_"])?;
        if part.driver!="c071" && sys_div.unwrap_or(1)!=1
            || !(part.compact_stm32() && source==Source::Hsi) && hsi_div.unwrap_or(1)!=1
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
                &["RCC.APB1CLKDivider", "RCC.D2PPRE1","RCC.APBCLKDivider"],
                &["RCC_HCLK_DIV", "RCC_APB1_DIV","RCC_APB_DIV"],
            )?
            .unwrap_or(1);
        let apb2_div = self
            .number(
                &["RCC.APB2CLKDivider", "RCC.D2PPRE2"],
                &["RCC_HCLK_DIV", "RCC_APB2_DIV"],
            )?
            .unwrap_or(if part.compact_stm32(){apb1_div}else{1});
        if part.driver == "h743" {
            for k in [
                "RCC.APB3CLKDivider",
                "RCC.APB4CLKDivider",
                "RCC.D1PPRE",
                "RCC.D3PPRE",
            ] {
                if self
                    .number(&[k], &["RCC_HCLK_DIV"])?
                    .is_some_and(|d| d != apb1_div)
                {
                    return Err(format!("{k} must match APB1 in this adapter"));
                }
            }
        }
        let ws = self.number(&["RCC.FlashLatency", "FLASH.Latency"], &["FLASH_LATENCY_"])?;
        let mut options = self.options(part, source, pll, notes)?;
        if part.compact_stm32(){
            if source==Source::Hsi {
                options.hsi_div=hsi_div.or_else(||(part.driver!="g071").then_some(4));
            }
            if part.driver=="c071" {options.sys_div=sys_div;}
            options.hsiker_div=self.number(&["RCC.HSIKERCLKDivider"],&["RCC_HSIKER_DIV"])?;
        }
        let hsi=profile(part.clock_key()).ok_or("missing clock profile")?.oscillators["HSI"];
        for d in hw.devices.iter().filter(|d| d.scan()) {
            if let Some((_, value)) = raw.get(&format!("{}.ClockPrescaler", d.name)) {
                if part.compact_stm32() {
                    if value.starts_with("ADC_CLOCK_ASYNC_DIV") {
                        options.kernels.entry("ADC".into()).or_insert_with(||"SYSCLK".into());
                    } else if options.kernels.remove("ADC").is_some() {
                        notes.push("ADC synchronous CKMODE bypasses the asynchronous RCC selection".into());
                    }
                }
                let div = value
                    .strip_prefix("ADC_CLOCK_SYNC_PCLK_DIV")
                    .or_else(|| value.strip_prefix("ADC_CLOCK_ASYNC_DIV"))
                    .and_then(|n| n.parse::<u32>().ok())
                    .ok_or("invalid ADC prescaler")?;
                if options.adc_div.replace(div).is_some_and(|v| v != div) {
                    return Err("conflicting ADC dividers in a shared clock plan".into());
                }
            }
        }
        let sys = match (source, pll) {
            (Source::Hsi, None) => hsi.checked_div(options.hsi_div.unwrap_or(1)).ok_or("zero HSI divisor")?,
            (Source::Csi, None) => profile(part.clock_key())
                .and_then(|p| p.oscillators.get("CSI").copied())
                .ok_or("missing CSI")?,
            (Source::Hse, None) => hse_hz.ok_or("missing HSE")?,
            (_, Some(factors)) => {
                let p = profile(part.clock_key()).ok_or("missing clock profile")?;
                let input = if source == Source::PllCsi {
                    *p.oscillators.get("CSI").ok_or("missing CSI")?
                } else {
                    hse_hz.unwrap_or(part.clock_hz)
                };
                p.pll(part.driver, source, input, factors)
                    .map_err(|e| e.to_string())?
                    .1
            }
            _ => return Err("missing PLL settings".into()),
        };
        let sys=sys.checked_div(options.sys_div.unwrap_or(1)).ok_or("zero SYS divisor")?;
        let (voltage_scale, bound, step) = self.power(part, sys, &options, notes)?;
        let flash_wait_states = ws
            .unwrap_or(u32::from(bound))
            .try_into()
            .map_err(|_| "invalid FLASH latency")?;
        hw.clock = Some(Clock {
            options,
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
        if part.driver == "h743" {
            self.check(&["RCC.APB3Freq_Value", "RCC.APB4Freq_Value"], rates.apb1_hz)?;
            self.check(
                &["RCC.CpuClockFreq_Value", "RCC.D1CPREFreq_Value"],
                rates.cpu_hz,
            )?;
            self.check(
                &[
                    "RCC.AXIClockFreq_Value",
                    "RCC.AHB12Freq_Value",
                    "RCC.AHB4Freq_Value",
                    "RCC.HCLK3ClockFreq_Value",
                ],
                rates.ahb_hz,
            )?;
        }
        self.check(&["RCC.APB1TimFreq_Value"], rates.tim_apb1_hz)?;
        self.check(&["RCC.APB2TimFreq_Value"], rates.tim_apb2_hz)?;
        if matches!(source, Source::Hsi | Source::PllHsi) {
            self.check(&["RCC.HSI_VALUE"], hsi)?;
        }
        if part.compact_stm32(){
            self.check(&["RCC.APBFreq_Value"],rates.apb1_hz)?;
            self.check(&["RCC.APBTimFreq_Value"],rates.tim_apb1_hz)?;
            self.check(&["RCC.FCLKCortexFreq_Value"],rates.cpu_hz)?;
        }
        if let Some(rate) = rates.domains.get("PLL1Q") {
            self.check(&["RCC.PLLQCLKFreq_Value", "RCC.PLL1QFreq_Value"], *rate)?;
        }
        if ws.is_none() {
            let flash = if matches!(part.driver,"f103"|"c031"|"c071") {
                rates.sys_hz
            } else {
                rates.ahb_hz
            };
            let n = flash.max(part.clock_hz).div_ceil(step) - 1;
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

pub(super) fn classify(import: &mut Import, part: &Chip, raw: &super::Fields) {
    let board = import.clock_review.board.clone();
    let fields = Input(&import.requested_clocks, &board, Wiring::new(raw, part));
    let mut proposal = import.hardware.clone();
    let review = &mut import.clock_review;
    let result = match fields.value(&["RCC.SYSCLKSource", "RCC.SYSCLKSourceVirtual"]) {
        Ok(None) if part.compact_stm32() && fields.0.contains_key("RCC.HSI_VALUE")
            && (fields.0.contains_key("RCC.SYSCLKFreq_VALUE")||fields.0.contains_key("RCC.SYSCLKFreq_Value"))
            && !fields.2.hse_in && !fields.0.contains_key("RCC.PLLSource") && !fields.0.contains_key("RCC.HSEState")=>{
            review.assumptions.push("Cube omitted SYSCLKSource. Propose direct HSI with matching RCC rates. Confirm against the board.".into());
            fields.plan(part,&mut proposal,"HSI",&mut review.assumptions,raw)
        }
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
        Ok(Some(source)) => fields.plan(part, &mut proposal, source, &mut review.assumptions, raw),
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

#[cfg(test)]
mod tests;

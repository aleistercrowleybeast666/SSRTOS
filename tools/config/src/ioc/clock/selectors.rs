//! Translate selected kernel clocks by group, accounting for Cube HAL
//! aliases. Unknown groups and unsupported mux codes never become defaults.
use super::*;
use crate::clock::{selectors, AuxPll};

fn group(part: &Chip, key: &str) -> Option<String> {
    let k = key.strip_prefix("RCC.")?.to_ascii_uppercase();
    let name = [
        "CLOCKSELECTION",
        "CLKSELECTION",
        "CLKSOURCE",
        "CLOCKSOURCE",
        "CLKSRC",
        "CLKSEL",
    ]
    .iter()
    .find_map(|label| k.strip_suffix(label))?;
    let name = match name {
        "QSPI" => "QUADSPI",
        "QUADSPI1" if part.driver=="g474" => "QUADSPI",
        "CLKP" | "CKPER" => "PER",
        "RTC" => return Some("RTC".into()),
        "USB" | "SDIO" if part.driver == "f407" => return Some(name.into()),
        n => n,
    };
    selectors(part.driver)?
        .iter()
        .find(|(n, field)| n.as_str() == name || field.instances.iter().any(|a| a == name))
        .map(|(n, _)| n.clone())
}
pub(super) fn known(part: &Chip, k: &str) -> bool {
    if group(part, k).is_some() {
        return true;
    }
    let Some(k) = k.strip_prefix("RCC.") else {
        return false;
    };
    matches!(
        k,
        "LSIState"
            | "LSEState"
            | "LSE"
            | "LSE_VALUE"
            | "LSEFreq_Value"
            | "HSI48State"
            | "HSIUSB48State"
            | "HSIUSB48_VALUE"
            | "CSIState"
            | "HSI48_VALUE"
            | "CSI_VALUE"
            | "ADCPresc"
            | "ADCPrescaler"
            | "ADCClockDivider"
            | "PLLQ"
            | "PLLQ_VALUE"
            | "PLL1Q"
            | "PLLQ1"
            | "PLLR1"
            | "PLL1R"
    ) || ["PLL2", "PLL3", "PLLI2S"].iter().any(|p| {
        k.strip_prefix(p)
            .is_some_and(|field| matches!(field, "M" | "N" | "P" | "Q" | "R" | "FRACN" | "Source"))
    }) || matches!(
        k,
        "PLLM2"
            | "PLLN2"
            | "PLLP2"
            | "PLLQ2"
            | "PLLR2"
            | "PLLM3"
            | "PLLN3"
            | "PLLP3"
            | "PLLQ3"
            | "PLLR3"
    )
}
fn kernel(part: &Chip, group: &str, raw: &str) -> Result<String> {
    let driver = part.driver;
    let alias = match group {
        "PER" => "CLKP",
        "QUADSPI" => "QSPI",
        n => n,
    };
    let src = if raw.starts_with("RCC_") {
        [alias, group]
            .iter()
            .find_map(|a| {
                raw.strip_prefix(&format!("RCC_{a}CLKSOURCE_"))
                    .or_else(|| raw.strip_prefix(&format!("RCC_{a}SOURCE_")))
            })
            .ok_or_else(|| format!("invalid {group} clock selection {raw}"))?
    } else {
        raw
    };
    let src = match (driver, group, src) {
        ("c031"|"c071"|"g071",_,"PCLK")=>"PCLK1",
        ("h743", _, "D1HCLK") => "HCLK",
        ("h743", _, "D2PCLK1") => "PCLK1",
        ("h743", _, "D2PCLK2") => "PCLK2",
        ("h743", _, "D3PCLK1") => "PCLK4",
        ("h743", _, "CLKP" | "CKPER") => "PER",
        ("c071","USB","HSI48"|"HSIUSB48")=>"HSIUSB48",
        ("f103", "USB", "PLL_DIV1_5") => "PLL1_1P5",
        ("f103", "USB", "PLL") => "PLL1",
        ("f407", "I2S", "PLLI2S") => "I2SR",
        ("g071", "ADC", "PLL" | "PLLADC" | "PLLP") => "PLL1P",
        ("g474", "ADC12" | "ADC345", "PLL" | "PLLP") => "PLL1P",
        (_, _, "PLL" | "PLLQ") => "PLL1Q",
        (_, _, n) => n,
    };
    if matches!(src, "PLL2" | "PLL3") {
        let field = selectors(driver)
            .and_then(|mux| mux.get(group))
            .ok_or_else(|| format!("unknown {group} selector"))?;
        let mut candidates = field.sources.iter().filter(|s| s.starts_with(src));
        if let (Some(one), None) = (candidates.next(), candidates.next()) {
            return Ok(one.clone());
        }
        return Err(format!("no unique {src} output can supply {group}"));
    }
    if src.is_empty() {
        return Err(format!("empty {group} clock"));
    }
    Ok(src.to_owned())
}

impl Input<'_> {
    fn output(&self, group: &str, key: &str) -> Result<Option<u32>> {
        let n = group.strip_prefix("PLL").unwrap_or("");
        let mut names = vec![format!("RCC.{group}{key}")];
        if n == "1" {
            names.push(format!("RCC.PLL{key}"));
            names.push(format!("RCC.PLL{key}_VALUE"));
        }
        if matches!(n, "1" | "2" | "3") {
            names.push(format!("RCC.PLL{key}{n}"))
        }
        let keys = names.iter().map(String::as_str).collect::<Vec<_>>();
        self.number(
            &keys,
            &[
                &format!("RCC_PLL{key}_DIV"),
                &format!("RCC.{group}{key}_DIV"),
            ],
        )
    }
    fn aux(&self, group: &str, main: Option<Pll>, src: Source) -> Result<AuxPll> {
        let i2s = group == "PLLI2S";
        if self.output(group, "FRACN")?.is_some_and(|v| v != 0) {
            return Err(format!("fractional {group} not supported"));
        }
        if let Some(choice) = self.value(&[&format!("RCC.{group}Source")])? {
            let expected = src.name().strip_prefix("PLL_").unwrap_or(src.name());
            if choice.strip_prefix("RCC_PLLSOURCE_").unwrap_or(choice) != expected {
                return Err(format!("{group} does not share the configured PLL input"));
            }
        }
        let m = self
            .output(group, "M")?
            .or(if i2s { main.map(|f| f.m) } else { None })
            .ok_or_else(|| format!("missing {group}M"))?;
        Ok(AuxPll {
            m,
            n: self
                .output(group, "N")?
                .ok_or_else(|| format!("missing {group}N"))?,
            p: self.output(group, "P")?,
            q: self.output(group, "Q")?,
            r: self.output(group, "R")?,
        })
    }

    pub(super) fn options(
        &self,
        part: &Chip,
        source: Source,
        pll: Option<Pll>,
        notes: &mut Vec<String>,
    ) -> Result<Options> {
        let mut o = Options {
            vdd_min_mv: self.1.vdd_min_mv,
            confirm_ldo: self.1.confirm_ldo,
            ..Options::default()
        };
        let p = crate::clock::profile(part.clock_key()).ok_or("clock profile missing")?;
        for (key, raw) in self.0 {
            if let Some(name) = group(part, key) {
                let clock = kernel(part, &name, raw)?;
                if o.kernels
                    .insert(name.clone(), clock.clone())
                    .is_some_and(|v| v != clock)
                {
                    return Err(format!("conflicting {name} selections"));
                }
            }
        }
        let used = |s: &str| o.kernels.values().any(|n| n == s);
        if used("HSE") && !matches!(source, Source::Hse | Source::PllHse) {
            o.aux_hse_hz = Some(self.hse_hz()?.ok_or("confirm auxiliary --hse-hz")?);
            o.aux_bypass = self.osc(false)?;
        }
        if used("LSE")
            || self.1.lse_hz.is_some()
            || matches!(
                self.value(&["RCC.LSEState", "RCC.LSE"])?,
                Some("RCC_LSE_ON" | "RCC_LSE_BYPASS" | "Oscillator" | "Bypass" | "ON" | "BYPASS")
            )
        {
            let hz = self.number(&["RCC.LSE_VALUE", "RCC.LSEFreq_Value"], &[])?;
            o.lse_hz = Some(agree("LSE frequency", hz, self.1.lse_hz)?.ok_or("confirm --lse-hz")?);
            o.lse_bypass = self.osc(true)?;
        }
        for name in ["LSI", "CSI", "HSI48","HSIUSB48"] {
            let osc=if part.driver=="c071"&&name=="HSI48" {"HSIUSB48"} else {name};
            if name!=osc && !self.0.contains_key("RCC.HSI48State"){continue;}
            let key = format!("RCC.{name}State");
            let state = self
                .0
                .get(&key)
                .map(|s| s.strip_prefix(&format!("RCC_{name}_")).unwrap_or(s));
            if state.is_some_and(|v| !matches!(v, "ON" | "OFF")) {
                return Err(format!("unsupported {key}"));
            }
            let active =
                used(osc) || osc == "CSI" && matches!(source, Source::Csi | Source::PllCsi);
            if state == Some("OFF") && active {
                return Err(format!("disabled {osc} selected"));
            }
            if state == Some("ON") || active {
                self.check(
                    &[&format!("RCC.{name}_VALUE")],
                    *p.oscillators
                        .get(osc)
                        .ok_or_else(|| format!("no {osc} on this part"))?,
                )?;
                if !o.enable.iter().any(|v|v==osc){o.enable.push(osc.into());}
            }
        }
        if pll.is_some() {
            let extras: &[&str] = match part.driver {
                "f407" => &["Q"],
                "g474" | "g071" => &["P", "Q"],
                "h743" => &["Q", "R"],
                _ => &[],
            };
            for key in extras {
                if let Some(div) = self.output("PLL1", key)? {
                    o.outputs.insert(format!("PLL1{key}"), div);
                }
            }
        }
        for group in ["PLL2", "PLL3", "PLLI2S"] {
            let name = if group == "PLLI2S" { "I2S" } else { group };
            if o.kernels.values().any(|s| s.starts_with(name)) {
                let params = self.aux(group, pll, source)?;
                match group {
                    "PLL2" => o.pll2 = Some(params),
                    "PLL3" => o.pll3 = Some(params),
                    _ => o.i2s = Some(params),
                }
            } else if self
                .0
                .keys()
                .any(|k| k.starts_with(&format!("RCC.{group}")))
            {
                notes.push(format!(
                    "{group} fields with no selected consumer retained for review only"
                ));
            }
        }
        o.adc_div = self.number(
            &["RCC.ADCPresc", "RCC.ADCPrescaler", "RCC.ADCClockDivider"],
            &[
                "RCC_ADCPCLK2_DIV",
                "RCC_ADCPRESCALER_DIV",
                "ADC_CLOCK_SYNC_PCLK_DIV",
            ],
        )?;
        Ok(o)
    }
}

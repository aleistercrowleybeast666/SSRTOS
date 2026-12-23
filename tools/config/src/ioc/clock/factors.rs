//! Reconstruct only a unique solution. A missing factor is never given
//! a nominal CubeMX default just because it is common on the same family.
use super::*;
use crate::clock::profile;

impl Input<'_> {
    fn pll_source(&self) -> Result<Option<Source>> {
        let declared =
            match self.value(&["RCC.PLLSource", "RCC.PLLSourceVirtual", "RCC.PLL1Source"])? {
                Some("RCC_PLLSOURCE_HSI" | "RCC_PLLSOURCE_HSI_DIV2" | "HSI") => {
                    Some(Source::PllHsi)
                }
                Some("RCC_PLLSOURCE_HSE" | "HSE") => Some(Source::PllHse),
                Some("RCC_PLLSOURCE_CSI" | "CSI") => Some(Source::PllCsi),
                None => None,
                _ => return Err("unsupported PLL input source".into()),
            };
        let supplied = match self.1.pll_source.as_deref() {
            None => None,
            Some("HSI") => Some(Source::PllHsi),
            Some("HSE") => Some(Source::PllHse),
            Some("CSI") => Some(Source::PllCsi),
            _ => return Err("choose HSI, HSE or CSI for --pll-source".into()),
        };
        agree("PLL input", declared, supplied)
    }

    pub(super) fn factors(&self, part: &Chip, notes: &mut Vec<String>) -> Result<(Source, Pll)> {
        let src = self.pll_source()?;
        let f1 = part.driver == "f103";
        let m = if f1 {
            self.number(
                &["RCC.HSEPredivValue", "RCC.PREDIV1", "RCC.PLLXTPRE"],
                &[
                    "RCC_HSE_PREDIV_DIV",
                    "RCC_HSE_PREDIV",
                    "RCC_PREDIV1_DIV",
                    "RCC_CFGR_PLLXTPRE_HSE_DIV",
                ],
            )?
        } else {
            self.number(
                &["RCC.PLLM", "RCC.PLL1M", "RCC.PLLM_VALUE", "RCC.PLLM1"],
                &["RCC_PLLM_DIV"],
            )?
        };
        let n = if f1 {
            self.number(&["RCC.PLLMUL", "RCC.PLLMul"], &["RCC_PLL_MUL"])?
        } else {
            self.number(
                &["RCC.PLLN", "RCC.PLL1N", "RCC.PLLN_VALUE", "RCC.PLLN1"],
                &[],
            )?
        };
        let div = match part.driver {
            "g474" | "g071" => self.number(&["RCC.PLLR", "RCC.PLLR_VALUE"], &["RCC_PLLR_DIV"])?,
            "f103" => Some(1),
            _ => self.number(
                &["RCC.PLLP", "RCC.PLL1P", "RCC.PLLP_VALUE", "RCC.PLLP1"],
                &["RCC_PLLP_DIV"],
            )?,
        };
        if self
            .number(&["RCC.PLLFRACN", "RCC.PLL1FRACN", "RCC.PLLFRACN1"], &[])?
            .unwrap_or(0)
            != 0
        {
            return Err("fractional PLL not supported".into());
        }
        let target = self.number(
            &[
                "RCC.SYSCLKFreq_Value",
                "RCC.SYSCLKFreq_VALUE",
                "RCC.PLLCLKFreq_Value",
            ],
            &[],
        )?;
        let ref_hz = self.number(&["RCC.VCOInputFreq_Value", "RCC.VCOInput1Freq_Value"], &[])?;
        let vco_hz = self.number(
            &["RCC.VCOOutputFreq_Value", "RCC.VCO1OutputFreq_Value"],
            &[],
        )?;
        let hse = self.hse_hz()?;
        if src == Some(Source::PllHse) && hse.is_none() {
            return Err("missing external oscillator frequency. Confirm --hse-hz".into());
        }
        let p = profile(part.clock_key()).ok_or("no PLL profile")?;
        let divisors = if part.driver == "h743" {
            (2..=128).step_by(2).collect::<Vec<_>>()
        } else {
            p.divisors.clone()
        };
        let mut found = None;
        for (source, input) in [
            (Source::PllHsi, Some(part.clock_hz)),
            (Source::PllHse, hse),
            (Source::PllCsi, p.oscillators.get("CSI").copied()),
        ] {
            let Some(input) = input else { continue };
            if src.is_some_and(|s| s != source) {
                continue;
            }
            if source == Source::PllHse && src.is_some() {
                self.osc(false)?;
            }
            for pre in p.m[0]..=p.m[1] {
                if m.is_some_and(|k| k != pre)
                    || ref_hz.is_some_and(|v| v.checked_mul(pre) != Some(input))
                {
                    continue;
                }
                for &out in &divisors {
                    if div.is_some_and(|k| k != out) {
                        continue;
                    }
                    let mul = if let Some(n) = n {
                        n
                    } else {
                        let need = vco_hz
                            .or_else(|| target.and_then(|hz| hz.checked_mul(out)))
                            .ok_or("cannot infer missing PLL multiplier without a target")?;
                        let numerator = u64::from(need) * u64::from(pre);
                        if input == 0 || !numerator.is_multiple_of(u64::from(input)) {
                            continue;
                        }
                        let Ok(k) = u32::try_from(numerator / u64::from(input)) else {
                            continue;
                        };
                        k
                    };
                    let pll = Pll {
                        m: pre,
                        n: mul,
                        div: out,
                    };
                    let Ok((vco, hz)) = p.pll(part.driver, source, input, pll) else {
                        continue;
                    };
                    if target.is_some_and(|n| n != hz) || vco_hz.is_some_and(|v| v != vco) {
                        continue;
                    }
                    if found.is_some() {
                        return Err(
                            "PLL is ambiguous. Confirm --pll-source or supply the missing factors"
                                .into(),
                        );
                    }
                    found = Some((source, pll));
                }
            }
        }
        let (source, v) = found
            .ok_or("no PLL factors match the selected MCU, declared frequencies and sources")?;
        if src.is_none() || m.is_none() || n.is_none() || div.is_none() {
            // A SYSCLK that can only match an absent external frequency is
            // not a board fact. Require explicit input on possible external use.
            if src.is_none() && hse.is_none() && self.2.hse_in {
                return Err("confirm --pll-source or supply the external frequency".into());
            }
            notes.push(format!("unique PLL from declared inputs and rates: {} M={} N={} DIV={}. Confirm missing CubeMX fields",source.name(),v.m,v.n,v.div));
        }
        Ok((source, v))
    }
}

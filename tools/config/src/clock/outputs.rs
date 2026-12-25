//! Clock sources and PLL outputs. Frequencies are validated independently of
//! a consumer. No intermediate division is rounded down to obtain a match.
use super::*;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct AuxPll {
    pub m: u32,
    pub n: u32,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub p: Option<u32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub q: Option<u32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub r: Option<u32>,
}
impl AuxPll {
    pub(super) fn taps(&self) -> [(&'static str, Option<u32>); 3] {
        [("P", self.p), ("Q", self.q), ("R", self.r)]
    }
    fn rates(&self, driver: &str, group: &str, x: &Clock, r: &mut Rates) -> Result<()> {
        let i2s = group == "I2S";
        if (i2s
            && (!matches!(driver, "f407" | "f401" | "f411")
                || self.p.is_some()
                || self.q.is_some()
                || x.pll.is_none_or(|p| driver != "f411" && p.m != self.m)))
            || (!i2s && driver != "h743")
            || self.taps().iter().all(|(_, div)| div.is_none())
        {
            return Err(issue("options","H743 secondary PLLs need outputs. F4 PLLI2S needs R and the main PLL source. Only F411 has an independent M divider"));
        }
        let s = profile(driver).ok_or_else(|| issue("source", "no clock profile"))?;
        let input = u64::from(r.input_hz);
        let m = u64::from(self.m);
        let n = u64::from(self.n);
        let ok = |[lo, hi]: [u32; 2], hz| (u64::from(lo) * m..=u64::from(hi) * m).contains(&hz);
        if !profile::contains(s.m, self.m)
            || !profile::contains(s.n, self.n)
            || !ok(s.input, input)
            || !ok(s.vco, input * n)
            || !(input * n).is_multiple_of(m)
        {
            return Err(issue(
                "options",
                "auxiliary PLL input or VCO outside installed bounds",
            ));
        }
        let vco = (input * n / m) as u32;
        r.domains.insert(format!("{group}_VCO"), vco);
        let max = if i2s {
            192_000_000
        } else if x.voltage_scale == 1 {
            400_000_000
        } else {
            200_000_000
        };
        for (letter, d) in self.taps() {
            let Some(d) = d else { continue };
            if !(if i2s {
                (2..=7).contains(&d)
            } else {
                (1..=128).contains(&d)
            }) {
                return Err(issue("options", "invalid auxiliary PLL divisor"));
            }
            let hz = divide(vco, d, "options")?;
            if hz > max {
                return Err(issue(
                    "options",
                    "auxiliary PLL output exceeds power profile",
                ));
            }
            r.domains.insert(format!("{group}{letter}"), hz);
        }
        Ok(())
    }
}

pub(super) fn legal_output(
    driver: &str,
    name: &str,
    div: u32,
    hz: u32,
    x: &Clock,
    r: &Rates,
) -> bool {
    match (driver, name) {
        ("g071","PLL1Q")=>(2..=8).contains(&div)&&(12_000_000..=128_000_000).contains(&hz),
        ("g071","PLL1P")=>(2..=32).contains(&div)&&(3_090_000..=122_000_000).contains(&hz),
        ("f407", "PLL1Q") => (2..=15).contains(&div) && hz <= 75_000_000,
        ("g474", "PLL1P" | "PLL1Q") => {
            let p = name == "PLL1P";
            let guard = if p {
                (2..=31).contains(&div)
            } else {
                matches!(div, 2 | 4 | 6 | 8) && hz >= 8_000_000
            };
            guard
                && hz
                    <= if r.operating_point == Some("range1_boost") {
                        170_000_000
                    } else {
                        150_000_000
                    }
        }
        ("h743", "PLL1Q" | "PLL1R") => {
            (1..=128).contains(&div)
                && hz
                    <= if x.voltage_scale == 1 {
                        400_000_000
                    } else {
                        200_000_000
                    }
        }
        _ => false,
    }
}
fn extra(c: &Chip<'_>, h: &Hardware, x: &Clock, r: &mut Rates) -> Result<()> {
    let o = &x.options;
    let spec =
        profile(c.clock_key()).ok_or_else(|| issue("source", "no installed clock adapter"))?;
    if c.compact_stm32() && (x.hse_hz.is_some()||o.aux_hse_hz.is_some()) && c.small_package()
        && (c.driver=="g071"||o.lse_hz.is_some()){
        return Err(issue("hse_hz","small packages have no PF0/PF1. Only C0 can use PC14/PC15 for HSE with LSE disabled"));
    }
    if o.aux_bypass && o.aux_hse_hz.is_none() {
        return Err(issue("options.aux_bypass", "provide aux_hse_hz"));
    }
    if let Some(hz) = o.aux_hse_hz {
        if x.hse_hz.is_some()
            || !profile::contains(
                if o.aux_bypass {
                    spec.bypass
                } else {
                    spec.crystal
                },
                hz,
            )
            || spec.pads.iter().any(|p| h.pins.contains_key(p))
        {
            return Err(issue(
                "options.aux_hse_hz",
                "HSE already selected, frequency invalid or pins in use",
            ));
        }
        r.domains.insert("HSE".to_string(), hz);
    }
    if let Some(hz) = o.lse_hz {
        if hz != 32768 || h.pins.contains_key("PC14") || h.pins.contains_key("PC15") {
            return Err(issue(
                "options.lse_hz",
                "this adapter requires 32768 Hz and free PC14/PC15",
            ));
        }
        r.domains.insert("LSE".to_string(), hz);
    } else if o.lse_bypass {
        return Err(issue("options.lse_bypass", "provide lse_hz"));
    }
    for source in &o.enable {
        if !matches!(source.as_str(), "LSI" | "CSI" | "HSI48" | "HSIUSB48") {
            return Err(issue(
                "options.enable",
                "choose LSI, CSI, HSI48 or HSIUSB48. For LSE provide lse_hz",
            ));
        }
        let hz = spec
            .oscillators
            .get(source)
            .ok_or_else(|| issue("options.enable", "oscillator not available on this part"))?;
        r.domains.insert(source.clone(), *hz);
    }
    Ok(())
}
pub(super) fn synthesize(c: &Chip<'_>, h: &Hardware, x: &Clock, r: &mut Rates) -> Result<()> {
    for (key, value) in [
        ("SYSCLK", r.sys_hz),
        ("HSI", profile(c.clock_key()).map_or(c.clock_hz,|s|s.oscillators["HSI"])),
        ("HCLK", r.ahb_hz),
        ("PCLK1", r.apb1_hz),
        ("PCLK2", r.apb2_hz),
    ] {
        r.domains.insert(key.into(), value);
    }
    if matches!(c.driver,"c031"|"c071"){
        let kernel=divide(48_000_000,x.options.hsiker_div.unwrap_or(1),"options.hsiker_div")?;
        r.domains.insert("HSIKER".into(),kernel);
    }
    if c.driver == "h743" {
        r.domains.insert("PCLK3".into(), r.apb1_hz);
        r.domains.insert("PCLK4".into(), r.apb1_hz);
    }
    if x.source.external() {
        r.domains.insert("HSE".into(), r.input_hz);
    }
    if matches!(x.source, Source::Csi | Source::PllCsi) {
        r.domains.insert("CSI".into(), r.input_hz);
    }
    extra(c, h, x, r)?;
    if h.devices
        .iter()
        .any(|d| d.name == "IWDG" && d.settings.get("init") == Some(&1))
    {
        let hz = profile(c.clock_key())
            .ok_or_else(|| issue("source", "no LSI clock"))?
            .oscillators["LSI"];
        r.domains.insert("LSI".into(), hz);
    }
    if let Some(vco) = r.pll_vco_hz {
        let main = match c.driver {
            "g474" | "g071" => "PLL1R",
            "f103" => "PLL1",
            _ => "PLL1P",
        };
        r.domains.insert(main.into(), r.sys_hz);
        if c.driver == "f103" && r.sys_hz.is_multiple_of(3) {
            r.domains.insert("PLL1_1P5".into(), r.sys_hz / 3 * 2);
        }
        r.domains.insert("PLL1_VCO".into(), vco);
    }
    let o = &x.options;
    for (name, &d) in &o.outputs {
        let vco = r
            .pll_vco_hz
            .ok_or_else(|| issue("options.outputs", "no main PLL in use"))?;
        let hz = divide(vco, d, "options.outputs")?;
        if !legal_output(c.driver, name, d, hz, x, r) {
            return Err(issue(
                "options.outputs",
                "unavailable PLL output, illegal division or frequency",
            ));
        }
        r.domains.insert(name.clone(), hz);
    }
    for (group, opt) in [("PLL2", &o.pll2), ("PLL3", &o.pll3), ("I2S", &o.i2s)] {
        if let Some(pll) = opt {
            pll.rates(c.clock_key(), group, x, r)?
        }
    }
    Ok(())
}

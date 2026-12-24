//! Deterministic integer solver. The same validator checks automatic and manual trees.
use super::*;
mod peripherals;
const AHB: [u32; 9] = [1, 2, 4, 8, 16, 64, 128, 256, 512];
const APB: [u32; 5] = [1, 2, 4, 8, 16];

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Request {
    pub cpu_hz: u32,
    pub source: Source,
    pub hse_hz: Option<u32>,
    #[serde(default)]
    pub bypass: bool,
    #[serde(default)]
    pub options: Options,
    pub ahb_hz: Option<u32>,
    pub apb1_hz: Option<u32>,
    pub apb2_hz: Option<u32>,
    #[serde(default)]
    pub peripheral_hz: BTreeMap<String, u32>,
}
#[derive(Debug, Clone, Serialize)]
pub struct Solution {
    pub cpu_hz: u32,
    pub clock: Clock,
    pub rates: Rates,
    pub initialization: Plan,
}

pub fn check(c: &Chip<'_>, x: Clock) -> Result<Solution> {
    let mut hw = c.reference("Clock");
    hw.clock = Some(x.clone());
    crate::platform::validate(&hw, c)?;
    let rates = hw.clock_rates(c)?;
    let initialization = plan::make(c, Some(&x), &rates)?;
    Ok(Solution {
        cpu_hz: rates.cpu_hz,
        clock: x,
        rates,
        initialization,
    })
}

fn fits(rate: u32, div: u32, max: u32, need: Option<u32>) -> bool {
    rate.is_multiple_of(div) && rate / div <= max && need.is_none_or(|n| rate / div == n)
}
impl Request {
    fn choose(&self, c: &Chip<'_>, sys: u32, ahb: u32) -> Result<Option<Clock>> {
        let p = self.options.point(c.clock_key(), sys)?;
        if !fits(sys, ahb, p.ahb, self.ahb_hz) {
            return Ok(None);
        }
        let hclk = sys / ahb;
        let apb = |i: usize, n: Option<u32>| APB.into_iter().find(|d| fits(hclk, *d, p.apb[i], n));
        let (Some(apb1_div), Some(apb2_div)) = (apb(0, self.apb1_hz.or(self.apb2_hz.filter(|_| c.compact_stm32()))), apb(1, self.apb2_hz.or(self.apb1_hz.filter(|_| c.compact_stm32())))) else {
            return Ok(None);
        };
        let flash = if matches!(c.driver,"f103"|"c031"|"c071") { sys } else { hclk };
        let flash_wait_states = (flash.max(c.clock_hz).div_ceil(p.flash_step) - 1) as u8;
        Ok(Some(Clock {
            source: self.source,
            hse_hz: self.hse_hz,
            bypass: self.bypass,
            pll: self
                .source
                .multiplied()
                .then_some(Pll { m: 1, n: 1, div: 1 }),
            ahb_div: ahb,
            apb1_div,
            apb2_div,
            voltage_scale: p.scale,
            flash_wait_states,
            options: self.options.clone(),
        }))
    }
    pub fn solve(&self, c: &Chip<'_>) -> Result<Solution> {
        let spec =
            profile(c.clock_key()).ok_or_else(|| issue("source", "no installed clock profile"))?;
        if self.cpu_hz == 0 {
            return Err(issue("cpu_hz", "positive CPU target required"));
        }
        self.options.point(c.clock_key(), self.cpu_hz)?;
        let mut diagnostic = None;
        let mut remaining = 8192usize;
        for ahb in AHB {
            let Some(sys) = self
                .cpu_hz
                .checked_mul(if c.driver == "h743" { 1 } else { ahb })
            else {
                continue;
            };
            let Ok(Some(mut x)) = self.choose(c, sys, ahb) else {
                continue;
            };
            if c.compact_stm32() && !self.source.multiplied() {
                let base=x.input(&c.reference("Clock"),c)?;
                let hd = if self.options.hsi_div.is_none() && self.source == Source::Hsi {7} else {0};
                let last = if c.driver=="c071" && self.options.sys_div.is_none(){8}else{1};
                let found=(1..=last).find_map(|d|{
                    let sd=self.options.sys_div.unwrap_or(d);
                    (0..=hd).find_map(|p|{
                        let div=sd<<p;
                        (sys.checked_mul(div)==Some(base)).then_some((sd,1u32<<p))
                    })
                });
                let Some((sd,hsi))=found else {continue};
                if hsi>1 {x.options.hsi_div=Some(hsi);}
                if sd>1 {x.options.sys_div=Some(sd);}
            }
            let input = x.input(&c.reference("Clock"), c)?;
            if !self.source.multiplied() {
                if sys.checked_mul(x.options.sys_div.unwrap_or(1)) == Some(input) {
                    match self.realize(c, x, &mut remaining) {
                        Ok(s) => return Ok(s),
                        Err(e) => diagnostic = Some(e),
                    }
                }
                continue;
            }
            // First prefer the fastest legal AHB, then the lowest VCO, then the
            // fastest reference. Compute N directly and reject inexact ratios.
            let max = if c.driver == "h743" { 128 } else { 8 };
            for div in 1..=max {
                let Some(vco) = sys.checked_mul(div) else {
                    break;
                };
                if !profile::contains(spec.vco, vco) {
                    continue;
                }
                for m in spec.m[0]..=spec.m[1] {
                    let n = u64::from(vco) * u64::from(m);
                    if !n.is_multiple_of(u64::from(input)) {
                        continue;
                    }
                    let Ok(n) = u32::try_from(n / u64::from(input)) else {
                        continue;
                    };
                    let p = Pll { m, n, div };
                    if spec.pll(c.driver, self.source, input, p).is_err() {
                        continue;
                    }
                    x.pll = Some(p);
                    match self.realize(c, x.clone(), &mut remaining) {
                        Ok(s) if s.cpu_hz == self.cpu_hz => return Ok(s),
                        Err(e) => diagnostic = Some(e),
                        _ => {}
                    }
                    // Equivalent M/N pairs yield the same VCO and outputs.
                    if self.options.i2s.is_none() {
                        break;
                    }
                }
            }
        }
        Err(diagnostic.unwrap_or_else(|| {
            issue(
                "cpu_hz",
                "no exact source, integer PLL and legal bus dividers for these targets",
            )
        }))
    }
}

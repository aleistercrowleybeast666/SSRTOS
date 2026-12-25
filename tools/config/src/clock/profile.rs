//! Installed clock data, linked only into host tools.
use super::*;
use std::sync::OnceLock;

#[derive(Serialize, Deserialize, Debug)]
#[serde(deny_unknown_fields)]
pub struct Point {
    pub id: String,
    pub scale: u8,
    pub sys: u32,
    pub ahb: u32,
    pub apb: [u32; 2],
    pub flash_step: u32,
    pub max_ws: u8,
}
#[derive(Serialize, Deserialize, Debug)]
#[serde(deny_unknown_fields)]
pub struct Profile {
    pub crystal: [u32; 2],
    pub bypass: [u32; 2],
    pub pads: [String; 2],
    pub m: [u32; 2],
    pub n: [u32; 2],
    pub input: [u32; 2],
    pub vco: [u32; 2],
    pub main: [u32; 2],
    pub divisors: Vec<u32>,
    pub oscillators: BTreeMap<String, u32>,
    pub operating: Vec<Point>,
}
pub fn profile(driver: &str) -> Option<&'static Profile> {
    static DATA: OnceLock<BTreeMap<String, Profile>> = OnceLock::new();
    DATA.get_or_init(|| {
        toml::from_str(include_str!("../../../../platform/stm32/clocks.toml"))
            .expect("bad installed clock descriptor")
    })
    .get(driver)
}

#[derive(Debug, Clone, Default, Serialize, Deserialize, PartialEq, Eq, JsonSchema)]
#[serde(default, deny_unknown_fields)]
pub struct Options {
    /// HSI system prescaler (C0/G0, direct HSI only).
    #[serde(skip_serializing_if = "Option::is_none")]
    pub hsi_div: Option<u32>,
    /// C0 independent HSI kernel prescaler.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub hsiker_div: Option<u32>,
    /// C071 system clock prescaler before HPRE.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub sys_div: Option<u32>,
    /// Guaranteed board supply floor, not a measurement. STM32F4 only.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub vdd_min_mv: Option<u32>,
    /// Explicit LDO board declaration. H743 only.
    #[serde(skip_serializing_if = "std::ops::Not::not")]
    pub confirm_ldo: bool,
    /// Total assumed tolerance for the CPU, including source and synthesis.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub tolerance_ppm: Option<u32>,
    /// Extra oscillator for peripherals when the main clock is independent.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub aux_hse_hz: Option<u32>,
    #[serde(skip_serializing_if = "std::ops::Not::not")]
    pub aux_bypass: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub lse_hz: Option<u32>,
    #[serde(skip_serializing_if = "std::ops::Not::not")]
    pub lse_bypass: bool,
    #[serde(skip_serializing_if = "Vec::is_empty")]
    pub enable: Vec<String>,
    /// Secondary PLL1 outputs, e.g. PLL1Q=7 means divide by seven.
    #[serde(skip_serializing_if = "BTreeMap::is_empty")]
    pub outputs: BTreeMap<String, u32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub pll2: Option<AuxPll>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub pll3: Option<AuxPll>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub i2s: Option<AuxPll>,
    #[serde(skip_serializing_if = "BTreeMap::is_empty")]
    pub kernels: BTreeMap<String, String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub adc_div: Option<u32>,
}
impl Options {
    pub(super) fn empty(&self) -> bool {
        *self == Self::default()
    }
    pub(crate) fn point(&self, driver: &str, sys: u32) -> Result<&'static Point> {
        let a =
            profile(driver).ok_or_else(|| issue("source", "no installed static clock adapter"))?;
        if self.hsi_div.is_some_and(|v| !matches!(driver,"c031"|"c071"|"g071") || !v.is_power_of_two() || v>128)
            || self.hsiker_div.is_some_and(|v| !matches!(driver,"c031"|"c071") || !(1..=8).contains(&v))
            || self.sys_div.is_some_and(|v| driver!="c071" || !(1..=8).contains(&v)) {
            return Err(issue("options","unsupported HSI, kernel or system divider"));
        }
        if self.vdd_min_mv.is_some_and(|v| {
            !matches!(driver, "f407" | "f401" | "f411") || !(1800..=3600).contains(&v)
        }) {
            return Err(issue(
                "options.vdd_min_mv",
                "only STM32F4 supply floors of 1800..3600 mV are modeled",
            ));
        }
        if self.confirm_ldo && driver != "h743" {
            return Err(issue(
                "options.confirm_ldo",
                "LDO supply confirmation is for H743 only",
            ));
        }
        if self.tolerance_ppm.is_some_and(|v| v >= 1_000_000) {
            return Err(issue(
                "options.tolerance_ppm",
                "CPU tolerance must be less than 1000000 ppm",
            ));
        }
        let extra = match driver {
            "f407" | "f401" | "f411" => self.vdd_min_mv.is_some_and(|v| v >= 2700),
            "g474" => sys > a.operating[0].sys,
            "h743" => self.confirm_ldo,
            _ => false,
        };
        let op = &a.operating[usize::from(extra)];
        if sys > op.sys {
            return Err(issue("source",match driver{
            "f407" if !extra=>"SYSCLK exceeds conservative F407 profile. Above 144 MHz declare a guaranteed vdd_min_mv >= 2700 only if supported by the board",
            "h743" if !extra=>"SYSCLK exceeds VOS3 profile. Higher frequencies require an explicitly confirmed internal LDO supply",
            _=>"SYSCLK exceeds selected operating range"
        }));
        }
        Ok(op)
    }
}
pub(super) fn contains(bounds: [u32; 2], n: u32) -> bool {
    (bounds[0]..=bounds[1]).contains(&n)
}

impl Profile {
    pub(crate) fn pll(&self, driver: &str, src: Source, input: u32, p: Pll) -> Result<(u32, u32)> {
        let div = if driver == "h743" {
            contains([self.divisors[0], self.divisors[1]], p.div) && p.div.is_multiple_of(2)
        } else {
            self.divisors.contains(&p.div)
        };
        if !contains(self.m, p.m)
            || !contains(self.n, p.n)
            || !div
            || (driver == "f103" && !src.external() && p.m != 2)
        {
            return Err(issue(
                "pll",
                "illegal M, N, or main divisor. F103 uses HSI/2 or HSE/1..2, with div=1",
            ));
        }
        let r = |n: u32| u64::from(n) * u64::from(p.m);
        if !(r(self.input[0])..=r(self.input[1])).contains(&u64::from(input)) {
            return Err(issue(
                "pll.m",
                "reference frequency outside the installed PLL range",
            ));
        }
        let product = u64::from(input) * u64::from(p.n);
        // Rational reference clocks are legal. Never truncate a synthesized rate.
        if !product.is_multiple_of(r(1)) || !(r(self.vco[0])..=r(self.vco[1])).contains(&product) {
            return Err(issue(
                "pll.n",
                "VCO outside supported range or not integral in Hz",
            ));
        }
        let vco = (product / r(1)) as u32;
        let sys = divide(vco, p.div, "pll.div")?;
        if !contains(self.main, sys) {
            return Err(issue(
                "pll.div",
                "PLL output outside the operating envelope",
            ));
        }
        Ok((vco, sys))
    }
}

pub(crate) fn interval(hz: u32, ppm: u32) -> [u32; 2] {
    let n = (u64::from(hz) * u64::from(ppm)).div_ceil(1_000_000) as u32;
    [hz - n, hz + n]
}

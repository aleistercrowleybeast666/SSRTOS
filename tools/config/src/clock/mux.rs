//! Encode shared kernel clock fields once, even when referred to by aliases.
use super::*;
use std::sync::OnceLock;

#[derive(Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Selector {
    pub reg: u32,
    pub shift: u32,
    pub bits: u32,
    pub sources: Vec<String>,
    #[serde(default)]
    pub instances: Vec<String>,
    #[serde(default)]
    pub max: u32,
}
type Selectors = BTreeMap<String, Selector>;
pub fn selectors(driver: &str) -> Option<&'static Selectors> {
    static DATA: OnceLock<BTreeMap<String, Selectors>> = OnceLock::new();
    DATA.get_or_init(|| {
        toml::from_str(include_str!("../../../../platform/stm32/selectors.toml"))
            .expect("bad installed clock selectors")
    })
    .get(driver)
}
pub(super) fn group(driver: &str, k: &str) -> Option<&'static str> {
    selectors(driver)?
        .iter()
        .find(|(name, sel)| *name == k || sel.instances.iter().any(|i| i == k))
        .map(|(n, _)| n.as_str())
}
type Names = BTreeMap<String, String>;
type Domains = BTreeMap<String, u32>;
pub(super) fn frequency(
    selected: &Names,
    domains: &Domains,
    driver: &str,
    name: &str,
) -> Option<u32> {
    if selected.is_empty() {
        return None;
    }
    let g = group(driver, name).unwrap_or(name);
    domains.get(selected.get(g)?).copied()
}
fn requested(o: &Options, driver: &str) -> Result<Names> {
    let mut selected = Names::new();
    for (name, source) in &o.kernels {
        let g = match (driver, name.as_str()) {
            ("f407", "SDIO" | "USB") => name.as_str(),
            (_, "RTC") => name.as_str(),
            _ => group(driver, name).ok_or_else(|| {
                issue(
                    "options.kernels",
                    &format!("{name} has no selectable clock on this MCU"),
                )
            })?,
        };
        if source.is_empty()
            || selected
                .insert(g.to_string(), source.clone())
                .is_some_and(|old| &old != source)
        {
            return Err(issue(
                "options.kernels",
                &format!("conflicting or empty source for shared {g} selector"),
            ));
        }
    }
    Ok(selected)
}
fn default_source(
    driver: &str,
    name: &str,
    group: &str,
    sel: &Selector,
    r: &Rates,
) -> Option<&'static str> {
    match (driver, group) {
        ("g474", "QUADSPI") => Some("SYSCLK"),
        ("g474", "FDCAN") => Some("PCLK1"),
        ("h743", "FDCAN") => Some(if r.domains.contains_key("PLL1Q") {
            "PLL1Q"
        } else {
            "HSE"
        }),
        ("h743", "SPI123") => Some(if r.domains.contains_key("PLL1Q") {
            "PLL1Q"
        } else {
            "PER"
        }),
        ("g474", "USB") => Some("HSI48"),
        ("c071","USB") => Some("HSIUSB48"),
        ("h743", "USB") => Some(if r.domains.get("PLL1Q") == Some(&48_000_000) {
            "PLL1Q"
        } else {
            "PLL3Q"
        }),
        ("h743", "SDMMC") => Some("PLL1Q"),
        (_, _) if crate::scan::adc(name) => None, // synchronous ADC by default
        _ if sel.sources.first().is_some_and(|s| s == "PCLK1") => Some("PCLK1"),
        _ if sel.sources.first().is_some_and(|s| s == "PCLK2") => Some("PCLK2"),
        _ if sel.sources.first().is_some_and(|s| s == "PCLK4") => Some("PCLK4"),
        _ if sel.sources.first().is_some_and(|s| s == "HCLK") => Some("HCLK"),
        _ => None,
    }
}

#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
pub struct AdcClock {
    pub source: String,
    pub hz: u32,
    pub divisor: u32,
    // F1 ADCPRE / F4 common ADCPRE / G4 and H7 CKMODE | (PRESC << 2).
    pub control: u32,
}
impl AdcClock {
    fn make(driver: &str, name: &str, o: &Options, r: &Rates) -> Result<Self> {
        let explicit = group(driver, name).and_then(|g| r.selected.get(g));
        let legacy = matches!(driver, "f103" | "f407");
        let compact=matches!(driver,"c031"|"c071"|"g071");
        let source = explicit.map_or(if legacy { "PCLK2" } else if compact { "PCLK1" } else { "HCLK" }, |s| s.as_str());
        let Some(&input) = r.domains.get(source) else {
            return Err(issue("options.adc_div", "unknown ADC source"));
        };
        let (limit, idx) = match driver {
            "f103" => (14_000_000, 0),
            "f407" => (30_000_000, 0),
            "g474" => (42_500_000, 1),
            "c031"|"c071"|"g071" => (16_000_000,1),
            "h743" => (20_000_000, 2),
            _ => return Err(issue("options.adc_div", "missing ADC adapter")),
        };
        let choices: &[u32] = if legacy {
            &[2, 4, 6, 8]
        } else if explicit.is_some() {
            &[1, 2, 4, 6, 8, 10, 12, 16, 32, 64, 128, 256]
        } else {
            &[1, 2, 4]
        };
        let (i,&d)=choices.iter().enumerate().find(|(i,&d)|{
            let matching=if let Some(need)=o.adc_div{d==need}else{legacy||explicit.is_some()||*i>=idx};
            matching && input.is_multiple_of(d)&&input/d<=limit
                && (!compact || input/d>=3_500_000 && (explicit.is_some() || d>1 || r.apb1_hz==r.ahb_hz))
        }).ok_or_else(||issue("options.adc_div","no exact supported ADC divider. Select an asynchronous source or reduce the bus clock"))?;
        let control = if legacy {
            i as u32
        } else if explicit.is_some() {
            (i as u32) << 2
        } else if compact {
            [3,1,2][i]
        } else {
            i as u32 + 1
        };
        Ok(Self {
            source: source.to_owned(),
            hz: input / d,
            divisor: d,
            control,
        })
    }
}

pub(super) fn resolve(c: &Chip<'_>, h: &Hardware, x: &Clock, r: &mut Rates) -> Result<()> {
    let driver = c.driver;
    let spec = profile(driver).ok_or_else(|| issue("source", "unavailable clock adapter"))?;
    let mux = selectors(driver).ok_or_else(|| issue("source", "unavailable kernel selectors"))?;
    let o = &x.options;
    if let Some(name) = o.kernels.keys().find(|n| c.excludes(n)) {
        return Err(issue(
            "options.kernels",
            &format!("{name} is not available on {}", c.mcu),
        ));
    }
    let mut sel = requested(o, driver)?;
    for d in h
        .devices
        .iter()
        .filter(|d| d.settings.get("init") == Some(&1))
    {
        let name = d.name.as_str();
        if driver == "f407" && matches!(name, "SDIO" | "USB") {
            sel.entry(name.into()).or_insert_with(|| "PLL1Q".into());
        }
        if let Some(g) = group(driver, name) {
            if let Some(s) = default_source(driver, name, g, &mux[g], r) {
                sel.entry(g.to_owned()).or_insert_with(|| s.to_owned());
            }
        }
    }
    if sel.values().any(|s| s == "PER") {
        sel.entry("PER".into()).or_insert_with(|| "HSI".into());
    }
    for source in sel.values() {
        if let Some(hz) = spec.oscillators.get(source).filter(|_| source != "LSE") {
            r.domains.insert(source.clone(), *hz);
        }
    }
    if let Some(hz) = sel.get("PER").and_then(|s| r.domains.get(s)).copied() {
        r.domains.insert("PER".into(), hz);
    }
    for (g, s) in &sel {
        let hz = r.domains.get(s).ok_or_else(|| {
            issue(
                "options.kernels",
                &format!("{g} requests unavailable {s}. Enable its source and outputs first"),
            )
        })?;
        let valid = if g == "RTC" {
            matches!(s.as_str(), "LSI" | "LSE")
        } else if driver == "f407" && matches!(g.as_str(), "SDIO" | "USB") {
            s == "PLL1Q"
        } else {
            mux.get(g)
                .is_some_and(|m| m.sources.contains(s) && (m.max == 0 || *hz <= m.max))
        };
        if g=="USB" && driver=="c071" && r.apb1_hz<16_000_000 {
            return Err(issue("apb1_div","the C071 USB polling adapter requires APB >= 16 MHz"));
        }
        if !valid || g == "USB" && *hz != 48_000_000 {
            return Err(issue(
                "options.kernels",
                &format!("{s} at {hz} Hz cannot supply {g}"),
            ));
        }
    }
    r.selected = sel;
    let mut adc = false;
    for d in &h.devices {
        if crate::scan::adc(&d.name) && d.settings.get("init") == Some(&1) {
            let cfg = AdcClock::make(driver, &d.name, o, r)?;
            r.adc.insert(d.name.clone(), cfg);
            adc = true;
        }
    }
    if !adc && (o.adc_div.is_some() || r.selected.keys().any(|k| k.starts_with("ADC"))) {
        for name in if driver == "g474" {
            &["ADC1", "ADC3"][..]
        } else {
            &["ADC1"][..]
        } {
            if o.adc_div.is_some()
                || group(driver, name).is_some_and(|g| r.selected.contains_key(g))
            {
                r.adc
                    .insert((*name).into(), AdcClock::make(driver, name, o, r)?);
            }
        }
    }
    Ok(())
}

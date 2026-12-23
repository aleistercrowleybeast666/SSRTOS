//! A regular single-ended sequence. Ranks follow the explicitly declared
//! pin order; the optional internal reference always occupies the last rank.
use crate::{instances::ROUTES, validate::error, Device, Diagnostic, Project, Right};

pub fn adc(n: &str) -> bool {
    matches!(n, "ADC1" | "ADC2" | "ADC3" | "ADC4" | "ADC5")
}
fn sample_channel(k: &str) -> Option<u32> {
    let digits = k.strip_prefix("sample_ch")?;
    let ch = digits.parse::<u32>().ok()?;
    (ch < 20 && digits == ch.to_string()).then_some(ch)
}
pub fn setting(k: &str) -> bool {
    sample_channel(k).is_some()
        || matches!(
            k,
            "scan" | "sample_code" | "resolution" | "trigger_tim" | "vrefint"
        )
}

impl Device {
    pub fn scan(&self) -> bool {
        adc(&self.name) && self.settings.get("scan") == Some(&1)
    }
    pub(crate) fn check_adc(&self, driver: &str) -> Result<(), &'static str> {
        if !adc(&self.name) {
            return Ok(());
        }
        if self.settings.get("init") != Some(&1) && self.settings.keys().all(|k| k == "init") {
            return Ok(());
        }
        if self.scan() {
            if self.settings.get("init") != Some(&1)
                || self.dma.is_some()
                || self.settings.contains_key("stepped")
            {
                return Err("scan=1 requires init=1, no legacy dma or stepped mode");
            }
        } else if self.settings.keys().any(|k| setting(k) && k != "vrefint")
            || self.burst()
            || self.name != if driver == "h743" { "ADC3" } else { "ADC1" }
        {
            return Err("use scan=1 for extended ADC instances, parameters or DMA");
        }
        Ok(())
    }
}

pub(crate) fn words(
    d: &Device,
    driver: &str,
    hz: u32,
    core: u32,
) -> Result<[u32; 6], &'static str> {
    let get = |key: &str, default: u32| d.settings.get(key).copied().unwrap_or(default);
    let sample = get("sample_code", 7);
    let bits = get("resolution", 12);
    let tim = get("trigger_tim", 0);
    let vref = get("vrefint", 0);
    let rates = match driver {
        "f103" => bits == 12 && hz <= 14_000_000,
        "f407" => matches!(bits, 6 | 8 | 10 | 12) && hz <= 30_000_000,
        "g474" => matches!(bits, 6 | 8 | 10 | 12) && hz <= 42_500_000,
        "h743" => matches!(bits, 10 | 12 | 14 | 16) && hz <= 20_000_000,
        _ => false,
    };
    if !rates || hz == 0 || core == 0 || sample > 7 || vref > 1 || !matches!(tim, 0 | 3) {
        return Err(
            "invalid ADC clock, resolution, sample_code 0..7, reference or trigger_tim 0/3",
        );
    }
    if tim != 0 && !d.burst() {
        return Err("TIM3 TRGO requires a one-shot DMA regular sequence");
    }
    let count = d.pins.len() + vref as usize;
    if !(1..=16).contains(&count) {
        return Err("select 1..16 ADC ranks including the reference");
    }
    let pins = ROUTES
        .iter()
        .find(|(f, n, ..)| *f == driver && *n == d.name)
        .ok_or("no ADC ip")?
        .3;
    // Rank 1..12 use words 2..4. Rank 13..16 use word 0. The
    // permission mask stays in word 1. Word 5 stores the startup
    // delay in cycles/us and the clock / acquisition flags.
    let mut words = [
        0,
        0,
        0,
        0,
        0,
        sample
            | (u32::from(d.burst()) << 3)
            | (u32::from(tim != 0) << 4)
            | (vref << 5)
            | (bits << 6)
            | (core.div_ceil(1_000_000) << 18),
    ];
    for i in 0..count {
        let ch = if let Some(pin) = d.pins.get(i) {
            let sig = pins
                .iter()
                .find(|(name, ..)| name == pin)
                .ok_or("missing analog pad")?
                .1;
            sig.split_once("_IN")
                .and_then(|(_, tail)| tail.trim_start_matches('P').parse::<u32>().ok())
                .filter(|n| *n < 20)
                .ok_or("invalid single-ended ADC channel")?
        } else {
            match (driver, d.name.as_str()) {
                ("f103" | "f407", "ADC1") => 17,
                ("g474", "ADC1") => 18,
                ("h743", "ADC3") => 19,
                _ => return Err("unsupported internal reference route"),
            }
        };
        if words[1] & (1 << ch) != 0 {
            return Err("duplicate ADC rank");
        }
        words[1] |= 1 << ch;
        let value = get(&format!("sample_ch{ch}"), sample);
        if value > 7 {
            return Err("sample_chN must be 0..7");
        }
        let code = if i == d.pins.len() { 7 } else { value };
        words[[2, 3, 4, 0][i / 4]] |= (ch | code << 5) << (8 * (i % 4));
    }
    let external = words[1]
        & if vref == 1 {
            !(1 << match driver {
                "g474" => 18,
                "h743" => 19,
                _ => 17,
            })
        } else {
            u32::MAX
        };
    if d.settings
        .keys()
        .filter_map(|k| sample_channel(k))
        .any(|n| external & (1 << n) == 0)
    {
        return Err("sample_chN must name a configured external ADC channel");
    }
    Ok(words)
}

impl Project {
    pub fn has_scan(&self) -> bool {
        self.hardware.devices.iter().any(Device::scan)
    }
    pub(crate) fn check_scans(
        &self,
        devices: &[crate::hardware::ResolvedDevice],
    ) -> Result<(), Diagnostic> {
        for (i, d) in self
            .hardware
            .devices
            .iter()
            .enumerate()
            .filter(|(_, d)| d.scan())
        {
            let err = |s: &str| error("SS208", format!("devices[{i}]"), s);
            let route = devices[i]
                .route
                .as_ref()
                .ok_or_else(|| err("missing ADC sequence"))?;
            let mut channels = 0;
            let mut owner = None;
            for (index, app) in self.system.apps.iter().enumerate() {
                for g in app
                    .permissions
                    .iter()
                    .filter(|p| self.hardware.controller(&p.device) == d.name)
                {
                    if !g.exclusive
                        || owner.is_some_and(|id| id != index)
                        || g.first > g.last
                        || g.last >= 20
                        || !g.rights.contains(&Right::Read)
                        || g.rights.contains(&Right::Dma) != d.burst()
                        || !g
                            .rights
                            .iter()
                            .all(|r| matches!(r, Right::Read | Right::Dma))
                    {
                        return Err(err("ADC scan requires exclusive read for one owner and DMA only if configured"));
                    }
                    owner = Some(index);
                    for n in g.first..=g.last {
                        channels |= 1 << n
                    }
                }
            }
            if channels != route.words[1] {
                return Err(err(
                    "ADC permissions must cover exactly all configured ranks",
                ));
            }
            if route.words[5] & 16 != 0 {
                let timer = self.hardware.devices.iter().any(|dev| {
                    dev.name == "TIM3"
                        && dev.settings.get("init") == Some(&1)
                        && dev.settings.get("trgo") == Some(&1)
                });
                let same = owner.is_some_and(|id| {
                    self.system.apps[id].permissions.iter().any(|p| {
                        self.hardware.controller(&p.device) == "TIM3"
                            && p.exclusive
                            && p.rights.contains(&Right::Manage)
                    })
                });
                if !timer || !same {
                    return Err(err(
                        "ADC trigger needs a TIM3 trgo=1 one-shot managed by the same application",
                    ));
                }
            }
        }
        Ok(())
    }
}

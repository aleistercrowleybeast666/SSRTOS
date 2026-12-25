//! Regular single-ended scans. Pin order then internal inputs by default.
//! A complete explicit rank map can interleave the two without widening grants.
use crate::{instances::ROUTES, validate::error, Device, Diagnostic, Project, Right};
use ss_stm32::native::{
    oversample::{self, Accumulation},
    ADC_GROUP_REF, ADC_SHARED, ADC_TEMP, ADC_VBAT,
};

#[derive(Clone, Copy, Debug, Default, serde::Deserialize, serde::Serialize)]
pub(crate) struct Internal {
    pub vref: Option<u32>,
    pub temperature: Option<u32>,
    pub vbat: Option<u32>,
    #[serde(default)]
    pub shared: bool,
}
pub(crate) fn internal(profile: &str, name: &str) -> Internal {
    use std::{collections::BTreeMap, sync::OnceLock};
    static DB: OnceLock<BTreeMap<String, BTreeMap<String, Internal>>> = OnceLock::new();
    let db = DB.get_or_init(|| {
        toml::from_str(include_str!("../../../platform/stm32/analog.toml"))
            .expect("bundled ADC map")
    });
    db.get(profile)
        .or_else(|| db.get(crate::instances::base_driver(profile)))
        .and_then(|m| m.get(name))
        .copied()
        .unwrap_or_default()
}

#[derive(Clone, Debug, serde::Serialize, serde::Deserialize)]
pub struct Properties {
    #[serde(flatten)]
    internal: Internal,
    scan_required: bool,
    resolutions: Vec<u8>,
    sample_cycles: [String; 8],
    oversample_max: u16,
    shift_max: u8,
}
pub(crate) fn properties(profile: &str, name: &str) -> Properties {
    let driver = crate::instances::base_driver(profile);
    Properties {
        internal: internal(profile, name),
        scan_required: !matches!(
            (driver, name),
            ("f103" | "f407" | "g474", "ADC1") | ("h743", "ADC3")
        ),
        resolutions: match driver {
            "f103" => vec![12],
            "h743" => vec![10, 12, 14, 16],
            _ => vec![6, 8, 10, 12],
        },
        oversample_max: match driver {
            "h743" => 1024,
            "g474" | "c031" | "c071" | "g071" => 256,
            _ => 1,
        },
        shift_max: if driver == "h743" { 11 } else { 8 },
        sample_cycles: codes(driver).map(|value| {
            value
                .replace("CYCLES", "")
                .replace("CYCLE", "")
                .replace('_', ".")
        }),
    }
}
pub(crate) fn codes(driver: &str) -> [&'static str; 8] {
    match driver {
        "c031" | "c071" | "g071" => [
            "1CYCLE_5",
            "3CYCLES_5",
            "7CYCLES_5",
            "12CYCLES_5",
            "19CYCLES_5",
            "39CYCLES_5",
            "79CYCLES_5",
            "160CYCLES_5",
        ],
        "f103" => [
            "1CYCLE_5",
            "7CYCLES_5",
            "13CYCLES_5",
            "28CYCLES_5",
            "41CYCLES_5",
            "55CYCLES_5",
            "71CYCLES_5",
            "239CYCLES_5",
        ],
        "f407" => [
            "3CYCLES",
            "15CYCLES",
            "28CYCLES",
            "56CYCLES",
            "84CYCLES",
            "112CYCLES",
            "144CYCLES",
            "480CYCLES",
        ],
        "g474" => [
            "2CYCLES_5",
            "6CYCLES_5",
            "12CYCLES_5",
            "24CYCLES_5",
            "47CYCLES_5",
            "92CYCLES_5",
            "247CYCLES_5",
            "640CYCLES_5",
        ],
        "h743" => [
            "1CYCLE_5",
            "2CYCLES_5",
            "8CYCLES_5",
            "16CYCLES_5",
            "32CYCLES_5",
            "64CYCLES_5",
            "387CYCLES_5",
            "810CYCLES_5",
        ],
        _ => [""; 8],
    }
}
pub fn adc(n: &str) -> bool {
    matches!(n, "ADC1" | "ADC2" | "ADC3" | "ADC4" | "ADC5")
}
pub(crate) fn vref(profile: &str, device: &str) -> Option<u32> {
    internal(profile, device).vref
}
fn sample_channel(k: &str) -> Option<u32> {
    channel_suffix(k, "sample_ch")
}
fn rank_channel(k: &str) -> Option<u32> {
    channel_suffix(k, "rank_ch")
}
fn channel_suffix(k: &str, prefix: &str) -> Option<u32> {
    let digits = k.strip_prefix(prefix)?;
    let ch = digits.parse::<u32>().ok()?;
    (ch < 23 && digits == ch.to_string()).then_some(ch)
}
pub fn setting(k: &str) -> bool {
    sample_channel(k).is_some()
        || rank_channel(k).is_some()
        || matches!(
            k,
            "scan"
                | "sample_code"
                | "resolution"
                | "trigger_tim"
                | "oversample"
                | "oversample_shift"
                | "vrefint"
                | "temperature"
                | "vbat"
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
            || properties(driver, &self.name).scan_required
            || self.burst()
        {
            return Err("use scan=1 for extended ADC instances, parameters or DMA");
        }
        Ok(())
    }
}

pub(crate) fn accumulation(
    driver: &str,
    bits: u32,
    ratio: u32,
    shift: Option<u32>,
) -> Result<Option<Accumulation>, &'static str> {
    if ratio == 1 && shift.unwrap_or(0) == 0 {
        return Ok(None);
    }
    if !matches!(driver, "g474" | "c031" | "c071" | "g071" | "h743") {
        return Err("hardware oversampling not supported by this ADC");
    }
    let shift = match shift {
        Some(value) => value,
        None if ratio.is_power_of_two() => ratio.trailing_zeros(),
        None => return Err("set oversample_shift for non-power-of-two oversample"),
    };
    let p = Accumulation { ratio, shift };
    if !p.fits(driver == "h743", bits) {
        return Err("oversample or oversample_shift unsupported, or full-scale accumulated value exceeds the 16-bit sample");
    }
    Ok(Some(p))
}

pub(crate) fn words(
    d: &Device,
    profile: &str,
    hz: u32,
    core: u32,
) -> Result<[u32; 6], &'static str> {
    let driver = crate::instances::base_driver(profile);
    let get = |key: &str, default: u32| d.settings.get(key).copied().unwrap_or(default);
    let sample = get("sample_code", 7);
    let bits = get("resolution", 12);
    let tim = get("trigger_tim", 0);
    let vref = get("vrefint", 0);
    let rates = match driver {
        "f103" => bits == 12 && hz <= 14_000_000,
        "f407" => matches!(bits, 6 | 8 | 10 | 12) && hz <= 30_000_000,
        "c031" | "c071" | "g071" => {
            matches!(bits, 6 | 8 | 10 | 12) && (3_500_000..=16_000_000).contains(&hz)
        }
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
    let paths = internal(profile, &d.name);
    let temp = get("temperature", 0);
    let vbat = get("vbat", 0);
    if paths.shared && vbat != 0 && (temp | vref) != 0 {
        return Err("VBAT shares a mux with temperature/VREFINT on this MCU");
    }
    let mut extra = Vec::new();
    for (on, channel, message) in [
        (
            temp,
            paths.temperature,
            "temperature must be 0 or 1 on a supported ADC",
        ),
        (vbat, paths.vbat, "vbat must be 0 or 1 on a supported ADC"),
        (vref, paths.vref, "unsupported internal reference route"),
    ] {
        match on {
            0 => (),
            1 => extra.push(channel.ok_or(message)?),
            _ => return Err(message),
        }
    }
    let count = d.pins.len() + extra.len();
    if !(1..=16).contains(&count) {
        return Err("select 1..16 ADC ranks including internal inputs");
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
    if temp != 0 {
        words[5] |= ADC_TEMP;
    }
    if vbat != 0 {
        words[5] |= ADC_VBAT;
    }
    if paths.shared && !extra.is_empty() {
        words[5] |= ADC_SHARED;
    }
    let explicit = d.settings.keys().filter_map(|k| rank_channel(k)).count();
    if explicit != 0 && explicit != count {
        return Err("rank_chN must cover every configured channel once");
    }
    let mut used = 0u32;
    let mut ranks = [0u8; 16];
    let mut external = 0;
    for i in 0..count {
        let ch = if let Some(pin) = d.pins.get(i) {
            let sig = pins
                .iter()
                .find(|(name, ..)| name == pin)
                .ok_or("missing analog pad")?
                .1;
            sig.split_once("_IN")
                .and_then(|(_, tail)| tail.trim_start_matches('P').parse::<u32>().ok())
                .filter(|n| *n < 23)
                .ok_or("invalid single-ended ADC channel")?
        } else {
            extra[i - d.pins.len()]
        };
        if words[1] & (1 << ch) != 0 {
            return Err("duplicate ADC rank");
        }
        words[1] |= 1 << ch;
        let value = get(&format!("sample_ch{ch}"), sample);
        if value > 7 {
            return Err("sample_chN must be 0..7");
        }
        let code = if i >= d.pins.len() { 7 } else { value };
        if i < d.pins.len() {
            external |= 1u32 << ch;
        }
        let ordinal = if explicit != 0 {
            get(&format!("rank_ch{ch}"), 0) as usize
        } else {
            i + 1
        };
        if !(1..=count).contains(&ordinal) || used & (1 << (ordinal - 1)) != 0 {
            return Err("rank_chN must assign consecutive unique ranks starting at 1");
        }
        let i = ordinal - 1;
        used |= 1 << i;
        ranks[i] = (ch | code << 5) as u8;
        words[[2, 3, 4, 0][i / 4]] |= (ch | code << 5) << (8 * (i % 4));
    }
    if matches!(driver, "c031" | "c071" | "g071") && d.burst() {
        use ss_stm32::native::compact_adc::{sequence, SequenceError};
        sequence(&ranks[..count]).map_err(|e|match e{
            SequenceError::Channel=>"ADC channel unavailable",
            SequenceError::Order=>"ADC DMA needs monotone channels or up to eight ranks IN0..14. Use software scans for other orders",
            SequenceError::Sampling=>"ADC DMA needs at most two sample times (one for scans including IN19..22). Use software scans for independent samples",
        })?;
    }
    if d.settings
        .keys()
        .filter_map(|k| sample_channel(k))
        .any(|n| external & (1 << n) == 0)
    {
        return Err("sample_chN must name a configured external ADC channel");
    }
    if let Some(p) = accumulation(
        driver,
        bits,
        get("oversample", 1),
        d.settings.get("oversample_shift").copied(),
    )? {
        if !p.try_pack(driver == "h743", &mut words) {
            return Err("ADC oversample encoding conflict");
        }
    }
    Ok(words)
}

/// On G4 a group may have several converters. Establish all of its internal
/// paths before *any* member is enabled. Never copy a peer's ranks or grants.
pub(crate) fn prime_common(devices: &mut [crate::hardware::ResolvedDevice]) {
    use ss_stm32::silicon::{g474, Ip};
    let mut groups = [0; 2];
    for r in devices
        .iter()
        .filter_map(|d| d.route.as_ref())
        .filter(|r| r.hw.ip == Ip::AdcG4)
    {
        let bits = r.words[5];
        let i = usize::from(r.hw.base >= g474::ADC3.base);
        groups[i] |= bits & (ADC_TEMP | ADC_VBAT);
        if bits & 32 != 0 {
            groups[i] |= ADC_GROUP_REF;
        }
    }
    for r in devices
        .iter_mut()
        .filter_map(|d| d.route.as_mut())
        .filter(|r| r.hw.ip == Ip::AdcG4)
    {
        let bits = groups[usize::from(r.hw.base >= g474::ADC3.base)];
        r.words[5] |= if r.words[5] & 32 != 0 {
            bits & !ADC_GROUP_REF
        } else {
            bits
        };
    }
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
                        || g.last >= 23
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
            if channels != oversample::channels(route.hw.ip, &route.words) {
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

#[cfg(test)]
mod tests {
    use super::*;
    fn plan(settings: &str) -> Device {
        toml::from_str(&format!(
            r#"name="ADC1"
settings={{scan=1,init=1,{settings}}}"#
        ))
        .unwrap()
    }
    #[test]
    fn hardware_oversampling_is_optional_and_does_not_add_ranks() {
        use ss_stm32::silicon::Ip;
        for driver in ["g474", "g071", "c031", "c071"] {
            let w = words(
                &plan("vrefint=1,oversample=256"),
                driver,
                8_000_000,
                16_000_000,
            )
            .unwrap();
            assert_eq!(
                oversample::channels(Ip::AdcCg, &w),
                1 << vref(driver, "ADC1").unwrap()
            );
            assert_eq!(oversample::cfgr2(Ip::AdcCg, &w), Some(1 | 7 << 2 | 8 << 5));
        }
        for (driver, settings) in [
            ("g474", "oversample=3,oversample_shift=2"),
            ("g474", "oversample=512"),
            ("g071", "oversample=0"),
            ("c031", "oversample=256,oversample_shift=3"),
            ("c071", "oversample=8,oversample_shift=9"),
            ("f103", "oversample=2"),
            ("f407", "oversample=4"),
            ("g474", "oversample_shift=1"),
        ] {
            assert!(words(
                &plan(&format!("vrefint=1,{settings}")),
                driver,
                8_000_000,
                16_000_000
            )
            .is_err());
        }
        assert!(accumulation("h743", 16, 777, None).is_err());
        assert!(accumulation("h743", 16, 777, Some(10)).is_ok());
        assert!(accumulation("h743", 16, 1024, Some(9)).is_err());
        assert!(accumulation("h743", 16, 1025, Some(11)).is_err());
    }
    #[test]
    fn disallow_shared_mux_and_partial_rank_maps() {
        for bad in [
            "vbat=1,temperature=1",
            "vbat=1,vrefint=1",
            "temperature=2",
            "vbat=3",
            "vbat=1,sample_ch18=1",
            "temperature=1,vrefint=1,rank_ch18=2",
            "vrefint=1,rank_ch17=0",
            "vrefint=1,rank_ch18=1",
            "vrefint=1,temperature=1,rank_ch18=1,rank_ch17=1",
        ] {
            assert!(
                words(&plan(bad), "f411", 8_000_000, 16_000_000).is_err(),
                "{bad}"
            );
        }
        assert!(!setting("rank_ch023") && !setting("rank_ch01") && !setting("rank_ch23"));
        assert!(words(&plan("vbat=1"), "c031", 8_000_000, 16_000_000).is_err());
        let d = plan("temperature=1,vrefint=1,rank_ch18=1,rank_ch17=2");
        let result = words(&d, "f411", 8_000_000, 16_000_000).unwrap();
        assert_eq!(result[1], 3 << 17);
        assert_eq!(result[2], 0xf1f2);
        assert_eq!(
            result[5] & (ADC_TEMP | ADC_SHARED | ADC_VBAT),
            ADC_TEMP | ADC_SHARED
        );
    }
    #[test]
    fn no_aliases_between_groups_or_controllers() {
        assert_eq!(internal("g474", "ADC2").vref, None);
        assert_eq!(internal("g474", "ADC4").vbat, None);
        assert_eq!(internal("g474", "ADC5").temperature, Some(4));
        assert_eq!(internal("h743", "ADC1").temperature, None);
        assert_eq!(internal("h743", "ADC3").temperature, Some(18));
        assert_eq!(internal("f401", "ADC1").temperature, Some(16));
        for (profile, key, expected) in [
            ("g474", "vbat=1", 17),
            ("g071", "temperature=1", 12),
            ("c031", "temperature=1", 9),
            ("f103", "temperature=1", 16),
            ("f407", "temperature=1", 16),
            ("f411", "temperature=1", 18),
        ] {
            let out = words(&plan(key), profile, 8_000_000, 16_000_000).unwrap();
            assert_eq!(out[1], 1 << expected);
            assert_eq!(out[2], expected | 7 << 5);
        }
    }
}

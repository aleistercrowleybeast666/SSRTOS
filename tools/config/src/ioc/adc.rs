//! Cube's suffix is a record identifier, not the conversion rank.
//! Resolve channel -> physical pin independently of both iteration orders.
use super::{chip::Chip, hardware::Peripheral, Device, Fields, Import};
use std::collections::{BTreeMap, BTreeSet};

#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, serde::Serialize)]
#[serde(rename_all = "snake_case")]
enum Source {
    Pad,
    Temperature,
    Vbat,
    Vrefint,
}

#[derive(Debug, serde::Serialize)]
pub struct Sequence {
    sources: Vec<Source>,
    pub temperature: bool,
    pub vbat: bool,
    pub device: String,
    pub channels: Vec<u8>,
    pub sampling_codes: Vec<u8>,
    pub resolution: u8,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub oversampling: Option<[u32; 2]>,
    pub vrefint: bool,
    pub trigger_tim: u8,
    pub activated: bool,
}

fn number(signal: &str) -> Option<u8> {
    let ch = signal.split_once("_IN")?.1;
    ch.strip_prefix('P').unwrap_or(ch).parse().ok()
}

pub(super) fn resolve<'a>(
    db: &'a BTreeMap<String, Peripheral>,
    raw: &Fields,
    pad: &str,
    s: &str,
) -> Result<Option<&'a str>, String> {
    let Some((id, _)) = s.strip_prefix("ADC").and_then(|s| s.split_once("_IN")) else {
        return Ok(None);
    };
    let Some(ch) = number(s) else { return Ok(None) };
    if id != "x" && !(2..=5).contains(&id.len()) {
        return Ok(None);
    }
    if id != "x" && !id.bytes().all(|v| matches!(v, b'1'..=b'5')) {
        return Ok(None);
    }
    let declared: BTreeSet<_> = raw
        .iter()
        .filter_map(|(k, (_, v))| {
            if super::numbered(k, "Mcu.IP") && crate::scan::adc(v) {
                Some(v.as_str())
            } else {
                k.split_once('.')
                    .map(|(p, _)| p)
                    .filter(|p| crate::scan::adc(p))
            }
        })
        .collect();
    let mut candidates = vec![];
    for (dev, ip) in db.iter().filter(|(dev, _)| crate::scan::adc(dev)) {
        if id != "x" && !id.contains(&dev[3..])
            || !declared.is_empty() && !declared.contains(dev.as_str())
        {
            continue;
        }
        if let Some(sig) = ip.pins.get(pad).filter(|sig| number(sig) == Some(ch)) {
            candidates.push((dev, sig))
        }
    }
    if candidates.len() > 1 {
        let channel = format!("ADC_CHANNEL_{ch}");
        let list: Vec<_> = candidates
            .iter()
            .filter(|(dev, _)| {
                raw.iter()
                    .any(|(k, (_, v))| k.starts_with(&format!("{dev}.Channel")) && v == &channel)
            })
            .copied()
            .collect();
        if list.len() == 1 {
            candidates = list;
        }
    }
    match candidates.as_slice() {
        [(_, sig)] => Ok(Some(sig.as_str())),
        [] => Ok(None),
        _ => Err(format!(
            "ambiguous ADC instance for {pad} {s}, specify the converter and ranks"
        )),
    }
}
fn suffix<'a>(s: &'a str, key: &str) -> Option<&'a str> {
    let tail = s.strip_prefix(key)?;
    if tail.is_empty() {
        return Some("");
    }
    let idx = tail
        .strip_prefix('-')?
        .strip_suffix("#ChannelRegularConversion")?;
    (!idx.is_empty() && idx.bytes().all(|b| b.is_ascii_digit())).then_some(tail)
}
pub(super) fn known(k: &str) -> bool {
    let Some((_, n)) = k.split_once('.') else {
        return false;
    };
    ["Channel", "Rank", "SamplingTime"]
        .iter()
        .any(|key| suffix(n, key).is_some())
        || matches!(
            n,
            "Resolution"
                | "SelectedChannel"
                | "SamplingTimeCommon1"
                | "SamplingTimeCommon2"
                | "NbrOfConversionFlag"
                | "NbrOfConversion"
                | "ClockPrescaler"
                | "ExternalTrigConv"
                | "ExternalTrigConvEdge"
                | "ContinuousConvMode"
                | "OversamplingMode"
                | "Ratio"
                | "RightBitShift"
                | "TriggeredMode"
                | "OversamplingStopReset"
                | "DiscontinuousConvMode"
                | "DataAlign"
                | "DMAContinuousRequests"
                | "ScanConvMode"
                | "master"
                | "IPParameters"
        )
}

fn oversampling(
    args: &BTreeMap<&str, &str>,
    driver: &str,
    resolution: u8,
) -> Result<Option<[u32; 2]>, String> {
    let value = |key: &str| args.get(key).copied();
    match value("OversamplingMode") {
        Some("ENABLE" | "1") => {}
        Some("DISABLE" | "0") => return Ok(None),
        None if [
            "Ratio",
            "RightBitShift",
            "TriggeredMode",
            "OversamplingStopReset",
        ]
        .iter()
        .all(|k| value(k).is_none()) =>
        {
            return Ok(None)
        }
        _ => return Err("ADC oversampling needs an explicit ENABLE or DISABLE".into()),
    }
    if !matches!(
        value("TriggeredMode"),
        None | Some("ADC_TRIGGEREDMODE_SINGLE_TRIGGER")
    ) || !matches!(
        value("OversamplingStopReset"),
        None | Some("ADC_REGOVERSAMPLING_CONTINUED_MODE")
    ) {
        return Err("ADC oversampling supports a complete accumulation per trigger and continued regular mode".into());
    }
    let raw = value("Ratio").ok_or("missing ADC oversampling Ratio")?;
    let ratio = raw
        .strip_prefix("ADC_OVERSAMPLING_RATIO_")
        .unwrap_or(raw)
        .parse::<u32>()
        .map_err(|_| "invalid ADC oversampling Ratio")?;
    let shift = match value("RightBitShift")
        .ok_or("set ADC RightBitShift explicitly, including ADC_RIGHTBITSHIFT_NONE")?
    {
        "ADC_RIGHTBITSHIFT_NONE" | "0" => 0,
        k => k
            .strip_prefix("ADC_RIGHTBITSHIFT_")
            .unwrap_or(k)
            .parse::<u32>()
            .map_err(|_| "invalid ADC RightBitShift")?,
    };
    crate::scan::accumulation(driver, resolution.into(), ratio, Some(shift))?
        .ok_or("ADC oversampling ratio must be at least two")?;
    Ok(Some([ratio, shift]))
}

fn sequence(
    data: &Fields,
    pins: &BTreeMap<String, String>,
    d: &Device,
    chip: &Chip,
) -> Result<Option<(Sequence, Vec<String>)>, String> {
    let prefix = format!("{}.", d.name);
    let args: BTreeMap<_, _> = data
        .iter()
        .filter_map(|(k, (_, v))| Some((k.strip_prefix(&prefix)?, v.as_str())))
        .collect();
    let value = |key: &str| args.get(key).copied();
    for (k, v) in &args {
        if matches!(
            *k,
            "ContinuousConvMode"
                | "DiscontinuousConvMode"
                | "DMAContinuousRequests"
                | "LowPowerAutoWait"
                | "LeftBitShift"
                | "LowPowerAutoPowerOff"
        ) && !matches!(*v, "DISABLE" | "0" | "ADC_LEFTBITSHIFT_NONE")
            || k.starts_with("SingleDiff") && *v != "ADC_SINGLE_ENDED"
            || k.starts_with("OffsetNumber") && *v != "ADC_OFFSET_NONE"
            || k.contains("Injected") && *v != "DISABLE"
            || *k == "DataAlign" && *v != "ADC_DATAALIGN_RIGHT"
            || *k == "ConversionDataManagement"
                && !matches!(
                    *v,
                    "ADC_CONVERSIONDATA_DR" | "ADC_CONVERSIONDATA_DMA_ONESHOT"
                )
        {
            return Err(format!("unsupported conversion setting {k}={v}"));
        }
    }
    let resolution = match value("Resolution") {
        Some(s) => s
            .strip_prefix("ADC_RESOLUTION_")
            .and_then(|v| v.strip_suffix('B'))
            .and_then(|v| v.parse::<u8>().ok())
            .ok_or("invalid ADC resolution")?,
        None => 12,
    };
    if !match chip.driver {
        "f103" => resolution == 12,
        "h743" => matches!(resolution, 10 | 12 | 14 | 16),
        _ => matches!(resolution, 6 | 8 | 10 | 12),
    } {
        return Err("unsupported ADC resolution".into());
    }
    let oversampling = oversampling(&args, chip.driver, resolution)?;
    let trigger_tim = match value("ExternalTrigConv") {
        None | Some("ADC_SOFTWARE_START") => 0,
        Some("ADC_EXTERNALTRIG_T3_TRGO" | "ADC_EXTERNALTRIGCONV_T3_TRGO") => 3,
        _ => return Err("only software start or TIM3 TRGO supported".into()),
    };
    if let Some(edge) = value("ExternalTrigConvEdge") {
        if !matches!(
            (trigger_tim, edge),
            (3, "ADC_EXTERNALTRIGCONVEDGE_RISING") | (0, "ADC_EXTERNALTRIGCONVEDGE_NONE")
        ) {
            return Err("trigger edge does not match conversion mode".into());
        }
    }
    let mut by_ch = BTreeMap::new();
    for pad in &d.pins {
        let ch = pins
            .get(pad)
            .and_then(|s| number(s))
            .ok_or("no ADC pin mapping")?;
        if by_ch.insert(ch, pad).is_some() {
            return Err("ambiguous physical ADC input".into());
        }
    }
    let entries: Vec<_> = args
        .iter()
        .filter_map(|(k, v)| Some((suffix(k, "Channel")?, *v)))
        .collect();
    for k in args.keys() {
        if let Some(t) = suffix(k, "Rank").or_else(|| suffix(k, "SamplingTime")) {
            if !t.is_empty() && !entries.iter().any(|(s, _)| *s == t) {
                return Err(format!("unmatched ADC field {k}"));
            }
        }
    }
    let mut ranks = BTreeMap::new();
    let compact = chip.compact_stm32();
    let fixed = compact
        && matches!(
            value("ScanConvMode"),
            Some("ADC_SCAN_SEQ_FIXED" | "ADC_SCAN_SEQ_FIXED_BACKWARD")
        );
    let mut selected = BTreeMap::new();
    let paths = crate::scan::internal(chip.clock_key(), &d.name);
    let channel = |s: &str| -> Result<(u8, Source), String> {
        let internal = match s {
            "ADC_CHANNEL_VREFINT" => Some((paths.vref, Source::Vrefint)),
            "ADC_CHANNEL_VBAT" => Some((paths.vbat, Source::Vbat)),
            "ADC_CHANNEL_TEMPSENSOR" => Some((paths.temperature, Source::Temperature)),
            "ADC_CHANNEL_TEMPSENSOR_ADC1" | "ADC_CHANNEL_TEMPSENSOR_ADC5"
                if chip.driver == "g474" && s.ends_with(&d.name) =>
            {
                Some((paths.temperature, Source::Temperature))
            }
            _ => None,
        };
        if let Some((n, source)) = internal {
            return n
                .map(|ch| (ch as u8, source))
                .ok_or_else(|| format!("unsupported {s} source on {}", d.name));
        }
        let n = s
            .strip_prefix("ADC_CHANNEL_")
            .and_then(|n| n.parse::<u8>().ok())
            .filter(|n| *n < if compact { 23 } else { 20 })
            .ok_or("unsupported ADC channel")?;
        Ok((n, Source::Pad))
    };
    if let Some(list) = value("SelectedChannel") {
        if !compact {
            return Err("SelectedChannel needs a reviewed sequencer".into());
        }
        for token in list.split('|') {
            let (ch, internal) = channel(token.trim())?;
            if selected.insert(ch, internal).is_some() {
                return Err("duplicate ADC channel selection".into());
            }
        }
    }
    if fixed {
        let mut times = BTreeMap::new();
        let explicit = !selected.is_empty();
        for (t, s) in &entries {
            let (ch, internal) = channel(s)?;
            if !matches!(
                value(&format!("Rank{t}")),
                None | Some("ADC_RANK_CHANNEL_NUMBER")
            ) || times.insert(ch, *t).is_some()
                || explicit && selected.get(&ch) != Some(&internal)
            {
                return Err("ADC fixed sequence conflicts with channel records".into());
            }
            selected.insert(ch, internal);
        }
        if selected.is_empty() || selected.len() > 16 {
            return Err("fixed ADC scan requires 1..16 selected channels".into());
        }
        let reverse = value("ScanConvMode") == Some("ADC_SCAN_SEQ_FIXED_BACKWARD");
        for (i, (&ch, &internal)) in selected.iter().enumerate() {
            let rank = if reverse { selected.len() - i } else { i + 1 };
            ranks.insert(rank, (ch, internal, times.get(&ch).copied().unwrap_or("")));
        }
    } else {
        if entries.is_empty() {
            match by_ch.len() {
                0 => return Ok(None),
                1 => {
                    ranks.insert(1, (*by_ch.keys().next().unwrap(), Source::Pad, ""));
                }
                _ => return Err("multiple ADC pins require explicit regular ranks".into()),
            }
        }
        for (t, s) in &entries {
            let (ch, internal) = channel(s)?;
            let rank = match value(&format!("Rank{t}")) {
                Some(v) => v
                    .strip_prefix("ADC_REGULAR_RANK_")
                    .unwrap_or(v)
                    .parse::<usize>()
                    .map_err(|_| "invalid ADC rank")?,
                None if entries.len() == 1 => 1,
                None => return Err("missing ADC rank".into()),
            };
            if !(1..=16).contains(&rank) || ranks.insert(rank, (ch, internal, *t)).is_some() {
                return Err("duplicate or out-of-range ADC rank".into());
            }
        }
        if !selected.is_empty()
            && (selected.len() != ranks.len()
                || ranks
                    .values()
                    .any(|(ch, internal, _)| selected.get(ch) != Some(internal)))
        {
            return Err("SelectedChannel and regular ranks differ. Confirm the active conversion list before enabling ADC".into());
        }
    }
    let count = ranks.len();
    if value("NbrOfConversion").is_some_and(|n| n.parse().ok() != Some(count))
        || count > 1
            && matches!(
                value("ScanConvMode"),
                Some("DISABLE" | "ADC_SCAN_DISABLE" | "0")
            )
    {
        return Err("rank count disagrees with scan configuration".into());
    }
    let mut order = vec![];
    let mut seq = Sequence {
        device: d.name.clone(),
        channels: vec![],
        sampling_codes: vec![],
        resolution,
        oversampling,
        sources: vec![],
        temperature: false,
        vbat: false,
        vrefint: false,
        trigger_tim,
        activated: d.settings.get("init") == Some(&1),
    };
    for idx in 1..=count {
        let &(ch, internal, t) = ranks.get(&idx).ok_or("non-contiguous ADC ranks")?;
        let raw = value(&format!("SamplingTime{t}"))
            .or_else(|| value("SamplingTime"))
            .or_else(|| compact.then(|| value("SamplingTimeCommon1")).flatten());
        let code = if let Some(raw) = raw {
            let v = match raw.strip_prefix("ADC_SAMPLINGTIME_COMMON_") {
                Some(n @ ("1" | "2")) => value(&format!("SamplingTimeCommon{n}"))
                    .ok_or("missing common ADC sampling time")?,
                _ => raw,
            };
            let s = v
                .strip_prefix("ADC_SAMPLETIME_")
                .ok_or("invalid ADC sample time")?;
            crate::scan::codes(chip.driver)
                .iter()
                .position(|c| *c == s)
                .ok_or("ADC sample time unavailable on this IP")? as u8
        } else {
            7
        };
        if seq.channels.contains(&ch) {
            return Err(format!("channel {ch} is repeated or has no matching pin"));
        }
        seq.sources.push(internal);
        if internal != Source::Pad {
            if code != 7 {
                return Err(format!(
                    "internal ADC input {ch} requires the longest sampling time"
                ));
            }
            seq.vrefint |= internal == Source::Vrefint;
            seq.temperature |= internal == Source::Temperature;
            seq.vbat |= internal == Source::Vbat;
            if paths.shared && seq.vbat && (seq.temperature || seq.vrefint) {
                return Err("VBAT shares a mux with temperature/VREFINT on this MCU".into());
            }
        } else {
            order.push(
                by_ch
                    .remove(&ch)
                    .ok_or_else(|| format!("channel {ch} is repeated or has no matching pin"))?
                    .clone(),
            )
        }
        seq.channels.push(ch);
        seq.sampling_codes.push(code);
    }
    if !by_ch.is_empty() {
        return Err("ADC pad missing from the regular sequence".into());
    }
    Ok(Some((seq, order)))
}

pub(super) fn apply(
    data: &Fields,
    out: &mut Import,
    devices: &mut BTreeMap<String, Device>,
    chip: &Chip,
) {
    for d in devices.values_mut().filter(|d| crate::scan::adc(&d.name)) {
        let active = d.settings.get("init") == Some(&1);
        let result = sequence(data, &out.hardware.pins, d, chip);
        let (seq, order) = match result {
            Ok(Some(pair)) => pair,
            Ok(None) if !active => continue,
            err => {
                let target = if active {
                    &mut out.conflicts
                } else {
                    &mut out.warnings
                };
                target.push(format!(
                    "{} {}",
                    d.name,
                    err.err().unwrap_or_else(|| "no mapped ADC channels".into())
                ));
                continue;
            }
        };
        if active {
            if seq.trigger_tim != 0
                && (d.settings.get("dma_rx") != Some(&1)
                    || data
                        .get("TIM3.MasterOutputTrigger")
                        .is_none_or(|(_, v)| v != "TIM_TRGO_UPDATE"))
            {
                out.conflicts.push(format!(
                    "{} requires TIM3 one-shot TRGO update and an ADC DMA assignment",
                    d.name
                ))
            }
            d.pins = order;
            d.settings.insert("scan".into(), 1);
            d.settings
                .insert("resolution".into(), seq.resolution.into());
            if let Some([ratio, shift]) = seq.oversampling {
                d.settings.insert("oversample".into(), ratio);
                d.settings.insert("oversample_shift".into(), shift);
            }
            if seq.trigger_tim != 0 {
                d.settings
                    .insert("trigger_tim".into(), seq.trigger_tim.into());
            }
            for (name, on) in [
                ("vrefint", seq.vrefint),
                ("temperature", seq.temperature),
                ("vbat", seq.vbat),
            ] {
                if on {
                    d.settings.insert(name.into(), 1);
                }
            }
            let explicit = !seq.sources.is_sorted();
            for (i, &ch) in seq.channels.iter().enumerate() {
                if explicit {
                    d.settings.insert(format!("rank_ch{ch}"), i as u32 + 1);
                }
                if seq.sources[i] == Source::Pad {
                    d.settings
                        .insert(format!("sample_ch{ch}"), seq.sampling_codes[i].into());
                }
            }
        }
        out.adc_sequences.push(seq);
    }
}

pub(super) fn crosscheck(data: &Fields, p: &mut Import, chip: &Chip) {
    let rates = p.hardware.clock_rates(chip).ok();
    let tim = p.hardware.devices.iter().any(|d| {
        d.name == "TIM3" && d.settings.get("init") == Some(&1) && d.settings.get("trgo") == Some(&1)
    });
    for seq in p.adc_sequences.iter().filter(|s| s.activated) {
        if seq.trigger_tim == 3 && !tim {
            p.conflicts
                .push(format!("{} needs enabled TIM3 one-shot TRGO", seq.device));
        }
        let Some((_, v)) = data.get(&format!("{}.ClockPrescaler", seq.device)) else {
            continue;
        };
        let matched = rates
            .as_ref()
            .and_then(|r| r.adc.get(&seq.device))
            .is_some_and(|a| {
                let kind = if matches!(a.source.as_str(), "PCLK1" | "PCLK2" | "HCLK") {
                    "SYNC_PCLK"
                } else {
                    "ASYNC"
                };
                v == &format!("ADC_CLOCK_{kind}_DIV{}", a.divisor)
            });
        if !matched || p.clock_review.status != "derived" {
            p.conflicts.push(format!(
                "{} {v} needs a matching ADC clock source and divider",
                seq.device
            ));
        }
    }
}

#[cfg(test)]
mod tests {
    use super::super::parse;
    const RECORDS:&str="Mcu.CPN=STM32F407VET6\nMcu.IP0=ADC1\nPC0.Signal=ADCx_IN10\nPA1.Signal=ADC12_IN1\nADC1.Channel-9\\#ChannelRegularConversion=ADC_CHANNEL_10\nADC1.Rank-9\\#ChannelRegularConversion=1\nADC1.SamplingTime-9\\#ChannelRegularConversion=ADC_SAMPLETIME_56CYCLES\nADC1.Channel-2#ChannelRegularConversion=ADC_CHANNEL_1\nADC1.Rank-2#ChannelRegularConversion=ADC_REGULAR_RANK_2\nADC1.SamplingTime-2#ChannelRegularConversion=ADC_SAMPLETIME_144CYCLES\nADC1.Channel-7#ChannelRegularConversion=ADC_CHANNEL_VREFINT\nADC1.Rank-7#ChannelRegularConversion=3\nADC1.NbrOfConversion=3\nADC1.Resolution=ADC_RESOLUTION_10B\nRCC.SYSCLKSource=HSI\nADC1.ClockPrescaler=ADC_CLOCK_SYNC_PCLK_DIV4";
    #[test]
    fn explicit_rank_and_sampling_beat_sorted_pins_and_record_id() {
        let preview = parse(RECORDS, None, &[]).unwrap();
        assert_eq!(preview.adc_sequences[0].channels, [10, 1, 17]);
        assert!(!preview.adc_sequences[0].activated);
        assert_eq!(preview.hardware.devices[0].settings.len(), 1);
        let p = parse(RECORDS, None, &["ADC1"]).unwrap();
        assert!(p.conflicts.is_empty(), "{:?}", p.conflicts);
        let d = &p.hardware.devices[0];
        assert_eq!(d.pins, ["PC0", "PA1"]);
        assert_eq!(d.settings["sample_ch10"], 3);
        assert_eq!(d.settings["sample_ch1"], 6);
        assert_eq!(d.settings["resolution"], 10);
        assert_eq!(d.settings["vrefint"], 1);
        assert_eq!(p.hardware.clock.as_ref().unwrap().options.adc_div, Some(4));
    }
    #[test]
    fn imports_only_unambiguous_regular_accumulation() {
        let src="Mcu.CPN=STM32G474RET6\nMcu.IP0=ADC1\nPA0.Signal=ADC1_IN1\nADC1.OversamplingMode=ENABLE\nADC1.Ratio=ADC_OVERSAMPLING_RATIO_128\nADC1.RightBitShift=ADC_RIGHTBITSHIFT_3\nADC1.TriggeredMode=ADC_TRIGGEREDMODE_SINGLE_TRIGGER\nADC1.OversamplingStopReset=ADC_REGOVERSAMPLING_CONTINUED_MODE";
        let preview = parse(src, None, &[]).unwrap();
        assert_eq!(preview.adc_sequences[0].oversampling, Some([128, 3]));
        assert!(!preview.hardware.devices[0]
            .settings
            .contains_key("oversample"));
        let g4 = parse(src, None, &["ADC1"]).unwrap();
        assert!(g4.conflicts.is_empty(), "{:?}", g4.conflicts);
        assert_eq!(g4.hardware.devices[0].settings["oversample"], 128);
        assert_eq!(g4.hardware.devices[0].settings["oversample_shift"], 3);
        let h7 = src
            .replace("G474RET6", "H743ZIT6")
            .replace("_IN1", "_INP16")
            .replace("ADC_OVERSAMPLING_RATIO_128", "53");
        let p = parse(&h7, None, &["ADC1"]).unwrap();
        assert!(p.conflicts.is_empty(), "{:?}", p.conflicts);
        assert_eq!(p.adc_sequences[0].oversampling, Some([53, 3]));
        for raw in [
            src.replace("SINGLE_TRIGGER", "MULTI_TRIGGER"),
            src.replace("CONTINUED", "RESUMED"),
            src.replace("RATIO_128", "RATIO_33"),
            src.replace("RATIO_128", "RATIO_1"),
            src.replace("BITSHIFT_3", "BITSHIFT_2"),
            src.replace("ADC1.RightBitShift", "ADC1.Unknown"),
            src.replace("ADC1.OversamplingMode", "ADC1.Unspecified"),
            src.replace("OversamplingMode=ENABLE", "OversamplingMode=typo"),
            format!("{src}\nADC1.EnableInjectedOversampling=ENABLE"),
        ] {
            assert!(
                !parse(&raw, None, &["ADC1"]).unwrap().conflicts.is_empty(),
                "{raw}"
            );
        }
    }
    #[test]
    fn reject_ambiguous_or_unrepresentable_adc_programs() {
        for raw in [
            RECORDS.replace("RANK_2", "RANK_1"),
            RECORDS.replace("=3\nADC1.Resolution", "=4\nADC1.Resolution"),
            RECORDS.replace("ADC_CHANNEL_1\n", "ADC_CHANNEL_2\n"),
            RECORDS.replace("56CYCLES", "8CYCLES"),
            format!("{RECORDS}\nADC1.ContinuousConvMode=ENABLE"),
            format!("{RECORDS}\nADC1.ExternalTrigConv=ADC_EXTERNALTRIG_T3_TRGO"),
            format!("{RECORDS}\nRCC.ADCPresc=RCC_ADCPCLK2_DIV2"),
            format!("{RECORDS}\nADC1.SingleDiff-2#ChannelRegularConversion=ADC_DIFFERENTIAL_ENDED"),
            format!("{RECORDS}\nMcu.IP1=ADC2\nADC2.Channel=ADC_CHANNEL_10"),
        ] {
            let p = parse(&raw, None, &["ADC1"]).unwrap();
            assert!(!p.conflicts.is_empty(), "{raw}");
        }
    }
    #[test]
    fn internal_sources_follow_exact_ranks_and_disallow_cross_part_aliases() {
        let raw="Mcu.CPN=STM32F407VET6\nMcu.IP0=ADC1\nPA1.Signal=ADC12_IN1\nADC1.Channel-0#ChannelRegularConversion=ADC_CHANNEL_TEMPSENSOR\nADC1.Rank-0#ChannelRegularConversion=1\nADC1.Channel-1#ChannelRegularConversion=ADC_CHANNEL_1\nADC1.Rank-1#ChannelRegularConversion=2\nADC1.SamplingTime-1#ChannelRegularConversion=ADC_SAMPLETIME_56CYCLES\nADC1.Channel-3#ChannelRegularConversion=ADC_CHANNEL_VBAT\nADC1.Rank-3#ChannelRegularConversion=3\nADC1.NbrOfConversion=3";
        let p = parse(raw, None, &["ADC1"]).unwrap();
        assert!(p.conflicts.is_empty(), "{:?}", p.conflicts);
        let d = &p.hardware.devices[0];
        assert_eq!(p.adc_sequences[0].channels, [16, 1, 18]);
        assert_eq!(d.settings["temperature"], 1);
        assert_eq!(d.settings["vbat"], 1);
        assert_eq!(d.settings["rank_ch16"], 1);
        assert_eq!(d.settings["rank_ch1"], 2);
        assert_eq!(d.settings["sample_ch1"], 3);
        assert!(!d.settings.contains_key("sample_ch16"));
        for bad in [
            format!("{raw}\nADC1.SamplingTime-0#ChannelRegularConversion=ADC_SAMPLETIME_56CYCLES"),
            raw.replace("TEMPSENSOR", "TEMPSENSOR_ADC5"),
            raw.replace("VBAT", "TEMPSENSOR"),
            raw.replace("F407VET6", "F411RET6")
                .replace("ADC12_IN1", "ADC1_IN1"),
        ] {
            let p = parse(&bad, None, &["ADC1"]).unwrap();
            assert!(
                !p.conflicts.is_empty() && p.adc_sequences.is_empty(),
                "{bad}"
            );
        }
    }
    #[test]
    fn compact_fixed_bitmap_and_ambiguous_cube_selection() {
        let raw="Mcu.CPN=STM32G071KBT6\nMcu.IP0=ADC1\nPA3.Signal=ADC1_IN3\nADC1.ScanConvMode=ADC_SCAN_SEQ_FIXED\nADC1.SelectedChannel=ADC_CHANNEL_VREFINT|ADC_CHANNEL_3\nADC1.SamplingTimeCommon1=ADC_SAMPLETIME_160CYCLES_5\nRCC.SYSCLKSource=HSI\nADC1.ClockPrescaler=ADC_CLOCK_SYNC_PCLK_DIV2";
        let p = parse(raw, None, &["ADC1"]).unwrap();
        assert!(p.conflicts.is_empty(), "{:?}", p.conflicts);
        let seq = &p.adc_sequences[0];
        assert_eq!(seq.channels, [3, 13]);
        assert_eq!(seq.sampling_codes, [7, 7]);
        assert!(seq.vrefint);
        let inconsistent=raw.replace("ADC1.ScanConvMode=ADC_SCAN_SEQ_FIXED","ADC1.Channel-0#ChannelRegularConversion=ADC_CHANNEL_VREFINT\nADC1.Rank-0#ChannelRegularConversion=1");
        let p = parse(&inconsistent, None, &["ADC1"]).unwrap();
        assert!(p.conflicts.iter().any(|m| m.contains("SelectedChannel")));
        assert!(p.adc_sequences.is_empty());
        let p = parse(
            &raw.replace("ADC_SCAN_SEQ_FIXED", "ADC_SCAN_SEQ_FIXED_BACKWARD"),
            None,
            &["ADC1"],
        )
        .unwrap();
        assert!(p.conflicts.is_empty(), "{:?}", p.conflicts);
        assert_eq!(p.adc_sequences[0].channels, [13, 3]);
        let d = &p.hardware.devices[0];
        assert_eq!((d.settings["rank_ch13"], d.settings["rank_ch3"]), (1, 2));
        assert!(!d.settings.contains_key("sample_ch13"));
    }
    #[test]
    fn compact_fixed_backward_high_analog_and_async_prescaler() {
        let raw="Mcu.CPN=STM32C031C6T6\nMcu.IP0=ADC1\nPB12.Signal=ADC1_IN22\nPA2.Signal=ADC1_IN2\nADC1.ScanConvMode=ADC_SCAN_SEQ_FIXED_BACKWARD\nADC1.SelectedChannel=ADC_CHANNEL_2|ADC_CHANNEL_22\nADC1.SamplingTimeCommon1=ADC_SAMPLETIME_19CYCLES_5\nADC1.ClockPrescaler=ADC_CLOCK_ASYNC_DIV2\nRCC.SYSCLKSource=HSI";
        let p = parse(raw, None, &["ADC1"]).unwrap();
        assert!(p.conflicts.is_empty(), "{:?}", p.conflicts);
        assert_eq!(p.adc_sequences[0].channels, [22, 2]);
        assert_eq!(p.adc_sequences[0].sampling_codes, [4, 4]);
        let c = crate::chip::profile("STM32C031C6T6").unwrap();
        let a = &p.hardware.clock_rates(c).unwrap().adc["ADC1"];
        assert_eq!(
            (a.source.as_str(), a.hz, a.control),
            ("SYSCLK", 6_000_000, 4)
        );
    }
    #[test]
    fn family_sampling_and_shared_pad() {
        for (part, adc, pad, name, sample, expect) in [
            ("STM32F103C8T6", "ADC2", "PA0", "ADC12_IN0", "13CYCLES_5", 2),
            ("STM32G474RET6", "ADC1", "PA0", "ADC1_IN1", "247CYCLES_5", 6),
            (
                "STM32H743ZIT6",
                "ADC1",
                "PA0",
                "ADC1_INP16",
                "810CYCLES_5",
                7,
            ),
        ] {
            let p=parse(&format!("Mcu.CPN={part}\nMcu.IP0={adc}\n{pad}.Signal={name}\n{adc}.SamplingTime=ADC_SAMPLETIME_{sample}"),None,&[adc]).unwrap();
            assert!(p.conflicts.is_empty(), "{p:?}");
            assert_eq!(p.adc_sequences[0].sampling_codes, [expect])
        }
    }
    #[test]
    fn dma_and_trigger_require_activated_one_shot_owner() {
        let raw=format!("{RECORDS}\nMcu.IP1=TIM3\nTIM3.OnePulseMode=TIM_OPMODE_SINGLE\nTIM3.MasterOutputTrigger=TIM_TRGO_UPDATE\nTIM3.Period=15999\nADC1.ExternalTrigConv=ADC_EXTERNALTRIGCONV_T3_TRGO\nADC1.ExternalTrigConvEdge=ADC_EXTERNALTRIGCONVEDGE_RISING\nDma.ADC1.0.Instance=DMA2_Stream0\nDma.ADC1.0.Channel=DMA_CHANNEL_0");
        let p = parse(&raw, None, &["ADC1", "TIM3"]).unwrap();
        assert!(p.conflicts.is_empty(), "{p:?}");
        assert_eq!(p.hardware.devices[0].settings["trigger_tim"], 3);
        assert_eq!(p.hardware.devices[1].settings["trgo"], 1);
        assert!(!parse(&raw, None, &["ADC1"]).unwrap().conflicts.is_empty());
    }
}

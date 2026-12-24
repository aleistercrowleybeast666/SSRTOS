//! Resolve CubeMX mode-qualified parameters to capture endpoints, not
//! necessarily the pin number. Two channels can observe the same TI input.
use super::Fields;
use crate::Device;
use std::collections::BTreeMap;

#[derive(Clone, Copy, PartialEq)]
enum Role {
    Pwm,
    Compare,
    Capture(u8),
}
#[derive(Default)]
struct Channel<'a> {
    role: Option<Role>,
    options: BTreeMap<&'static str, &'a str>,
}
fn id(text: &str) -> Option<u8> {
    match text.as_bytes().first() {
        Some(n @ b'1'..=b'4') if !text.as_bytes().get(1).is_some_and(u8::is_ascii_digit) => {
            Some(*n - b'0')
        }
        _ => None,
    }
}
fn parse_role(raw: &str, default: Option<u8>) -> Option<(u8, Role)> {
    let lower = raw.to_ascii_lowercase().replace([' ', '_'], "");
    for (prefix, role) in [
        ("pwmgeneration", Role::Pwm),
        ("pwmchannel", Role::Pwm),
        ("outputcompare", Role::Compare),
        ("inputcapture", Role::Capture(0)),
        ("inputchannel", Role::Capture(0)),
    ] {
        let Some((_, suffix)) = lower.split_once(prefix) else {
            continue;
        };
        let n = id(suffix).or(default)?;
        if let Role::Capture(_) = role {
            let source = match suffix.split_once("from") {
                Some((_, v)) => v
                    .strip_prefix("ti")
                    .and_then(|s| if s.len() == 1 { id(s) } else { None })
                    .unwrap_or(0),
                None => n,
            };
            return Some((n, Role::Capture(source)));
        }
        return Some((n, role));
    }
    None
}
fn record_slot(slot: &mut Channel, role: Role, notes: &mut Vec<&'static str>) {
    if slot.role.replace(role).is_some_and(|v| v != role) {
        notes.push("conflicting timer channel assignments");
    }
}
fn aliases(name: &str) -> Option<(&'static str, Option<u8>)> {
    for field in [
        "ICPolarity",
        "ICPrescaler",
        "ICFilter",
        "ICSelection",
        "OCPolarity",
        "OCNPolarity",
        "OCMode",
    ] {
        if name == field || field == "OCMode" && name == "OCMode_PWM" {
            return Some((field, None));
        }
        for n in 1..=4 {
            if name == format!("{field}_{n}")
                || name == format!("{field}_CH{n}")
                || name == format!("{}{}{}", &field[..2], n, &field[2..])
            {
                return Some((field, Some(n)));
            }
        }
    }
    None
}
pub(super) fn mapped(key: &str) -> bool {
    let (name, mode) = key.split_once('-').unwrap_or((key, ""));
    let indexed = !mode.is_empty() && parse_role(mode, None).is_some();
    name == "Channel" && indexed || aliases(name).is_some() && (mode.is_empty() || indexed)
}
fn set(d: &mut Device, key: &str, bit: u32) {
    *d.settings.entry(key.into()).or_default() |= bit
}

fn input(
    d: &mut Device,
    n: u8,
    source: u8,
    c: &Channel,
    encoder: bool,
    driver: &str,
    notes: &mut Vec<&'static str>,
) -> u32 {
    let bit = 1 << (n - 1);
    let pair = 1 + ((n - 1) ^ 1);
    let indirect = source == pair;
    if source != n && !indirect {
        notes.push("input capture requires direct or paired TI without remap or TRC");
        return 0;
    }
    if indirect {
        set(d, "indirect", bit)
    }
    match c.options.get("ICSelection").copied() {
        None => (),
        Some("TIM_ICSELECTION_DIRECTTI") if !indirect => (),
        Some("TIM_ICSELECTION_INDIRECTTI") if indirect => (),
        _ => notes.push("ICSelection conflicts with the declared timer source"),
    }
    match c.options.get("ICPolarity").copied() {
        None | Some("TIM_INPUTCHANNELPOLARITY_RISING" | "TIM_ICPOLARITY_RISING") => (),
        Some("TIM_INPUTCHANNELPOLARITY_FALLING" | "TIM_ICPOLARITY_FALLING") => {
            set(d, "falling", bit)
        }
        Some("TIM_INPUTCHANNELPOLARITY_BOTHEDGE" | "TIM_ICPOLARITY_BOTHEDGE")
            if !encoder && driver != "f103" =>
        {
            set(d, "both_edges", bit)
        }
        _ => notes.push("unsupported timer input polarity for this mode or IP"),
    }
    if let Some(value) = c.options.get("ICFilter") {
        match value
            .strip_prefix("0x")
            .map(|v| u32::from_str_radix(v, 16))
            .unwrap_or_else(|| value.parse::<u32>())
        {
            Ok(0) => (),
            Ok(f @ 1..=15) => set(d, &format!("ic{n}_filter"), f),
            _ => notes.push("unresolved input filter"),
        }
    }
    if let Some(value) = c.options.get("ICPrescaler") {
        match value
            .strip_prefix("TIM_ICPSC_DIV")
            .and_then(|v| v.parse::<u32>().ok())
        {
            Some(1) => (),
            Some(div @ (2 | 4 | 8)) if !encoder => set(d, &format!("ic{n}_div"), div),
            _ => notes.push("unsupported input event prescaler"),
        }
    }
    1 << (source - 1)
}
fn output(d: &mut Device, bit: u32, c: &Channel, role: Role, notes: &mut Vec<&'static str>) {
    for (setting, key) in [
        ("active_low", "OCPolarity"),
        ("n_active_low", "OCNPolarity"),
    ] {
        match c.options.get(key).copied() {
            Some("TIM_OCPOLARITY_LOW" | "TIM_OCNPOLARITY_LOW") => set(d, setting, bit),
            Some("TIM_OCPOLARITY_HIGH" | "TIM_OCNPOLARITY_HIGH") | None => (),
            _ => notes.push("unsupported output polarity"),
        }
    }
    match (role, c.options.get("OCMode").copied()) {
        (Role::Compare, Some("TIM_OCMODE_TOGGLE")) => set(d, "compare", bit),
        (Role::Pwm, None | Some("TIM_OCMODE_PWM1")) => set(d, "pwm", bit),
        (Role::Pwm, Some("TIM_OCMODE_PWM2")) => {
            set(d, "pwm", bit);
            set(d, "pwm2", bit)
        }
        _ => notes.push("only toggle output compare and PWM1 or PWM2 are mapped"),
    }
}

pub(super) fn collect(
    data: &Fields,
    d: &mut Device,
    driver: &str,
    encoder: bool,
    pins: &BTreeMap<String, String>,
    notes: &mut Vec<&'static str>,
) -> bool {
    let mut slots: [Channel; 4] = Default::default();
    let mut present = 0u32;
    let mut negative = 0u32;
    let prefix = format!("{}_CH", d.name);
    for pad in &d.pins {
        let Some(s) = pins.get(pad).and_then(|name| name.strip_prefix(&prefix)) else {
            notes.push("timer pin needs an explicit channel");
            continue;
        };
        let Some(n) = id(s) else {
            notes.push("unsupported channel number");
            continue;
        };
        if s.ends_with('N') {
            negative |= 1 << (n - 1)
        } else {
            present |= 1 << (n - 1)
        }
    }
    if negative != 0 {
        set(d, "complementary", negative)
    }
    let pre = format!("{}.", d.name);
    let link = format!("SH.S_{}", prefix);
    let mut fields = vec![];
    for (k, (_, v)) in data {
        if let Some(suffix) = k.strip_prefix(&link) {
            let Some(pin) = id(suffix) else { continue };
            if suffix.as_bytes().get(1) == Some(&b'N') {
                continue;
            }
            for token in v.split(';') {
                if let Some((ch, role)) = parse_role(token, Some(pin)) {
                    record_slot(&mut slots[usize::from(ch - 1)], role, notes);
                }
            }
        } else if let Some(field) = k.strip_prefix(&pre) {
            let (name, qual) = field.split_once('-').unwrap_or((field, ""));
            let declared = if name.starts_with("Channel") {
                v.strip_prefix("TIM_CHANNEL_").and_then(id)
            } else {
                None
            };
            let target = parse_role(qual, declared);
            if let Some((ch, role)) = target {
                if declared.is_some_and(|n| ch != n) {
                    notes.push("TIM_CHANNEL number conflicts with selected role")
                }
                record_slot(&mut slots[usize::from(ch - 1)], role, notes);
            } else if name.starts_with("Channel") && !qual.is_empty() {
                notes.push("unrecognized timer channel mode");
            }
            if let Some((prop, n)) = aliases(name) {
                let explicit = target.map(|r| r.0);
                if n.is_some() && explicit.is_some() && n != explicit {
                    notes.push("indexed property conflicts with channel role")
                }
                fields.push((prop, n.or(explicit), v.as_str()));
            }
        }
    }
    for (name, index, value) in fields {
        let i = if let Some(n) = index {
            usize::from(n - 1)
        } else {
            let mut candidates = slots
                .iter()
                .enumerate()
                .filter(|(_, c)| match c.role {
                    Some(Role::Capture(_)) => name.starts_with("IC"),
                    Some(Role::Compare | Role::Pwm) => name.starts_with("OC"),
                    None => false,
                })
                .map(|(i, _)| i);
            let first = candidates.next();
            if candidates.next().is_some() || encoder {
                notes.push("ambiguous unindexed timer channel property");
                continue;
            }
            first.unwrap_or(0)
        };
        if slots[i]
            .options
            .insert(name, value)
            .is_some_and(|old| old != value)
        {
            notes.push("conflicting timer channel property aliases")
        }
    }
    let mut required = 0u32;
    for (i, c) in slots.iter().enumerate() {
        let n = i as u8 + 1;
        let bit = 1 << i;
        let role = if encoder && i < 2 {
            if c.role.is_some_and(|r| r != Role::Capture(n)) {
                notes.push("encoder inputs conflict with selected role");
            }
            Some(Role::Capture(n))
        } else {
            c.role
        };
        let Some(role) = role else {
            if !c.options.is_empty() {
                notes.push("property without a matching timer role")
            }
            continue;
        };
        if c.options
            .keys()
            .any(|s| s.starts_with("IC") != matches!(role, Role::Capture(_)))
        {
            notes.push("input and output channel properties cannot be mixed")
        }
        match role {
            Role::Capture(src) => {
                if !encoder {
                    set(d, "capture", bit)
                }
                required |= input(d, n, src, c, encoder, driver, notes);
            }
            role => {
                output(d, bit, c, role, notes);
                required |= bit;
            }
        }
    }
    if present != required || negative & !d.settings.get("pwm").copied().unwrap_or(0) != 0 {
        if !d.route_timer(driver) && present == 1 && required == 0 && negative == 0 {
            return true;
        }
        notes.push(
            "review channel role, physical TI inputs or complementary output before enabling",
        );
    }
    false
}

#[cfg(test)]
mod tests {
    use crate::ioc::parse;
    const CASE: &str = r#"Mcu.CPN=STM32F407VET6
RCC.SYSCLKSource=RCC_SYSCLKSOURCE_HSI
PA6.Signal=S_TIM3_CH1
PB0.Signal=S_TIM3_CH3
PB1.Signal=S_TIM3_CH4
SH.S_TIM3_CH1.0=TIM3_CH1,Input_Capture1_from_TI1
SH.S_TIM3_CH1.1=TIM3_CH1,Input_Capture2_from_TI1
SH.S_TIM3_CH3.0=TIM3_CH3,PWM Generation3 CH3
SH.S_TIM3_CH4.0=TIM3_CH4,PWM Generation4 CH4
TIM3.Prescaler=15
TIM3.Period=999
TIM3.Channel-Input_Capture1_from_TI1=TIM_CHANNEL_1
TIM3.Channel-Input_Capture2_from_TI1=TIM_CHANNEL_2
TIM3.ICFilter-Input_Capture1_from_TI1=2
TIM3.ICFilter-Input_Capture2_from_TI1=12
TIM3.ICPrescaler-Input_Capture1_from_TI1=TIM_ICPSC_DIV2
TIM3.ICPrescaler-Input_Capture2_from_TI1=TIM_ICPSC_DIV4
TIM3.ICPolarity-Input_Capture2_from_TI1=TIM_INPUTCHANNELPOLARITY_FALLING
TIM3.ICSelection-Input_Capture2_from_TI1=TIM_ICSELECTION_INDIRECTTI
TIM3.OCMode_PWM-PWM\ Generation4\ CH4=TIM_OCMODE_PWM2
TIM3.OCPolarity_3=TIM_OCPOLARITY_LOW
"#;
    #[test]
    fn mixed_capture_keeps_pin_and_endpoint_independent() {
        let imported = parse(CASE, None, &["TIM3"]).unwrap();
        assert!(imported.conflicts.is_empty(), "{:?}", imported.conflicts);
        let d = &imported.hardware.devices[0];
        assert_eq!(d.pins, ["PA6", "PB0", "PB1"]);
        for (name, value) in [
            ("capture", 3),
            ("indirect", 2),
            ("falling", 2),
            ("ic1_div", 2),
            ("ic2_div", 4),
            ("ic1_filter", 2),
            ("ic2_filter", 12),
            ("pwm", 12),
            ("pwm2", 8),
            ("active_low", 4),
            ("period_us", 1000),
        ] {
            assert_eq!(d.settings[name], value, "{name}");
        }
        for (old, new) in [
            ("TIM_CHANNEL_1", "TIM_CHANNEL_2"),
            ("=TIM_ICPSC_DIV4", "=TIM_ICPSC_DIV3"),
            ("=TIM_INPUTCHANNELPOLARITY_FALLING", "=EXTERNAL"),
            ("TIM_OCMODE_PWM2", "TIM_OCMODE_RETRIGERRABLE_OPM2"),
            ("TIM_ICSELECTION_INDIRECTTI", "TIM_ICSELECTION_DIRECTTI"),
            ("=12", "=16"),
            ("Capture2_from_TI1", "Capture2_from_TI4"),
            ("Capture2_from_TI1", "Capture2_from_TRC"),
            ("=12", "=12\nTIM3.ICFilter_2=3"),
            ("=12", "=12\nTIM3.ICFilter=12"),
        ] {
            let raw = CASE.replace(old, new);
            assert!(
                !parse(&raw, None, &["TIM3"]).unwrap().conflicts.is_empty(),
                "{new}"
            );
            let inactive = parse(&raw, None, &[]).unwrap();
            assert!(inactive.conflicts.is_empty() && !inactive.warnings.is_empty());
        }
        let both = CASE.replace("FALLING", "BOTHEDGE");
        let p = parse(&both, None, &["TIM3"]).unwrap();
        assert!(p.conflicts.is_empty());
        assert_eq!(p.hardware.devices[0].settings["both_edges"], 2);
        assert!(
            !parse(&both.replace("F407VET6", "F103C8T6"), None, &["TIM3"])
                .unwrap()
                .conflicts
                .is_empty()
        );
    }
    #[test]
    fn different_encoder_filters_preserve_position_edges() {
        let s="Mcu.CPN=STM32G474RET6\nPA6.Signal=S_TIM3_CH1\nPA7.Signal=S_TIM3_CH2\nTIM3.EncoderMode=TIM_ENCODERMODE_TI12\nTIM3.IC1Filter=8\nTIM3.IC2Filter=3\nTIM3.IC2Polarity=TIM_ICPOLARITY_FALLING";
        let p = parse(s, None, &["TIM3"]).unwrap();
        assert!(p.conflicts.is_empty());
        let settings = &p.hardware.devices[0].settings;
        assert_eq!(
            (
                settings["ic1_filter"],
                settings["ic2_filter"],
                settings["falling"]
            ),
            (8, 3, 2)
        );
        for extra in [
            "IC1Filter_CH1=8\nTIM3.ICPrescaler_2=TIM_ICPSC_DIV2",
            "IC2Selection=TIM_ICSELECTION_INDIRECTTI",
            "IC1Polarity=TIM_ICPOLARITY_BOTHEDGE",
        ] {
            assert!(!parse(&format!("{s}\nTIM3.{extra}"), None, &["TIM3"])
                .unwrap()
                .conflicts
                .is_empty());
        }
    }
}

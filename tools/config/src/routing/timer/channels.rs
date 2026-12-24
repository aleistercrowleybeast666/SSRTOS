//! Optional TIM input paths. In the extended form one nibble per channel
//! replaces the shared filter and the freed field selects paired TI inputs.
use super::{wave, Device};

const FILTER: [&str; 4] = ["ic1_filter", "ic2_filter", "ic3_filter", "ic4_filter"];
const PRESCALE: [&str; 4] = ["ic1_div", "ic2_div", "ic3_div", "ic4_div"];

pub(super) fn option(key: &str) -> bool {
    matches!(key, "both_edges" | "indirect" | "pwm2")
        || FILTER.contains(&key)
        || PRESCALE.contains(&key)
}
impl Device {
    pub fn extended_timer(&self) -> bool {
        self.settings.keys().any(|k| option(k))
    }
}
pub(super) fn pads(d: &Device, inputs: u32) -> u32 {
    let indirect = d.settings.get("indirect").copied().unwrap_or(0) & inputs;
    (inputs & !indirect) | ((indirect & 5) << 1) | ((indirect & 10) >> 1)
}
pub(super) fn extend(
    d: &Device,
    driver: &str,
    count: u32,
    words: &mut [u32; 6],
) -> Result<(), &'static str> {
    if !d.extended_timer() {
        return Ok(());
    }
    let get = |k: &str| d.settings.get(k).copied().unwrap_or(0);
    let pwm2 = get("pwm2");
    let both = get("both_edges");
    let indirect = get("indirect");
    let capture = get("capture");
    let encoder = get("encoder") == 1;
    let inputs = if encoder { 3 } else { capture };
    if pwm2 & !get("pwm") != 0 {
        return Err("pwm2 must be a subset of the PWM output mask");
    }
    if both & !capture != 0 || both & get("falling") != 0 || (both != 0 && driver == "f103") {
        return Err("both_edges needs capture channels without falling on a TIM supporting CCxNP (not F103)");
    }
    let sources = pads(d, inputs);
    if indirect & !capture != 0
        || sources >= (1 << count)
        || sources & (get("pwm") | get("compare")) != 0
    {
        return Err("indirect needs the paired physical TI input, without conflicting outputs");
    }
    let mut filters = 0u32;
    let mut prescalers = 0u32;
    for i in 0..4 {
        let div = d.settings.get(PRESCALE[i]);
        let filter = d.settings.get(FILTER[i]);
        if filter.is_some() && inputs & (1 << i) == 0 || div.is_some() && capture & (1 << i) == 0 {
            return Err(
                "icN_filter needs a capture or encoder input and icN_div needs a capture channel",
            );
        }
        if inputs & (1 << i) == 0 {
            continue;
        }
        let f = filter.copied().unwrap_or_else(|| get("input_filter"));
        if f > 15 {
            return Err("icN_filter must fit ICxF (0..15)");
        }
        let n = match div.copied().unwrap_or(1) {
            1 => 0,
            2 => 1,
            4 => 2,
            8 => 3,
            _ => return Err("icN_div is the capture event divider 1, 2, 4 or 8"),
        };
        filters |= f << (4 * i);
        prescalers |= n << (2 * i);
    }
    words[3] |= filters << 16;
    words[4] = (words[4] & !(15 << 8)) | wave::CHANNELS | (indirect << 8) | (both << 12);
    // Encoder input selection and PWM mode are mutually exclusive.
    words[5] |= (pwm2 << 16) | (prescalers << 24);
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::super::words;
    fn plan(driver: &str, instance: &str, options: &str) -> Result<[u32; 6], &'static str> {
        let d =
            toml::from_str(&format!("name='{instance}'\nsettings={{init=1,{options}}}")).unwrap();
        words(&d, driver, 16_000_000)
    }
    #[test]
    fn independent_filter_and_event_divisions_follow_capture_endpoints() {
        for i in 0..4 {
            let bit = 1 << i;
            for (code, div) in [1, 2, 4, 8].into_iter().enumerate() {
                for filter in 0..16 {
                    let c = i + 1;
                    let spec = format!(
                        "capture={bit},both_edges={bit},ic{c}_div={div},ic{c}_filter={filter}"
                    );
                    let w = plan("h743", "TIM4", &spec).unwrap();
                    assert_eq!(w[3] >> 16, filter << (i * 4));
                    assert_eq!(w[4] >> 12 & 15, bit);
                    assert_eq!(w[5] >> 24, (code as u32) << (i * 2));
                }
            }
        }
        let w = plan(
            "f103",
            "TIM3",
            "capture=15,input_filter=8,ic2_filter=0,ic3_filter=4,indirect=10",
        )
        .unwrap();
        assert_eq!(w[3] >> 16, 0x8408);
        assert_eq!(w[4] >> 8 & 15, 10);
        assert!(plan("f103", "TIM3", "capture=2,both_edges=2").is_err());
        assert!(plan("f407", "TIM10", "capture=1,indirect=1").is_err());
        for spec in [
            "pwm=1,pwm2=2",
            "capture=1,both_edges=2",
            "capture=1,falling=1,both_edges=1",
            "capture=1,indirect=1,pwm=2",
            "capture=2,ic1_filter=13",
            "capture=1,ic1_filter=16",
            "capture=1,ic1_div=3",
            "encoder=1,ic2_div=2",
            "capture=1,ic2_div=0",
            "encoder=1,indirect=1",
            "encoder=1,both_edges=3",
            "capture=1,ic1_div=0",
        ] {
            assert!(plan("f407", "TIM4", spec).is_err(), "{spec}");
        }
    }
}

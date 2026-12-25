//! TIM1/2/3/4/8 configuration. Output and input endpoints use the same
//! physical channel numbering as the STM32 manuals.
use crate::{hardware::ResolvedPin, Device, Hardware, Project};
use ss_stm32::wave;
mod channels;
mod period;

pub fn timer(name: &str) -> bool {
    matches!(
        name,
        "TIM1"
            | "TIM2"
            | "TIM3"
            | "TIM4"
            | "TIM5"
            | "TIM6"
            | "TIM7"
            | "TIM8"
            | "TIM9"
            | "TIM10"
            | "TIM11"
            | "TIM12"
            | "TIM13"
            | "TIM14"
            | "TIM15"
            | "TIM16"
            | "TIM17"
            | "TIM20"
    )
}
pub fn timer_setting(key: &str) -> bool {
    channels::option(key)
        || matches!(
            key,
            "period_us"
                | "period_ns"
                | "frequency_hz"
                | "period_counts"
                | "pwm"
                | "capture"
                | "compare"
                | "encoder"
                | "one_pulse"
                | "trgo"
                | "falling"
                | "input_filter"
                | "complementary"
                | "deadtime_ticks"
                | "clock_divider"
                | "counter_mode"
                | "prescaler"
                | "repetition"
                | "active_low"
                | "n_active_low"
                | "encoder_input"
        )
}
impl Project {
    pub fn has_timer_routes(&self) -> bool {
        self.chip().is_ok_and(|c| {
            self.hardware
                .devices
                .iter()
                .any(|d| timer(&d.name) && d.routed(c.driver))
        })
    }
    pub fn has_capture(&self) -> bool {
        self.hardware.devices.iter().any(|d| {
            timer(&d.name)
                && d.settings.get("init") == Some(&1)
                && d.settings.get("capture").is_some_and(|v| *v != 0)
        })
    }
}

impl Device {
    pub fn route_timer(&self, driver: &str) -> bool {
        if !timer(&self.name) {
            return false;
        }
        if matches!(driver, "c031" | "c071" | "g071") {
            return true;
        }
        let (old, pin) = if matches!(driver, "f103" | "f407") {
            ("TIM2", "PA0")
        } else {
            ("TIM1", "PA8")
        };
        self.name != old
            || self.pins.iter().any(|p| p != pin)
            || self
                .settings
                .keys()
                .any(|k| k != "period_us" && timer_setting(k))
    }
    pub(crate) fn timer_pads(
        &self,
        hw: &Hardware,
        driver: &str,
        pins: &mut [ResolvedPin],
    ) -> Result<(), &'static str> {
        let get = |k: &str| self.settings.get(k).copied().unwrap_or(0);
        let mut seen = 0;
        let mut inv = 0;
        let enc = get("encoder") != 0;
        let inputs = if enc { 3 } else { get("capture") };
        let inputs = channels::pads(self, inputs);
        let required = inputs | get("pwm") | get("compare");
        for (name, pin) in self.pins.iter().zip(pins) {
            let signal = hw.pins.get(name).ok_or("unbound timer pin")?;
            let ch = signal
                .strip_prefix(&format!("{}_CH", self.name))
                .ok_or("invalid timer signal")?;
            let n = ch
                .trim_end_matches('N')
                .parse::<u8>()
                .ok()
                .filter(|v| (1..=4).contains(v))
                .ok_or("invalid timer channel")?;
            let bit = 1 << (n - 1);
            let neg = ch.ends_with('N');
            let mask = if neg { &mut inv } else { &mut seen };
            if *mask & bit != 0 {
                return Err("duplicate pin for a single timer channel");
            }
            *mask |= bit;
            if driver == "f103" {
                // F1 has no MODER/AFR. Input TI pins are floating inputs,
                // while timer outputs are AF push-pull (logical mode 4).
                pin.mode = if inputs & bit != 0 { 0 } else { 4 };
            }
        }
        if required != seen || get("complementary") != inv {
            return Err("timer pins must match every channel and complementary mask exactly");
        }
        Ok(())
    }
}

/// Decode the piecewise DTG field without rounding unrepresentable requests.
pub fn dead_ticks(code: u8) -> u32 {
    let c = u32::from(code);
    match c {
        0..=127 => c,
        128..=191 => (64 + (c & 63)) * 2,
        192..=223 => (32 + (c & 31)) * 8,
        _ => (32 + (c & 31)) * 16,
    }
}

pub(super) fn words(d: &Device, driver: &str, hz: u32) -> Result<[u32; 6], &'static str> {
    let get = |key: &str| d.settings.get(key).copied().unwrap_or(0);
    let id = d.name.as_str();
    let adv = matches!(id, "TIM1" | "TIM8" | "TIM15" | "TIM16" | "TIM17" | "TIM20");
    let count = match id {
        "TIM6" | "TIM7" => 0,
        "TIM10" | "TIM11" | "TIM13" | "TIM14" | "TIM16" | "TIM17" => 1,
        "TIM9" | "TIM12" | "TIM15" => 2,
        _ => 4u32,
    };
    let limit = if matches!(id, "TIM2" | "TIM5") && driver != "f103" {
        u32::MAX
    } else if get("encoder") == 1 || get("period_counts") != 0 && get("pwm") | get("compare") == 0 {
        65536
    } else {
        65535
    };
    let (pwm, compare, capture, enc) = (get("pwm"), get("compare"), get("capture"), get("encoder"));
    let one = get("one_pulse");
    let n = get("complementary");
    let dead = get("deadtime_ticks");
    let divisor = d.settings.get("clock_divider").copied().unwrap_or(1);
    let ckd = match divisor {
        1 => 0,
        2 => 1,
        4 => 2,
        _ => return Err("clock_divider must be 1, 2 or 4"),
    };
    let repeat = get("repetition");
    let counter = get("counter_mode");
    let main_low = get("active_low");
    let neg_low = get("n_active_low");
    let encoder_input = d.settings.get("encoder_input").copied().unwrap_or(3);
    let edge = get("falling");
    let filter = get("input_filter");
    let inputs = if enc != 0 { 3 } else { capture };
    let automatic = period::solve(d, hz, limit, counter >= 2)?;
    if get("internal_pwm") != 0
        || enc > 1
        || one > 1
        || pwm | compare | capture > 15
        || pwm & compare != 0
        || (pwm | compare) & capture != 0
        || edge & !inputs != 0
        || filter > 15
        || (filter != 0 && inputs == 0)
    {
        return Err("timer channel masks must be disjoint bits 0..3. Use input filter 0..15 and falling for inputs only");
    }
    if (pwm | compare | inputs) >= (1 << count)
        || main_low & !(pwm | compare) != 0
        || neg_low & !n != 0
    {
        return Err("timer channel unavailable or output polarity does not match routed outputs");
    }
    if (count == 0 && ckd != 0)
        || (count < 2 && one != 0)
        || (count < 4 && enc != 0)
        || (repeat != 0 && (!adv || enc != 0))
        || repeat > 255
        || (counter != 0
            && (counter > 4
                || count != 4
                || enc != 0
                || one != 0
                || d.settings.contains_key("period_us")
                || !d.settings.contains_key("period_counts") && automatic.is_none()))
        || !(1..=3).contains(&encoder_input)
        || enc == 0 && d.settings.contains_key("encoder_input")
    {
        return Err("check timer counter_mode, channel count, encoder, clock_divider or repetition (advanced 0..255). Down/center modes require counts, period_ns or frequency_hz");
    }
    let fourth = driver == "g474" && matches!(id, "TIM1" | "TIM8" | "TIM20");
    if n > (if fourth { 15 } else { 7 })
        || n & !pwm != 0
        || count < 4 && n > 1
        || (n != 0 && (!adv || dead == 0))
        || (n == 0 && dead != 0)
    {
        return Err(
            "complementary outputs need supported advanced PWM channels and deadtime_ticks",
        );
    }
    let dtg = (0..=255u8)
        .find(|&v| dead_ticks(v) == dead)
        .ok_or("deadtime_ticks not representable by 8-bit DTG (1..1008 with steps 1/2/8/16)")?
        as u32;
    let trigger = get("trgo");
    if trigger > 1
        || trigger == 1 && (one != 1 || d.name != "TIM3" || pwm | compare | enc | n | capture != 0)
    {
        return Err("TRGO uses a pin-free TIM3 one_pulse=1");
    }
    if one != 0 && trigger == 0 && (pwm == 0 || capture | compare | enc | n != 0) {
        return Err("one_pulse needs only PWM channels without complementary drive");
    }
    if enc != 0
        && (capture | pwm | compare != 0
            || d.settings.contains_key("period_us")
            || get("prescaler") != 0)
    {
        return Err("encoder uses only CH1 and CH2 with period_counts");
    }
    let (psc, period) = if let Some(exact) = automatic {
        exact
    } else if enc == 1 {
        (0, d.settings.get("period_counts").copied().unwrap_or(65535))
    } else if let Some(count) = d.settings.get("period_counts") {
        let psc = get("prescaler");
        if psc > 65535 || d.settings.contains_key("period_us") || trigger != 0 || hz == 0 {
            return Err(
                "period_counts uses raw prescaler 0..65535, without period_us or TIM3 ADC TRGO",
            );
        }
        (psc, *count)
    } else {
        if d.settings.contains_key("prescaler")
            || !(1_000_000..=500_000_000).contains(&hz)
            || !hz.is_multiple_of(1_000_000)
        {
            return Err("period_us needs an integral MHz timer clock. Use frequency_hz, period_ns, or period_counts and prescaler in count units");
        }
        (
            hz / 1_000_000 - 1,
            d.settings.get("period_us").copied().unwrap_or(1000),
        )
    };
    if !(2..=limit).contains(&period) {
        return Err("timer period outside usable counter width");
    }
    let channels = pwm | (compare << 4) | (capture << 8) | (n << 12);
    let mut flags = (edge << 4) | (filter << 8) | (dtg << 16) | (ckd << 24) | (counter << 26);
    if adv {
        flags |= wave::ADVANCED
    }
    if enc != 0 {
        flags |= wave::ENCODER
    }
    if one != 0 {
        if trigger != 0 {
            flags |= wave::TRGO
        }
        flags |= wave::ONE_PULSE
    }
    let detail = repeat
        | (main_low << 8)
        | (neg_low << 12)
        | (if enc != 0 { encoder_input << 16 } else { 0 })
        | (if count == 4 { 0 } else { (count + 1) << 20 });
    let mut words = [hz, psc, period, channels, flags, detail];
    channels::extend(d, driver, count, &mut words)?;
    Ok(words)
}

#[cfg(test)]
mod tests {
    use super::*;
    fn plan(name: &str, opt: &str) -> Result<[u32; 6], &'static str> {
        let d: Device =
            toml::from_str(&format!("name='{name}'\nsettings={{init=1,{opt}}}")).unwrap();
        words(&d, "f407", 84_000_000)
    }
    #[test]
    fn fourth_pair_needs_g4_advanced_timer_and_matching_outputs() {
        for name in ["TIM1", "TIM8", "TIM20", "TIM3", "TIM15"] {
            let d: Device = toml::from_str(&format!(
                "name='{name}'\nsettings={{init=1,pwm=8,complementary=8,deadtime_ticks=4,n_active_low=8}}"
            )).unwrap();
            for driver in ["f103", "f407", "h743", "g474", "c071"] {
                let ok = driver == "g474" && matches!(name, "TIM1" | "TIM8" | "TIM20");
                let plan = words(&d, driver, 16_000_000);
                assert_eq!(plan.is_ok(), ok);
                if let Ok(v) = plan {
                    assert_eq!((v[3], v[5]), (0x8008, 0x8000));
                }
            }
        }
    }
    #[test]
    fn every_pwm_capture_compare_partition_and_width() {
        for pwm in 0..16 {
            for capture in 0..16 {
                let cmp = 15 ^ (pwm | capture);
                assert_eq!(
                    plan(
                        "TIM3",
                        &format!("pwm={pwm},capture={capture},compare={cmp}")
                    )
                    .is_ok(),
                    pwm & capture == 0
                );
            }
        }
        for bad in [
            "pwm=1,capture=1",
            "compare=7,one_pulse=1",
            "pwm=1,complementary=1,deadtime_ticks=4",
            "period_us=65536",
            "encoder=1,pwm=1",
            "encoder=1,period_us=5",
            "pwm=16",
            "capture=1,falling=2",
            "capture=1,input_filter=16",
            "encoder=2",
            "period_us=0",
            "one_pulse=1",
        ] {
            assert!(plan("TIM3", bad).is_err(), "{bad}");
        }
        assert!(plan("TIM2", "period_us=80000,capture=8").is_ok());
        assert!(plan("TIM8", "pwm=3,complementary=3,deadtime_ticks=127").is_ok());
        assert!(plan("TIM1", "pwm=3,complementary=3,deadtime_ticks=128").is_ok());
        assert!(plan("TIM1", "pwm=3,complementary=3,deadtime_ticks=129").is_err());
        assert!(plan("TIM1", "pwm=1,complementary=1").is_err());
    }
}

#[cfg(test)]
mod expanded {
    use super::*;
    fn trial(name: &str, settings: &str) -> Result<[u32; 6], &'static str> {
        let d = toml::from_str(&format!("name='{name}'\nsettings={{init=1,{settings}}}")).unwrap();
        words(&d, "g474", 16_000_000)
    }
    #[test]
    fn dtg_roundtrip_and_exact_rejection() {
        let mut previous = 0;
        for code in 1..=255u8 {
            let ticks = dead_ticks(code);
            let build = |value| {
                trial(
                    "TIM1",
                    &format!("pwm=7,complementary=7,deadtime_ticks={value},clock_divider=4"),
                )
            };
            let plan = build(ticks).unwrap();
            assert_eq!((plan[4] >> 16) & 255, u32::from(code));
            assert_eq!((plan[4] >> 24) & 3, 2);
            for hole in (previous + 1)..ticks {
                assert!(build(hole).is_err());
            }
            previous = ticks;
        }
        assert_eq!(previous, 1008);
    }
    #[test]
    fn timer_capabilities_and_raw_division() {
        assert_eq!(
            &trial(
                "TIM5",
                "period_counts=123456,prescaler=65535,counter_mode=2"
            )
            .unwrap()[1..3],
            &[65535, 123456]
        );
        assert!(trial("TIM6", "period_counts=65536").is_ok());
        assert!(trial("TIM6", "capture=1").is_err());
        assert!(trial("TIM15", "pwm=3,complementary=1,deadtime_ticks=240").is_ok());
        assert!(trial("TIM15", "pwm=3,complementary=2,deadtime_ticks=240").is_err());
        assert!(trial("TIM16", "compare=2").is_err());
        assert!(trial(
            "TIM17",
            "pwm=1,complementary=1,deadtime_ticks=1008,repetition=255"
        )
        .is_ok());
        for bad in [
            "period_us=20,period_counts=10",
            "prescaler=1",
            "period_counts=90,prescaler=65536",
            "counter_mode=3",
            "counter_mode=6,period_counts=2",
            "active_low=1",
            "n_active_low=1",
            "encoder_input=3",
            "encoder=1,encoder_input=4",
            "encoder=1,prescaler=1",
            "clock_divider=3",
            "repetition=256",
        ] {
            assert!(trial("TIM1", bad).is_err(), "{bad}")
        }
    }
}

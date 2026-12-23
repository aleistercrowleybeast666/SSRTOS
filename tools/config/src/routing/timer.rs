//! TIM1/2/3/4/8 configuration. Output and input endpoints use the same
//! physical channel numbering as the STM32 manuals.
use crate::{hardware::ResolvedPin, Device, Hardware, Project};
use ss_stm32::wave;

pub fn timer(name: &str) -> bool {
    matches!(name, "TIM1" | "TIM2" | "TIM3" | "TIM4" | "TIM8")
}
pub fn timer_setting(key: &str) -> bool {
    matches!(
        key,
        "period_us"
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

pub(super) fn words(d: &Device, driver: &str, hz: u32) -> Result<[u32; 6], &'static str> {
    let get = |key: &str| d.settings.get(key).copied().unwrap_or(0);
    let adv = matches!(d.name.as_str(), "TIM1" | "TIM8");
    let limit = if d.name == "TIM2" && driver != "f103" {
        u32::MAX
    } else if get("encoder") == 1 {
        65536
    } else {
        65535
    };
    let (pwm, compare, capture, enc) = (get("pwm"), get("compare"), get("capture"), get("encoder"));
    let one = get("one_pulse");
    let n = get("complementary");
    let dead = get("deadtime_ticks");
    let edge = get("falling");
    let filter = get("input_filter");
    let inputs = if enc != 0 { 3 } else { capture };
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
    if n > 7
        || n & !pwm != 0
        || dead > 127
        || (n != 0 && (!adv || dead == 0))
        || (n == 0 && dead != 0)
    {
        return Err("complementary outputs require TIM1/TIM8 PWM CH1..3 and deadtime_ticks 1..127");
    }
    let trigger = get("trgo");
    if trigger > 1
        || trigger == 1 && (one != 1 || d.name != "TIM3" || pwm | compare | enc | n | capture != 0)
    {
        return Err("TRGO uses a pin-free TIM3 one_pulse=1");
    }
    if one != 0 && trigger == 0 && (pwm == 0 || capture | compare | enc | n != 0) {
        return Err("one_pulse needs only PWM channels without complementary drive");
    }
    if enc != 0 && (capture | pwm | compare != 0 || d.settings.contains_key("period_us")) {
        return Err("encoder uses only CH1 and CH2 with period_counts");
    }
    let (psc, period) = if enc == 1 {
        (0, d.settings.get("period_counts").copied().unwrap_or(65535))
    } else {
        if d.settings.contains_key("period_counts")
            || !hz.is_multiple_of(1_000_000)
            || !(1_000_000..=500_000_000).contains(&hz)
        {
            return Err("use period_us with an integral MHz timer clock");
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
    let mut flags = (edge << 4) | (filter << 8) | (dead << 16);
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
    Ok([hz, psc, period, channels, flags, 0])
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
        assert!(plan("TIM1", "pwm=3,complementary=3,deadtime_ticks=128").is_err());
        assert!(plan("TIM1", "pwm=1,complementary=1").is_err());
    }
}

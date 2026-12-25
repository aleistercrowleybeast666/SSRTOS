//! Board declarations are separate from raw IOC properties. They may fill
//! omissions, never silently override a conflicting source or voltage.
use super::super::Fields;
use super::*;
use crate::clock::profile;

#[derive(Debug, Default, Serialize, Clone)]
pub struct Board {
    pub pll_source: Option<String>,
    pub hse_hz: Option<u32>,
    pub hse_mode: Option<String>,
    pub lse_hz: Option<u32>,
    pub lse_mode: Option<String>,
    pub vdd_min_mv: Option<u32>,
    pub confirm_ldo: bool,
    #[serde(skip_serializing_if="Option::is_none")]
    pub usb_regulator: Option<bool>,
}
#[derive(Default)]
pub(super) struct Wiring {
    pub hse_in: bool,
    hse_out: bool,
    lse_in: bool,
    lse_out: bool,
}
impl Wiring {
    pub(super) fn new(fields: &Fields, part: &Chip) -> Self {
        let Some(p) = profile(part.clock_key()) else {
            return Self::default();
        };
        let signal = |pin: &str, aliases: &[&str]| {
            fields.iter().any(|(k, (_, v))| {
                k.ends_with(".Signal")
                    && k.split(['-', ' ', '(', '.']).next() == Some(pin)
                    && aliases.contains(&v.as_str())
            })
        };
        Self {
            hse_in: signal(&p.pads[0], &["RCC_OSC_IN", "RCC_OSC_IN_HSE"]),
            hse_out: signal(&p.pads[1], &["RCC_OSC_OUT", "RCC_OSC_OUT_HSE"]),
            lse_in: signal("PC14", &["RCC_OSC32_IN", "RCC_OSC32_IN_LSE"]),
            lse_out: signal("PC15", &["RCC_OSC32_OUT", "RCC_OSC32_OUT_LSE"]),
        }
    }
}

pub(super) fn agree<T: Eq>(name: &str, declared: Option<T>, given: Option<T>) -> Result<Option<T>> {
    if declared.is_some() && given.is_some() && declared != given {
        return Err(format!("IOC and board disagree on {name}"));
    }
    Ok(declared.or(given))
}

impl Input<'_> {
    pub(super) fn hse_hz(&self) -> Result<Option<u32>> {
        agree(
            "HSE frequency",
            self.number(
                &["RCC.HSE_VALUE", "RCC.HSE_VALUE_Value", "RCC.HSEFreq_Value"],
                &[],
            )?,
            self.1.hse_hz,
        )
    }
    pub(super) fn osc(&self, lse: bool) -> Result<bool> {
        let (name, explicit, input, output) = if lse {
            (
                "LSE",
                self.1.lse_mode.as_deref(),
                self.2.lse_in,
                self.2.lse_out,
            )
        } else {
            (
                "HSE",
                self.1.hse_mode.as_deref(),
                self.2.hse_in,
                self.2.hse_out,
            )
        };
        let supplied = match explicit {
            Some("crystal") => Some(false),
            Some("bypass") => Some(true),
            None => None,
            _ => return Err(format!("invalid {name} mode, expected crystal or bypass")),
        };
        let actual = self.value(&[&format!("RCC.{name}State"), &format!("RCC.{name}")])?;
        let declared = match actual {
            Some("Bypass" | "BYPASS") => Some(true),
            Some("Oscillator" | "ON" | "Crystal") => Some(false),
            Some(s) if s == format!("RCC_{name}_BYPASS") => Some(true),
            Some(s) if s == format!("RCC_{name}_ON") => Some(false),
            None => None,
            _ => return Err(format!("invalid or disabled {name}")),
        };
        let bypass = agree(name, declared, supplied)?
            .or((input && output).then_some(false))
            .ok_or_else(|| {
                format!(
                    "confirm crystal or bypass with --{}-mode",
                    name.to_ascii_lowercase()
                )
            })?;
        if bypass && output {
            return Err(format!(
                "{name} bypass conflicts with the assigned oscillator output"
            ));
        }
        Ok(bypass)
    }
    pub(super) fn power(
        &self,
        part: &Chip,
        sys: u32,
        o: &Options,
        notes: &mut Vec<String>,
    ) -> Result<(u8, u8, u32)> {
        let p = o.point(part.clock_key(), sys).map_err(|e| e.to_string())?;
        let key = &[
            "RCC.VoltageScale",
            "RCC.PWRVoltageScale",
            "PWR.VoltageScaling",
            "RCC.RVoltage",
        ];
        let scale = match self.value(key)? {
            Some("PWR_REGULATOR_VOLTAGE_SCALE1_BOOST") if p.id == "range1_boost" => Some(1),
            _ => self.number(key, &["PWR_REGULATOR_VOLTAGE_SCALE"])?,
        };
        if scale.is_some_and(|s| s != u32::from(p.scale)) {
            let hint = if p.id == "vos3" && scale == Some(1) && part.driver == "h743" {
                ". Confirm internal LDO wiring before using --ldo"
            } else {
                ""
            };
            return Err(format!("voltage scale disagrees with {}{hint}", p.id));
        }
        if scale.is_none() {
            notes.push(format!("use {} voltage profile, verify board supply", p.id));
        }
        Ok((p.scale, p.max_ws, p.flash_step))
    }
}

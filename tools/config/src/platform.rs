//! Host-only platform registry. Only reviewed adapters linked into the SDK
//! can contribute an executable target. Metadata does not grant capabilities.
use crate::{chip, hardware, validate::error, Diagnostic, Hardware};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::{collections::BTreeMap, sync::OnceLock};

#[derive(Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Plugin {
    pub schema: u16,
    pub id: String,
    vendor: String,
    architecture: String,
    startup: String,
    linker: String,
    backend: String,
    toolchain: Vec<String>,
    import: Vec<String>,
    debug: Vec<String>,
    pub family: BTreeMap<String, Family>,
}

#[derive(Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Family {
    series: String,
    database: String,
    clocks: Vec<String>,
    #[serde(default)]
    clock_controls: ClockControls,
    reference: Vec<String>,
    scope: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    preset: Option<Preset>,
}

/// Display hints for the reviewed solver. They never authorize hardware.
#[derive(Debug, Default, Deserialize, Serialize)]
#[serde(default, deny_unknown_fields)]
struct ClockControls {
    vdd_floor: bool,
    prescalers: Vec<String>,
    one_apb: bool,
    ldo: bool,
    outputs: Vec<String>,
    auxiliary: BTreeMap<String, Vec<String>>,
    peripheral: BTreeMap<String, Vec<String>>,
}

/// Authoring suggestion only. The full project is validated on every change.
#[derive(Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Preset {
    cpu_hz: u32,
    clock: crate::clock::Clock,
}

pub fn stm32() -> &'static Plugin {
    static PLUGIN: OnceLock<Plugin> = OnceLock::new();
    PLUGIN.get_or_init(|| {
        let manifest: Plugin = toml::from_str(include_str!("../../../platform/stm32/plugin.toml"))
            .expect("invalid compiled STM32 platform manifest");
        assert_eq!((manifest.schema, manifest.id.as_str()), (1, "stm32"));
        manifest
    })
}

pub fn selection(chip: &chip::Chip<'_>) -> Option<(&'static Plugin, &'static Family)> {
    // Family keys are compiled CPU/MCU backend identifiers, not user paths.
    let plugin = stm32();
    plugin
        .family
        .get(chip.clock_key())
        .map(|family| (plugin, family))
}

pub(crate) fn database(part: &str) -> Option<&'static str> {
    let (_, family) = selection(chip::profile(part)?)?;
    Some(match family.database.as_str() {
        "stm32c0g0" => include_str!("../../../platform/database/stm32c0g0.toml"),
        "stm32f103c8" => include_str!("../../../platform/database/stm32f103c8.toml"),
        "stm32f407vg" => include_str!("../../../platform/database/stm32f407vg.toml"),
        "stm32g474re" => include_str!("../../../platform/database/stm32g474re.toml"),
        "stm32h743zi" => include_str!("../../../platform/database/stm32h743zi.toml"),
        _ => return None,
    })
}

pub(crate) fn validate(hw: &Hardware, chip: &chip::Chip<'_>) -> Result<(), Diagnostic> {
    match selection(chip) {
        Some((plugin, family)) => {
            if hw.platform.as_ref().is_some_and(|s| s != &plugin.id) || database(chip.mcu).is_none()
            {
                return Err(error(
                    "SS220",
                    "platform",
                    "MCU has no matching installed platform and peripheral database",
                ));
            }
            if let Some(c) = &hw.clock {
                if !family.clocks.iter().any(|s| s == c.source.name()) {
                    return Err(error(
                        "SS220",
                        "clock.source",
                        "no clock adapter for this MCU and source",
                    ));
                }
            }
        }
        None if chip.cubemx_standard() => {
            if hw.platform.is_some() || hw.clock.is_some() || hw.sleep_clocks.is_some() {
                return Err(error(
                    "SS220",
                    "platform",
                    "CubeMX Standard targets use the reset clock without a compiled native platform clock adapter",
                ));
            }
        }
        None if hw.platform.is_some() || hw.clock.is_some() || chip.mcu.starts_with("STM32") => {
            return Err(error(
                "SS220",
                "platform",
                "no matching static platform adapter for the selected MCU",
            ));
        }
        None => {}
    }
    Ok(())
}

pub fn describe(c: &chip::Chip<'_>) -> Option<Value> {
    let (plugin, family) = selection(c)?;
    let mut timer = Value::Null;
    if let Some((name, irq)) = c.budget_timer() {
        timer = json!({"instance":name,"irq":irq,"channel":1,"bus":"APB1","bits":32});
    }
    Some(
        json!({"plugin":plugin.id, "family":family, "chip":c, "memory":c.banks(),
        "reference_target":family.reference.iter().any(|x|x==c.mcu),
        "board_evidence":"UNKNOWN","confirmation":"requires matching board, firmware and clock plan",
        "clock_limits":crate::clock::profile(c.clock_key()),"clock_selectors":crate::clock::selectors(c.driver), "system_timer":"SysTick", "budget_timer":timer, "peripherals":hardware::database(c.mcu),
        "protection_available":c.protected && c.mpu && c.budget_timer().is_some(),
        "firmware_loading":"static", "host_plugin_runs_on_device":false,
        "trusted_adapter":plugin.backend, "reset_clock":"HSI"}),
    )
}

pub fn inventory() -> Value {
    json!({"schema":1,"plugins":[stm32()],"targets":chip::PROFILES.iter().filter_map(describe).collect::<Vec<_>>()})
}

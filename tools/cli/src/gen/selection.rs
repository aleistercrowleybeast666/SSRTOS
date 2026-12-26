//! Only the matching backends are linked into a project's privileged image.
//! Device enablement comes from hardware.toml, never from a user-provided rustc flag.
use super::{
    drivers, sd_read, stepped_adc, stepped_bus, timer_control, uart_rx_irq, Fallible, Project,
};
use ss_config::Mode;
use std::collections::BTreeSet;

fn family(name: &str) -> Fallible<&'static str> {
    match name {
        "USART1" | "USART2" => Ok("ip-uart"),
        "SPI1" => Ok("ip-spi"),
        "I2C1" | "I2C2" => Ok("ip-i2c"),
        "ADC1" | "ADC3" => Ok("ip-adc"),
        "CAN1" | "FDCAN1" => Ok("ip-can"),
        "TIM1" | "TIM2" => Ok("ip-timer"),
        "DAC" => Ok("ip-dac"),
        "FLASH" => Ok("ip-flash"),
        "SDIO" | "SDMMC1" | "SDMMC2" => Ok("ip-sd"),
        "QUADSPI" => Ok("ip-qspi"),
        "FMC" => Ok("ip-fmc"),
        "DMA2D" => Ok("ip-dma2d"),
        "USB" => Ok("ip-usb"),
        "RTC" => Ok("ip-rtc"),
        "IWDG" | "WWDG" => Ok("ip-watchdog"),
        s if s.starts_with("GPIO") => Ok("ip-gpio"),
        _ => Err(format!("SS447 no compiled device family for {name}").into()),
    }
}

pub(crate) fn features(p: &Project) -> Fallible<Vec<String>> {
    let mode = p.system.mode;
    let mut selected = BTreeSet::from(["fixed-ip"]);
    for d in &p.hardware.devices {
        if d.settings.get("init") != Some(&1) {
            continue;
        }
        if d.routed(p.chip()?.driver) {
            if ss_config::lptim::instance(&d.name) {
                selected.insert("ip-lptim");
            }
            if ss_config::dac::instance(&d.name) {
                selected.insert("ip-dac");
            }
            if ss_config::routing::timer(&d.name) {
                selected.insert("ip-timer");
                if d.extended_timer() {
                    selected.insert("ip-timer-channels");
                }
            }
            if ss_config::routing::spi(&d.name) {
                selected.insert("ip-step-spi");
                if d.spi_target() {
                    selected.insert("ip-spi-target");
                }
            }
            if ss_config::routing::i2c(&d.name) {
                selected.insert("ip-step-i2c");
                if d.i2c_target() {
                    selected.insert("ip-i2c-target");
                }
                if d.i2c_filter() {
                    selected.insert("ip-i2c-filter");
                }
                if d.burst() && matches!(p.chip()?.driver, "f103" | "f407") {
                    selected.insert("ip-i2c1-dma");
                }
            }
            if ss_config::routing::uart(&d.name) {
                selected.insert("ip-uart");
                if d.single_wire() {
                    selected.insert("ip-uart-wire");
                }
                if d.uart_signals() {
                    selected.insert("ip-uart-signals");
                }
                if d.burst() && d.settings.get("data_bits") == Some(&9) {
                    selected.insert("uart-dma9");
                }
                if ss_config::routing::prescaled_uart(d)
                    || p.hardware.clock.as_ref().is_some_and(|clock| {
                        clock.options.kernels.values().any(|source| source == "LSE")
                    })
                {
                    selected.insert("ip-uart-prescale");
                }
            }
            continue;
        }
        if d.ticketed_can() {
            continue;
        }
        if d.name == "SDMMC2" {
            selected.insert("sdmmc2");
        }
        let kind = family(&d.name)?;
        selected.insert(kind);
        match kind {
            "ip-sd" if !p.stepped_media(&d.name) => {
                selected.insert("ip-sd-command");
            }
            "ip-qspi" if !p.stepped_media(&d.name) => {
                selected.insert("ip-qspi-identify");
            }
            "ip-spi" if !p.uses_bus(d) => {
                selected.insert("ip-scalar-spi");
            }
            "ip-i2c" if !p.uses_bus(d) => {
                selected.insert("ip-scalar-i2c");
            }
            "ip-spi" => {
                selected.insert("ip-step-spi");
            }
            "ip-i2c" => {
                selected.insert("ip-step-i2c");
            }
            "ip-adc" if !d.stepped_adc(mode) => {
                selected.insert("ip-scalar-adc");
            }
            _ => {}
        }
    }
    for (on, flag) in [
        (
            p.hardware.clock.as_ref().is_some_and(|x| {
                x.options.lse_hz.is_some() || x.options.kernels.contains_key("RTC")
            }),
            "backup-clock",
        ),
        (mode == Mode::Protected, "guarded-control"),
        (stepped_adc(p), "stepped-adc"),
        (stepped_bus(p), "stepped-bus"),
        (p.chip()?.small_axi(), "axi-384"),
        (p.chip()?.g4_category() == 2, "g4-32k"),
        (mode == Mode::Protected && matches!(p.chip()?.budget_timer(), Some(("TIM2", 15 | 27 | 28 | 41 | 45))), "budget-tim2"),
        (p.has_burst(), "ip-burst"),
        (p.has_frames(), "ip-frames"),
        (p.bdma_slots()? > 0, "ip-bdma"),
        (p.has_scan(), "ip-scan"),
        (p.hardware.devices.iter().any(|d| d.scan() && d.settings.get("oversample").is_some_and(|r| *r>1)), "ip-adc-oversample"),
        (
            p.hardware.devices.iter().any(|d| {
                d.scan()
                    && ["vbat", "temperature"]
                        .iter()
                        .any(|k| d.settings.get(*k) == Some(&1))
            }),
            "ip-adc-internal",
        ),
        (p.has_scan() && p.chip()?.compact_stm32(), "ip-scan-cg"),
        (p.bus_recovery(), "ip-recover"),
        (p.multiple_selects(), "ip-multics"),
        (p.i2c_ten(), "ip-i2c10"),
        (p.i2c_plus(), "ip-fmp"),
        (!p.bus_irqs().is_empty(), "ip-events"),
        (uart_rx_irq(p), "uart-rx"),
        (p.split_uart(), "uart-split"),
        (p.uart_events(), "uart-events"),
        (p.uart_event_idle(), "uart-event-idle"),
        (p.ring_uart(), "uart-ring"),
        (p.ring_idle(), "uart-ring-idle"),
        (sd_read(p) || p.native_card(), "sd-read"),
        (p.hardware.flash_writable(), "flash-write"),
        (p.usb_enabled(), "usb-fs"),
        (p.usb_enabled() && p.chip()?.driver == "c071", "usb-drd"),
        (
            p.usb_enabled() && matches!(p.chip()?.driver, "f407" | "h743"),
            "usb-otg",
        ),
        (p.native_card(), "sd-media"),
        (p.card_idma(false) || p.card_idma(true), "sd-idma"),
        (p.card_wide(false) || p.card_wide(true), "sd-wide"),
        (p.native_nor(), "nor-media"),
        (
            p.writable_media("SDIO") || p.writable_media("SDMMC1") || p.writable_media("SDMMC2"),
            "sd-write",
        ),
        (p.writable_media("QUADSPI"), "nor-write"),
        (timer_control(p), "timer-control"),
    ] {
        if on {
            selected.insert(flag);
        }
    }
    let mut flags: Vec<_> = selected.into_iter().map(|f| format!("feature=\"{f}\"")).collect();
    if mode == Mode::Protected {
        match p.chip()?.budget_timer() {
            Some(("TIM2", 28) | ("TIM5", 50)) => {}
            Some(("TIM2", n @ (15 | 27 | 41 | 45)) | ("TIM5", n @ (46 | 54))) =>
                flags.push(format!("ss_budget_irq=\"{n}\"")),
            _ => return Err("SS407 no audited compare vector".into()),
        }
    }
    Ok(flags)
}

fn check_flags(command: &[String], expected: &[String], sim: bool) -> Fallible<()> {
    let flags: Vec<_> = command
        .windows(2)
        .filter(|pair| pair[0] == "--cfg")
        .map(|pair| pair[1].as_str())
        .collect();
    // The common rustc invocation appends this marker after all feature flags.
    let expected = expected
        .iter()
        .map(String::as_str)
        .chain(sim.then_some("ss_simulation"));
    if command.iter().any(|s| s.starts_with("--cfg="))
        || command.last().is_some_and(|s| s == "--cfg")
        || !flags.into_iter().eq(expected)
    {
        return Err(
            "SS447 platform feature selection differs from the configured device set".into(),
        );
    }
    Ok(())
}

pub(crate) fn needs_platform(p: &Project, sim: bool) -> bool {
    drivers(p)
        || p.hardware.clock.is_some()
        || p.supplementary_setup()
        || (!sim && p.system.mode == Mode::Protected)
}

pub(crate) fn audit(p: &Project, sim: bool, commands: &[Vec<String>]) -> Fallible<()> {
    let mut stm = commands.iter().filter(|cmd| {
        cmd.first().is_some_and(|s| s == "rustc")
            && cmd.windows(2).any(|v| v == ["--crate-name", "ss_stm32"])
    });
    let row = stm.next();
    let needed = needs_platform(p, sim);
    if needed != row.is_some() || stm.next().is_some() {
        return Err("SS447 missing, duplicate or unexpected platform compilation".into());
    }
    if let Some(c) = row {
        check_flags(c, &features(p)?, sim)?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn selection_is_explicit_and_the_log_cannot_silently_change_it() {
        assert_eq!(family("GPIOB").unwrap(), "ip-gpio");
        assert_eq!(family("TIM1").unwrap(), family("TIM2").unwrap());
        assert!(family("unmapped").is_err());
        let flag = "feature=\"fixed-ip\"".to_string();
        let command = vec!["rustc".into(), "--cfg".into(), flag.clone()];
        let expected = [flag];
        check_flags(&command, &expected, false).unwrap();
        assert!(check_flags(&command, &expected, true).is_err());
        let mut simulation = command.clone();
        simulation.extend(["--cfg".into(), "ss_simulation".into()]);
        check_flags(&simulation, &expected, true).unwrap();
        assert!(check_flags(&simulation, &expected, false).is_err());
        simulation.extend(["--cfg".into(), "ss_simulation".into()]);
        assert!(check_flags(&simulation, &expected, true).is_err());
        for extra in ["--cfg", "--cfg=feature=\"ip-uart\""] {
            let mut bad = command.clone();
            bad.push(extra.into());
            assert!(check_flags(&bad, &expected, false).is_err());
        }
        assert!(check_flags(&[], &expected, false).is_err());
        assert!(check_flags(&[command.clone(), command].concat(), &expected, false).is_err());
    }
}

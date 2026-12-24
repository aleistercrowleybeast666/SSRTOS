//! Starter capabilities for deliberately enabled controllers. No wildcard bus
//! grants, media writes, watchdog feeds, clock changes or guessed addresses.
use crate::{routing, scan, DriverInterface::*, Permission, Project, Right::*};
use std::collections::BTreeMap;

impl Project {
    /// Return the complete validated starter policy or leave the caller unchanged.
    /// This is only used for pin-free templates with no previous device policy.
    pub fn ioc_owner(
        &self,
        owner: &str,
        endpoints: &BTreeMap<String, u32>,
    ) -> Result<Self, String> {
        let mut p = self.clone();
        let mut addresses = endpoints.clone();
        let index = p
            .system
            .apps
            .iter()
            .position(|a| a.name == owner)
            .ok_or_else(|| format!("SS622 unknown application {owner}"))?;
        if p.system.apps.iter().any(|a| !a.permissions.is_empty()) || p.hardware.vendor.is_some() {
            return Err(
                "SS622 only fresh projects with no existing device grants may use --owner".into(),
            );
        }
        if !p
            .hardware
            .devices
            .iter()
            .any(|d| d.settings.get("init") == Some(&1))
        {
            return Err("SS622 select devices with --enable before assigning an owner".into());
        }
        p.system.kernel.enforce_permissions = true;
        let mut grants = vec![];
        for d in &p.hardware.devices {
            if d.clearable() && d.settings.get("init") == Some(&1) {
                grants.push(Permission {
                    device: d.name.clone(),
                    exclusive: true,
                    first: 0,
                    last: 0,
                    rights: vec![Manage],
                })
            }
        }
        p.system.apps[index].permissions = grants.clone();
        for (d, r) in p
            .hardware
            .devices
            .iter()
            .zip(p.device_requirements().map_err(|e| e.to_string())?)
        {
            if !r.enabled {
                continue;
            }
            let key = d.name.as_str();
            let offer = |interface: crate::DriverInterface, n| interface.supports(key, &r, n, n);
            let mut grant = |first, last, rights| {
                grants.push(Permission {
                    device: d.name.clone(),
                    exclusive: true,
                    first,
                    last,
                    rights,
                })
            };
            let dma = |mut list: Vec<crate::Right>| {
                if d.dma.is_some() || d.burst() {
                    list.push(Dma)
                }
                list
            };
            let rw = || {
                if !d.burst() {
                    return vec![Read, Write];
                }
                let mut rights = vec![];
                if d.settings.get("dma_rx") == Some(&1) {
                    rights.push(Read)
                }
                if d.settings.get("dma_tx") == Some(&1) {
                    rights.push(Write)
                }
                rights
            };
            let mut address = || {
                addresses.remove(key).ok_or_else(|| {
                    format!("SS622 specify an exact endpoint with --endpoints {key}=<number>")
                })
            };
            match key {
                n if n.starts_with("GPIO") => {
                    for pin in 0..16 {
                        if offer(GpioWrite, pin) {
                            grant(pin, pin, vec![Read, Write])
                        } else if offer(GpioRead, pin) {
                            grant(pin, pin, vec![Read])
                        }
                    }
                }
                n if routing::uart(n) => {
                    let mut rights = if d.split_uart() {vec![Read,Write]}else{rw()};
                    if !d.burst() {
                        rights.retain(|right| {
                            if *right == Read {
                                offer(UartReceiveTry, 0)
                            } else {
                                offer(UartSendTry, 0)
                            }
                        });
                    }
                    grant(0, 0, dma(rights))
                }
                n if routing::spi(n) => grant(0, 0, dma(rw())),
                n if routing::i2c(n) => {
                    let addr = if let Some(&own) = d.settings.get("slave_address") {
                        if addresses.remove(key).is_some_and(|a| a != own) {
                            return Err(format!("SS622 {key} slave grant must match slave_address={own}"));
                        }
                        own
                    } else {
                        address()?
                    };
                    grant(addr, addr, dma(rw()))
                }
                n if scan::adc(n) => {
                    for ch in 0..23 {
                        if offer(AdcScanStart, ch) || offer(AdcRead, ch) {
                            grant(ch, ch, dma(vec![Read]))
                        }
                    }
                }
                n if routing::timer(n) => {
                    if r.route.is_some() {
                        grant(0, 0, vec![Manage])
                    }
                    grant(0, 0, vec![Read]);
                    for ch in 1..=4 {
                        if offer(TimerCaptureTry, ch) {
                            grant(ch, ch, vec![Read])
                        }
                        if offer(PwmWrite, ch) {
                            grant(ch, ch, vec![Write])
                        }
                    }
                }
                n if crate::can::instance(n) => {
                    let id = address()?;
                    if let Some(settings) = &r.can {
                        for (lo, hi) in settings.ranges() {
                            grant(lo, hi, vec![Read])
                        }
                        grant(id, id, vec![Write]);
                    } else {
                        grant(id, id, vec![Read, Write])
                    }
                }
                n if crate::lptim::instance(n) => grant(0,0,rw()),
                "USB" => grant(0, 0, rw()),
                "RTC" | "IWDG" | "WWDG" => grant(0, 0, vec![Read]),
                n if crate::dac::instance(n) => {
                    for ch in 1..=2{
                        if offer(DacWrite,ch){grant(ch,ch,vec![Write])}
                    }
                }
                "QUADSPI" if r.parameter == 0 => grant(0, 64, vec![Read]),
                "SDIO" | "SDMMC1" | "SDMMC2" | "QUADSPI" if r.parameter != 0 => {
                    let block = address()?;
                    grant(block, block, vec![Read])
                }
                _ => {
                    return Err(format!(
                        "SS622 configure {key} access explicitly in system.toml"
                    ))
                }
            }
        }
        if let Some(key) = addresses.keys().next() {
            return Err(format!("SS622 unused endpoint for {key}"));
        }
        p.system.apps[index].permissions = grants;
        p.validate().map_err(|e| e.to_string())?;
        Ok(p)
    }
}

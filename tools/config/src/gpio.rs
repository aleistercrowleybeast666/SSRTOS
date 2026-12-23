//! GPIO masks use a bank's physical bit numbering. EXTI lines are shared
//! across banks; each active line has a single statically verified reader.
use crate::{hardware::ResolvedPin, validate::error, Device, Diagnostic, Project, Right};
const SPEEDS: [&str; 4] = ["speed_low", "speed_medium", "speed_high", "speed_very_high"];
pub fn setting(k: &str) -> bool {
    matches!(
        k,
        "pull_up" | "pull_down" | "initial_high" | "open_drain" | "speed" | "rising" | "falling"
    ) || SPEEDS.contains(&k)
}
impl Device {
    fn mask_setting(&self, name: &str) -> u32 {
        self.settings.get(name).copied().unwrap_or(0)
    }
    pub(crate) fn edge_mask(&self) -> u32 {
        self.mask_setting("rising") | self.mask_setting("falling")
    }
    pub(crate) fn resolve_gpio(
        &self,
        driver: &str,
        pins: &mut [ResolvedPin],
        declared: u16,
        outputs: u16,
    ) -> Result<(), &'static str> {
        let get = |k| self.mask_setting(k);
        let declared = u32::from(declared);
        let outputs = u32::from(outputs);
        let pull = get("pull_up") | get("pull_down");
        if get("pull_up") & get("pull_down") != 0 || pull & !declared != 0 {
            return Err("GPIO pulls conflict or reference unassigned pins");
        }
        if (get("initial_high") | get("open_drain")) & !outputs != 0 {
            return Err("GPIO initial_high and open_drain need assigned outputs");
        }
        if self.edge_mask() & !(declared & !outputs) != 0 {
            return Err("EXTI requires an assigned GPIO input");
        }
        let f1 = driver == "f103";
        let max = if f1 { 2 } else { 3 };
        if f1 && pull & outputs != 0 {
            return Err("F1 pull resistors require input mode");
        }
        if get("speed") > max {
            return Err("unsupported GPIO speed class");
        }
        let mut seen = 0;
        for (speed, &key) in SPEEDS.iter().enumerate() {
            let mask = get(key);
            if mask & (seen | !outputs) != 0 || (mask != 0 && speed as u32 > max) {
                return Err("GPIO speed masks overlap, exceed limits or reference non-outputs");
            }
            seen |= mask;
        }
        for p in pins {
            let bit = 1 << p.index;
            p.high = get("initial_high") & bit != 0;
            p.open_drain = get("open_drain") & bit != 0;
            p.pull = if get("pull_up") & bit != 0 {
                1
            } else if get("pull_down") & bit != 0 {
                2
            } else {
                0
            };
            p.speed = SPEEDS
                .iter()
                .position(|s| get(s) & bit != 0)
                .map(|i| i as u8)
                .or_else(|| self.settings.get("speed").copied().map(|n| n as u8))
                .unwrap_or(if f1 { 0 } else { 2 });
            if f1 && p.bank == 2 && p.index >= 13 && p.mode == 1 && p.speed != 0 {
                return Err("F103 PC13..15 support low output speed only");
            }
        }
        Ok(())
    }
}
impl Project {
    pub fn exti_enabled(&self) -> bool {
        self.hardware.devices.iter().any(|d| {
            d.name.starts_with("GPIO") && d.settings.get("init") == Some(&1) && d.edge_mask() != 0
        })
    }
    /// Device, owner, bank, pin, trigger, IRQ. The interrupt number is
    /// inferred here so adjacent lines may share one hardware vector.
    pub fn exti_routes(&self) -> Result<Vec<[u8; 6]>, Diagnostic> {
        let mut routes = vec![];
        if !self.exti_enabled() {
            return Ok(routes);
        }
        let mut used = 0;
        for (i, d) in self.hardware.devices.iter().enumerate() {
            if !d.name.starts_with("GPIO")
                || d.settings.get("init") != Some(&1)
                || d.edge_mask() == 0
            {
                continue;
            }
            let issue = |s: &str| error("SS208", format!("devices[{i}]"), s);
            if !self.system.kernel.enforce_permissions
                || d.edge_mask() > 65535
                || used & d.edge_mask() != 0
            {
                return Err(issue("EXTI needs enforced permissions and unique 0..15 line numbers across GPIO banks"));
            }
            used |= d.edge_mask();
            let bank = d
                .name
                .strip_prefix("GPIO")
                .filter(|s| s.len() == 1)
                .map(|s| s.as_bytes()[0])
                .filter(|b| (b'A'..=b'G').contains(b))
                .ok_or_else(|| issue("invalid EXTI bank"))?
                - b'A';
            for pin in 0u8..16 {
                let bit = 1 << pin;
                let edge = u8::from(d.mask_setting("rising") & bit != 0)
                    | (u8::from(d.mask_setting("falling") & bit != 0) << 1);
                if edge == 0 {
                    continue;
                }
                let owner = self
                    .system
                    .apps
                    .iter()
                    .position(|a| {
                        a.permissions.iter().any(|g| {
                            self.hardware.controller(&g.device) == d.name
                                && g.first <= u32::from(pin)
                                && g.last >= u32::from(pin)
                                && g.exclusive
                                && g.rights.contains(&Right::Read)
                        })
                    })
                    .ok_or_else(|| issue("each EXTI input needs an exclusive read grant"))?;
                let irq = if self.chip()?.compact_stm32() {
                    ss_stm32::exti::compact_irq(pin)
                } else {
                    ss_stm32::exti::irq(pin)
                }
                .ok_or_else(|| issue("no EXTI vector"))?;
                if self
                    .hardware
                    .devices
                    .iter()
                    .any(|other| other.irq == Some(irq.into()))
                {
                    return Err(issue("EXTI vector already assigned"));
                }
                routes.push([
                    u8::try_from(i).map_err(|_| issue("EXTI device index too large"))?,
                    u8::try_from(owner).map_err(|_| issue("EXTI owner index too large"))?,
                    bank,
                    pin,
                    edge,
                    irq,
                ]);
            }
        }
        Ok(routes)
    }
}

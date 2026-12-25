//! Fail closed on features not wired on experimental architectures.
use super::*;
use crate::validate::error;

impl Project {
    pub(super) fn validate_bare(&self, chip: &chip::Chip<'_>) -> Result<(), Diagnostic> {
        let h = &self.hardware;
        let s = &self.system;
        if !h.devices.is_empty()
            || !h.pins.is_empty()
            || h.flash_bytes != chip.flash_bytes
            || h.ram_bytes != chip.ram_bytes
        {
            return Err(error(
                "SS211",
                "mcu",
                "experimental profile uses a fixed memory layout and no external devices",
            ));
        }
        if chip.driver.starts_with("esp32") && !1_000_000u32.is_multiple_of(s.kernel.tick_hz) {
            return Err(error(
                "SS330",
                "kernel.tick_hz",
                "TIMG0 requires an exact microsecond interval",
            ));
        }
        if s.kernel.tickless
            || s.kernel.recovery
            || s.kernel.enforce_permissions
            || s.build.lean
            || self.services_enabled()
            || s.services.storage.is_some()
            || !s.services.storage_instances.is_empty()
            || !s.services.diagnostic_streams.is_empty()
            || !s.commands.is_empty()
            || !s.topics.is_empty()
            || s.kernel.tick_hz > 10_000
        {
            return Err(error("SS330","kernel","experimental Standard port requires periodic ticks up to 10 kHz, no protection, service, topic, Lean or recovery profile"));
        }
        if (0..chip.cores()).any(|n| !s.apps.iter().any(|a| a.cpu == n)) {
            return Err(error(
                "SS330",
                "apps",
                "each configured CPU needs at least one application",
            ));
        }
        for cpu in 0..chip.cores() {
            let n = s
                .windows
                .iter()
                .filter(|w| s.apps.iter().any(|a| a.cpu == cpu && a.name == w.app))
                .count();
            if n * usize::from(chip.cores()) != s.windows.len() {
                return Err(error(
                    "SS330",
                    "windows",
                    "a static schedule requires the same number of windows per CPU",
                ));
            }
        }
        for (index, app) in s.apps.iter().enumerate() {
            if app.dynamic.is_some()
                || !app.ipc.is_empty()
                || !app.libraries.is_empty()
                || !app.supervises.is_empty()
                || app.recovery != Recovery::Resume
                || app.threads.iter().any(|t| {
                    t.stack_bytes < 512
                        || !t.stack_bytes.is_multiple_of(16)
                        || t.period_ticks != 0
                        || t.deadline_ticks != 0
                })
            {
                return Err(error("SS330",format!("apps[{index}]"),
                    "experimental target requires static threads, 16-byte stack alignment, >=512 bytes, no periodic job API, dynamic, local IPC, third-party libraries or supervision"));
            }
        }
        if chip.driver == "esp32s3"
            && s.apps
                .iter()
                .flat_map(|a| &a.threads)
                .any(|t| t.stack_bytes < 1024)
        {
            return Err(error(
                "SS330",
                "apps",
                "Xtensa windowed ABI requires >=1024 byte static stacks on this port",
            ));
        }
        let mut senders = std::collections::BTreeSet::new();
        for (i, c) in s.connections.iter().enumerate() {
            let (a, _) = self
                .port(&c.from)
                .ok_or_else(|| error("SS330", "connections", "direct connections required"))?;
            let (b, _) = self
                .port(&c.to)
                .ok_or_else(|| error("SS330", "connections", "direct connections required"))?;
            if a.cpu == b.cpu
                || !senders.insert(&c.from)
                || !c.capacity.is_power_of_two()
                || c.capacity > 256
                || c.max_age_ticks != 0
                || c.overflow != Overflow::Reject
                || !matches!(c.channel, Channel::Queue | Channel::Buffer)
            {
                return Err(error("SS330",format!("connections[{i}]"),
                    "expected direct cross-CPU queue or bytes4 fixed buffer with one reader, reject on full, no expiry and power-of-two capacity <=256"));
            }
        }
        Ok(())
    }
}

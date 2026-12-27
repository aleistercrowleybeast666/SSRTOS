use super::*;
use ss_core::MAX_INTERVAL;
use std::collections::BTreeSet;

pub(super) fn error(
    code: &'static str,
    field: impl Into<String>,
    msg: impl Into<String>,
) -> Diagnostic {
    Diagnostic {
        code,
        file: if code.starts_with("SS2") {
            "hardware.toml"
        } else {
            "system.toml"
        },
        field: field.into(),
        message: msg.into(),
        line: None,
        column: None,
    }
}
pub fn identifier(s: &str) -> bool {
    s.len() <= 48
        && s.as_bytes().first().is_some_and(u8::is_ascii_alphabetic)
        && s.bytes().all(|c| c.is_ascii_alphanumeric() || c == b'_')
}
/// Git for Windows cannot check out a DOS device name, even with an extension.
/// Apply this to filesystem components, not to arbitrary symbol names.
pub fn portable_component(name: &str) -> bool {
    if name.is_empty() || name.ends_with(['.', ' ']) {
        return false;
    }
    let stem = name
        .split('.')
        .next()
        .unwrap_or_default()
        .trim_end_matches(' ')
        .to_ascii_uppercase();
    if matches!(
        stem.as_str(),
        "AUX" | "PRN" | "CON" | "NUL" | "CONIN$" | "CONOUT$"
    ) {
        return false;
    }
    !matches!(
        stem.strip_prefix("COM")
            .or_else(|| stem.strip_prefix("LPT")),
        Some("1" | "2" | "3" | "4" | "5" | "6" | "7" | "8" | "9" | "¹" | "²" | "³")
    )
}
fn valid_budget(b: u32, r: u32, required: bool) -> bool {
    (!required && b == 0 && r == 0) || (b > 0 && b <= r && r <= MAX_INTERVAL)
}

impl Hardware {
    pub fn chip(&self) -> Result<chip::Chip<'_>, Diagnostic> {
        if let Some(c) = chip::profile(&self.mcu) {
            if self.target.is_some() {
                return Err(error(
                    "SS203",
                    "target",
                    "reviewed built-in MCU profile cannot be overridden by hardware.target",
                ));
            }
            return Ok(*c);
        }
        if let Some(target) = &self.target {
            return target.resolve(&self.mcu, &self.package);
        }
        Err(error("SS202", "mcu", "unsupported reference part"))
    }
}

impl Project {
    pub fn source<'a>(&'a self, from: &'a str) -> Option<&'a str> {
        match from.strip_prefix('@') {
            Some(name) => self
                .system
                .topics
                .iter()
                .find(|t| t.name == name)
                .map(|t| t.source.as_str()),
            None => Some(from),
        }
    }
    pub fn port(&self, path: &str) -> Option<(&Application, &Port)> {
        let (app, port) = path.split_once('.')?;
        let a = self.system.apps.iter().find(|a| a.name == app)?;
        Some((a, a.ports.iter().find(|p| p.name == port)?))
    }
    pub fn chip(&self) -> Result<chip::Chip<'_>, Diagnostic> {
        let mut c = self.hardware.chip()?;
        if let Some(offset) = self.hardware.flash_offset_bytes {
            // The resident loader owns the prefix, the application owns a
            // page-aligned subrange. No assumptions about inherited MPU state.
            let h = &self.hardware;
            if c.mcu != "STM32G474RET6"
                || self.system.mode != Mode::Standard
                || self.system.kernel.mpu
                || offset == 0
                || !offset.is_multiple_of(4096)
                || !h.flash_bytes.is_multiple_of(4096)
                || offset.checked_add(h.flash_bytes).is_none_or(|end| end > c.flash_bytes)
                || h.devices.iter().any(|d| d.name == "FLASH")
            {
                return Err(error(
                    "SS203", "flash_offset_bytes",
                    "resident loader needs flat Standard STM32G474RET6, a nonzero 4 KiB aligned prefix, a 4 KiB aligned application within Flash and no internal FLASH device",
                ));
            }
            // Bind generation, final-image checks and the recorded memory
            // layout to exactly the same physical window. Leave the catalogue intact.
            c.flash += offset;
            c.flash_bytes -= offset;
        }
        if self.system.kernel.mpu && matches!(c.driver, "c071" | "g071") && c.protected {
            // microbit has only 16 KiB of RAM and no MPU. Keep it for
            // non-isolated Standard, run the MPU tests on an ISA proxy.
            c.simulation = Some("mps2-an385");
            c.simulation_scope = "Armv6-M firmware on Cortex-M3 ISA proxy, no M0+ silicon or timer evidence";
        }
        Ok(c)
    }
    /// Keep the smaller exception stack opt-in and topology dependent.
    /// CPU and application stacks are separate. This selects a reservation,
    /// not a bound on every possible exception nesting pattern.
    pub fn compact_stack(&self) -> bool {
        let s = &self.system;
        let k = &s.kernel;
        let [app] = s.apps.as_slice() else {
            return false;
        };
        k.compact_stack
            && s.mode == Mode::Standard
            && self.chip().is_ok_and(|chip| {
                matches!(chip.driver, "f103" | "f407" | "g474" | "h743")
                    || (chip.cubemx_standard()
                        && chip.ram_bytes == 4096
                        && matches!(chip.cpu, "cortex-m0" | "cortex-m3")
                        && app.threads.len() == 1
                        && self.hardware.vendor.is_none())
            })
            && s.build.opt == "s"
            && s.build.lto
            && !k.mpu
            && !k.recovery
            && !k.tickless
            && k.frame_ticks == 0
            && !k.job_trace
            && !k.cycle_trace
            && !k.schedule_trace
            && !self.services_enabled()
            && self.hardware.devices.is_empty()
            && self.hardware.sdram.is_none()
            && !self.hardware.icache
            && !self.hardware.dcache
            && app.drivers.is_empty()
            && app.libraries.is_empty()
            && app.dynamic.is_none()
            && app.ipc.is_empty()
            && app.ports.is_empty()
            && app.budget_ticks == 0
            && app.recovery == Recovery::Resume
            && !app.shell_control
            && app.supervises.is_empty()
            && (1..=2).contains(&app.threads.len())
            && app
                .threads
                .iter()
                .all(|t| t.period_ticks == 0 && t.budget_ticks == 0 && t.deadline_ticks == 0)
    }

    pub fn exception_stack_bytes(&self) -> u32 {
        if self.system.kernel.mpu {
            16384
        } else if self.compact_stack() {
            1536
        } else {
            4096
        }
    }

    pub fn validate(&self) -> Result<(), Diagnostic> {
        let h = &self.hardware;
        let s = &self.system;
        let k = &s.kernel;
        let protected = s.mode == Mode::Protected;
        if h.version != 1 {
            return Err(error("SS201", "version", "expected schema v1"));
        }
        if s.version != 1 {
            return Err(error("SS301", "version", "expected schema v1"));
        }
        let chip = self.chip()?;
        let rates = self.validate_clocks(&chip)?;
        if let Some(v) = &h.vendor {
            v.validate(self)?;
        }
        if let Some(b) = &k.latency {
            if chip.bare()
                || k.tickless
                || b.min_cpu_hz == 0
                || b.min_cpu_hz > h.cpu_hz
                || b.stop_limit_ns == 0
                || b.max_intervals_per_budget == 0
                || b.exception_cycles == 0
                || b.masked_cycles == 0
                || b.tick_body_cycles == 0
                || b.dispatch_cycles == 0
                || b.memory_cycles == 0
                || (chip.fpu.is_some() && b.fpu_cycles == 0)
                || (k.mpu && b.mpu_cycles == 0)
            {
                return Err(error("SS333","kernel.latency",
                    "periodic Cortex-M profile, positive rate, interval count, time limit and bounds for active paths required"));
            }
        }
        if s.services.debug_snapshot
            && (protected
                || !k.mpu
                || self.shell_owner().is_none()
                || !matches!(chip.driver, "f407" | "g474" | "h743")
                || h.dcache
                || h.ram_bank != RamBank::Main
                || s.apps.iter().any(|a| a.dynamic.is_some())
                || s.apps.len() > 8
                || s.apps.iter().map(|a| a.threads.len()).sum::<usize>() > 16)
        {
            return Err(error("SS335","services.debug_snapshot",
                "snapshot needs Standard F407, G474 or H743 with MPU and Shell, main SRAM, D-cache off, up to 8 static apps and 16 threads"));
        }
        if k.job_trace
            && (!matches!(chip.driver, "f407" | "g474" | "h743")
                || protected
                || !k.mpu
                || k.tickless
                || k.recovery
                || k.frame_ticks == 0
                || k.cycle_trace
                || k.schedule_trace
                || h.dcache
                || h.ram_bank != RamBank::Main
                || s.apps
                    .iter()
                    .any(|a| a.dynamic.is_some() || a.threads.iter().any(|t| t.period_ticks == 0)))
        {
            return Err(error("SS340", "kernel.job_trace",
                "job trace needs Standard F407, G474 or H743, MPU, static periodic jobs, fixed frame, main SRAM, no D-cache, recovery or other trace"));
        }
        if k.schedule_trace
            && (!matches!(chip.driver, "f407" | "g474" | "h743")
                || protected
                || !k.mpu
                || k.tickless
                || k.frame_ticks == 0
                || k.cycle_trace
                || h.dcache
                || h.ram_bank != RamBank::Main)
        {
            return Err(error(
                "SS334",
                "kernel.schedule_trace",
                "schedule trace needs Standard F407, G474 or H743, MPU, periodic frame, main SRAM, D-cache and cycle_trace off",
            ));
        }
        if k.budget_trace
            && (!protected
                || chip.budget_timer().is_none()
                || h.dcache
                || h.ram_bank != RamBank::Main)
        {
            return Err(error(
                "SS332",
                "kernel.budget_trace",
                "budget trace needs Protected hardware compare, main SRAM and D-cache disabled",
            ));
        }
        if k.cycle_trace
            && (!matches!(chip.driver, "f407" | "g474" | "h743")
                || protected
                || !k.mpu
                || k.tickless
                || h.dcache
                || h.ram_bank != RamBank::Main)
        {
            return Err(error(
                "SS332",
                "kernel.cycle_trace",
                "cycle trace needs Standard F407, G474 or H743 with MPU, periodic ticks, main SRAM and D-cache disabled",
            ));
        }
        if let Some(test) = &s.self_test {
            if chip.bare()
                || test.expected_faults > 32
                || (test.expected_faults != 0 && (!k.mpu || !k.recovery))
            {
                return Err(error("SS331","self_test.expected_faults","ARM self-tests allow up to 32 expected exceptions with MPU and recovery, otherwise zero"));
            }
        }
        if chip.cpu_reference() && (!h.pins.is_empty() || !h.devices.is_empty()) {
            return Err(error(
                "SS207",
                "devices",
                "CPU reference models have no board pin or peripheral bindings",
            ));
        }
        let mpu = chip.supports_mpu();
        if h.ram_bank == RamBank::Dtcm && (chip.driver != "h743" || h.ram_bytes > 128 * 1024) {
            return Err(error(
                "SS209",
                "ram_bank",
                "DTCM requires H743 and at most 128 KiB of RAM",
            ));
        }
        if chip.cubemx_standard()
            && (h.mcu.starts_with("STM32H72") || h.mcu.starts_with("STM32H73"))
            && h.ram_bytes > chip.ram_bytes
        {
            return Err(error(
                "SS203", "ram_bytes",
                "exceeds the H72x/73x AXI window. Use 128 KiB or declare the board's verified target.tcm_axi_shared value (RM0468 Table 8)",
            ));
        }
        for (key, ok) in [
            ("package", h.package == chip.package),
            ("cpu_hz", h.cpu_hz == rates.cpu_hz),
            (
                "flash_bytes",
                (4096..=chip.flash_bytes).contains(&h.flash_bytes),
            ),
            (
                "ram_bytes",
                (4096..=chip.ram_bytes).contains(&h.ram_bytes) && h.ram_bytes.is_multiple_of(8),
            ),
            (
                "board",
                !h.board.trim().is_empty()
                    && h.board.len() <= 128
                    && !h.board.chars().any(char::is_control),
            ),
        ] {
            if !ok {
                return Err(error(
                    "SS203",
                    key,
                    "invalid board name, package, CPU clock or memory outside reference profile",
                ));
            }
        }
        if chip.cpu != "cortex-m7" && (h.icache || h.dcache) {
            return Err(error(
                "SS209",
                if h.icache { "icache" } else { "dcache" },
                "cache configuration requires a Cortex-M7 profile",
            ));
        }
        h.sdram_plan()?;
        if protected && (!chip.protected || !chip.mpu || chip.budget_timer().is_none()) {
            return Err(error(
                "SS407",
                "mode",
                if chip.cubemx_standard() {
                    "no matching reviewed MPU, compare, memory and reset-clock binding for this target. Check ss assess, the database revision and CMSIS identity"
                } else if !chip.mpu {
                    "Protected requires MPU regions and unprivileged thread execution on this target"
                } else {
                    "Protected requires a supported exception, budget timer and MPU context-switch port"
                },
            ));
        }
        if protected && chip.reset_protected() {
            if chip.compare_bank().is_none() {
                return Err(error("SS407", "target", "no reviewed compare bank for this exact part"));
            }
            // The IOC three-way merge stores one digest after starter preflight.
            // This reference does not select a peripheral or grant access.
            let external = h.external.iter().any(|(k, v)| {
                k != "ioc.baseline" || v.len() != 64 || !v.bytes().all(|b| b.is_ascii_hexdigit())
            });
            if !h.devices.is_empty() || !h.bindings.is_empty() || external
                || h.clock.is_some() || h.sleep_clocks.is_some()
                || h.vendor.is_some() || h.sdram.is_some() || h.icache || h.dcache || !h.remap.is_empty()
            {
                return Err(error("SS407", "devices",
                    "reset-clock Protected supports CPU, MPU and exclusive compare only. Board devices, vendor code, remaps and caches require a reviewed adapter"));
            }
        }
        if protected && k.tickless {
            return Err(error(
                "SS407",
                "kernel.tickless",
                "Protected requires a periodic window clock independent of the budget compare",
            ));
        }
        let mut dma = BTreeSet::new();
        let mut pins = BTreeSet::new();
        let mut names = BTreeSet::new();
        let mut irqs = BTreeSet::new();
        for (i, d) in h.devices.iter().enumerate() {
            let field = format!("devices[{i}]");
            if protected
                && chip
                    .budget_timer()
                    .is_some_and(|(name, irq)| d.name == name || d.irq == Some(irq))
            {
                return Err(error(
                    "SS205",
                    field,
                    format!(
                        "Protected reserves {} and IRQ {} for the budget interrupt",
                        chip.budget_timer().unwrap().0,
                        chip.budget_timer().unwrap().1
                    ),
                ));
            }
            if !identifier(&d.name) || !names.insert(&d.name) || d.name == "SysTick" {
                return Err(error(
                    "SS204",
                    field,
                    "invalid, duplicate or kernel-reserved peripheral",
                ));
            }
            d.check_events().map_err(|e|error("SS205",&field,e))?;
            if d.irq
                .is_some_and(|n| n >= chip.irq_count || !irqs.insert(n))
                || !chip.compact_stm32()&&d.event_bus()&&crate::routing::i2c(&d.name)&&d.irq.is_none_or(|n|n+1>=chip.irq_count||!irqs.insert(n+1)||protected&&chip.budget_timer().is_some_and(|(_,line)|line==n+1))
                || d.dma.as_ref().is_some_and(|d| !dma.insert(d))
            {
                return Err(error(
                    "SS205",
                    field,
                    "invalid or conflicting IRQ/DMA resource",
                ));
            }
            for pin in &d.pins {
                if !h.pins.contains_key(pin) || !pins.insert(pin) {
                    return Err(error("SS206", field, "undeclared or conflicting pin"));
                }
            }
        }
        h.validate_bindings()?;
        let devices = self.resolve_devices()?;
        if !identifier(&s.name) || s.apps.is_empty() || s.apps.len() > 32 {
            return Err(error(
                "SS302",
                "name/apps",
                "expected a valid identifier and 1..32 applications",
            ));
        }
        if k.tick_hz == 0
            || !h.cpu_hz.is_multiple_of(k.tick_hz)
            // RELOAD=0 never produces the 1-to-0 transition.
            || !(2..=0x1000000).contains(&(h.cpu_hz / k.tick_hz))
            || k.irq_bound_ticks.is_some_and(|v| v > MAX_INTERVAL)
            || k.overhead_ticks.is_some_and(|v| v > MAX_INTERVAL)
            || k.quantum_ticks > MAX_INTERVAL
            || k.frame_ticks > MAX_INTERVAL
        {
            return Err(error(
                "SS303",
                "kernel",
                "invalid SysTick divider or tick interval",
            ));
        }
        if !matches!(s.build.opt.as_str(), "0" | "1" | "2" | "3" | "s" | "z") {
            return Err(error("SS304", "build.opt", "invalid optimization level"));
        }
        if s.build.libm
            && (protected
                || k.mpu
                || k.recovery
                || s.apps.iter().any(|app| app.dynamic.is_some())
                || !matches!(chip.driver, "f407" | "g474" | "h743"))
        {
            return Err(error(
                "SS304",
                "build.libm",
                "Arm GNU libm requires static flat Standard on F407, G474 or H743 with recovery off",
            ));
        }
        if k.mpu && !mpu {
            return Err(error("SS305", "kernel.mpu", "MPU switching unavailable in this port"));
        }
        if protected
            && (!k.mpu
                || !k.enforce_permissions
                || !k.recovery
                || k.frame_ticks == 0
                || s.build.opt != "0"
                || s.build.lto
                || !s.build.lean
                || !s.build.impact)
        {
            return Err(error("SS401","mode","Protected requires MPU, permissions, recovery, windows, O0, no LTO, Lean and impact analysis"));
        }
        if s.windows.len() > 128 || s.windows.is_empty() != (k.frame_ticks == 0) {
            return Err(error(
                "SS306",
                "windows",
                "a frame and its windows must be specified together",
            ));
        }
        let mut ends = vec![0; usize::from(chip.cores())];
        for (i, w) in s.windows.iter().enumerate() {
            let cpu = s
                .apps
                .iter()
                .find(|a| a.name == w.app)
                .map_or(0, |a| usize::from(a.cpu));
            if cpu >= ends.len()
                || w.length_ticks == 0
                || w.start_ticks < ends[cpu]
                || w.start_ticks
                    .checked_add(w.length_ticks)
                    .is_none_or(|e| e > k.frame_ticks)
                || !s.apps.iter().any(|a| a.name == w.app)
            {
                return Err(error(
                    "SS307",
                    format!("windows[{i}]"),
                    "unknown owner, overlap, unsorted or outside frame",
                ));
            }
            ends[cpu] = w.start_ticks + w.length_ticks;
        }
        let mut apps = BTreeSet::new();
        let mut entries = BTreeSet::new();
        let mut bytes = 0u64;
        let mut flash_bytes = 0u64;
        let mut count = 0;
        // Check package requirements before any permissions derived from them,
        // so a mismatch points to the manifest interface that must be fixed.
        self.validate_drivers(&chip, &devices)?;
        let mut used = BTreeMap::new();
        let mut ipc_count = 0;
        let mut event_link_count = 0usize;
        let mut block_count = 0u64;
        let mut allocations = 0usize;
        let mut dyn_objects = 0usize;
        for (i, a) in s.apps.iter().enumerate() {
            let field = format!("apps[{i}]");
            if !identifier(&a.name)
                || !apps.insert(a.name.to_ascii_uppercase())
                || a.cpu >= chip.cores()
                || a.sources.is_empty()
                || a.threads.is_empty()
            {
                return Err(error(
                    "SS308",
                    field,
                    "invalid or duplicate app, missing source/thread, or CPU outside target",
                ));
            }
            if !a.libraries.is_empty()
                && (protected
                    || (a.libraries.iter().any(|l| *l != Library::Usb) && !a.sources.iter().any(|x| x.ends_with(".rs")))
                    || a.libraries.iter().collect::<BTreeSet<_>>().len() != a.libraries.len())
            {
                return Err(error("SS329",format!("{field}.libraries"),"third-party extensions require Standard and distinct library names. The USB CDC adapter also supports C. Other libraries require Rust"));
            }
            if a.libraries.contains(&Library::Usb) && (!self.usb_enabled() ||
                !a.permissions.iter().any(|p| h.controller(&p.device)=="USB" && p.exclusive)) {
                return Err(error("SS329",format!("{field}.libraries"),"CDC requires the exclusive USB owner and a configured USB device"));
            }
            if a.sources
                .iter()
                .any(|src| crate::vendor::reference_path(src))
            {
                return Err(error("SS341", format!("{field}.sources"),
                    "select CubeMX and drivers/stm32 sources explicitly through hardware.vendor"));
            }
            if a.sources.iter().any(|src| !portable_source(src)) {
                return Err(error(
                    "SS309",
                    format!("{field}.sources"),
                    "expected a portable relative .c or .rs path without reserved device names",
                ));
            }
            if a.recovery == Recovery::RestartJob && (!a.restart_safe || a.dynamic.is_some()) {
                return Err(error(
                    "SS327",
                    format!("{field}.recovery"),
                    "restart_job requires a declared idempotent static entry boundary",
                ));
            }
            if !valid_budget(a.budget_ticks, a.replenish_ticks, protected)
                || (k.frame_ticks > 0 && !s.windows.iter().any(|w| w.app == a.name))
            {
                return Err(error(
                    "SS310",
                    field,
                    "invalid application budget/replenishment or no CPU supply",
                ));
            }
            if protected
                && (a.dynamic.is_some()
                    || !a.ram_bytes.is_power_of_two()
                    || !a.flash_bytes.is_power_of_two()
                    || a.flash_bytes < 256
                    || a.ram_bytes < 256)
            {
                return Err(error(
                    "SS402",
                    field,
                    "Protected requires fixed power-of-two partitions and no dynamic resources",
                ));
            }
            if let Some(d) = &a.dynamic {
                allocations += usize::from(d.allocations);
                dyn_objects += usize::from(d.objects);
                let slots = u32::from(d.threads);
                let minimum = u64::from(d.heap_bytes)
                    + u64::from(d.stack_bytes)
                    + u64::from(d.allocations) * 24
                    + u64::from(d.objects) * 96
                    + u64::from(d.threads) * 128;
                if u64::from(d.total_bytes) < minimum
                    || allocations > 256
                    || dyn_objects > 256
                    || d.entries.len() > 256
                    || d.entries
                        .iter()
                        .any(|e| !identifier(e) || !entries.insert(e))
                    || (d.heap_bytes == 0) != (d.allocations == 0)
                    || !d.heap_bytes.is_multiple_of(8)
                    || (slots == 0) != d.entries.is_empty()
                    || (slots != 0
                        && (!d.stack_bytes.is_multiple_of(8 * slots)
                            || d.stack_bytes / slots < 256))
                    || (d.threads == 0) != (d.stack_bytes == 0)
                    || d.total_bytes == 0
                {
                    return Err(error(
                        "SS311",
                        format!("{field}.dynamic"),
                        "invalid resource quota",
                    ));
                }
                count += usize::from(d.threads);
            }
            let mut stacks = 0u64;
            let mut recipients = BTreeSet::new();
            for (j, t) in a.threads.iter().enumerate() {
                let path = format!("{field}.threads[{j}]");
                if t.priority >= 32 {
                    return Err(error(
                        "SS312",
                        format!("{path}.priority"),
                        "priority must be 0..31",
                    ));
                }
                if t.threshold.is_some_and(|v| v > t.priority) {
                    return Err(error(
                        "SS312",
                        format!("{path}.threshold"),
                        "threshold must not exceed priority",
                    ));
                }
                if t.stack_bytes < 256 || t.stack_bytes % 8 != 0 {
                    return Err(error(
                        "SS312",
                        format!("{path}.stack_bytes"),
                        "stack must be at least 256 B and 8-byte aligned",
                    ));
                }
                if !identifier(&t.entry)
                    || !entries.insert(&t.entry)
                    || (a.pool_bytes() > 0 && !recipients.insert(t.entry.to_ascii_uppercase()))
                {
                    return Err(error(
                        "SS312",
                        format!("{path}.entry"),
                        "invalid or duplicate entry symbol",
                    ));
                }
                if !valid_budget(t.budget_ticks, t.replenish_ticks, protected)
                    || t.wcet_ticks.is_some_and(|v| v == 0 || v > MAX_INTERVAL)
                    || t.period_ticks > MAX_INTERVAL
                    || t.deadline_ticks > MAX_INTERVAL
                    || (protected && t.deadline_ticks == 0 && !t.best_effort_without_deadline(a))
                    || (t.period_ticks > 0 && t.deadline_ticks > t.period_ticks)
                {
                    return Err(error(
                        "SS313",
                        path,
                        "invalid thread budget, period or deadline",
                    ));
                }
                count += 1;
                stacks += u64::from(t.stack_bytes);
            }
            let min = stacks
                + a.pool_bytes()
                + u64::from(a.dynamic.as_ref().map_or(0, |d| d.total_bytes));
            if a.ram_bytes > 0 && u64::from(a.ram_bytes) < min {
                return Err(error("SS314", field, "stacks/pools exceed application RAM"));
            }
            bytes += min.max(u64::from(a.ram_bytes));
            flash_bytes += u64::from(a.flash_bytes);
            if a.supervises
                .iter()
                .any(|peer| peer == &a.name || !s.apps.iter().any(|b| &b.name == peer))
            {
                return Err(error(
                    "SS323",
                    format!("{field}.supervises"),
                    "unknown or self-directed supervisor edge",
                ));
            }
            if s.build.lto
                && (a.shell_control
                    || !a.supervises.is_empty()
                    || a.recovery == Recovery::RestartApp)
            {
                return Err(error(
                    "SS324",
                    "build.lto",
                    "application reinitialization requires independent data sections, disable LTO",
                ));
            }
            let mut ipc_names = BTreeSet::new();
            for (j, obj) in a.ipc.iter().enumerate() {
                ipc_count += 1;
                let valid = match obj.kind {
                    IpcKind::Semaphore => obj.capacity > 0 && obj.initial <= obj.capacity,
                    IpcKind::Queue | IpcKind::Stream => obj.capacity > 0 && obj.initial == 0,
                    IpcKind::Message => obj.capacity >= 3 && obj.initial == 0,
                    IpcKind::Pool => {
                        block_count += u64::from(obj.capacity);
                        obj.initial == 0
                            && obj.capacity > 0
                            && block_count <= 256
                            && obj
                                .block_bytes
                                .is_some_and(|n| (4..=1024).contains(&n) && n.is_multiple_of(4))
                    }
                    IpcKind::WaitSet => {
                        let mut seen = BTreeSet::new();
                        obj.initial == 0
                            && obj.capacity == 0
                            && (1..=32).contains(&obj.members.len())
                            && obj.members.iter().all(|name| {
                                seen.insert(name)
                                    && a.ipc.iter().any(|item| {
                                        item.name == *name
                                            && matches!(
                                                item.kind,
                                                IpcKind::Semaphore
                                                    | IpcKind::Queue
                                                    | IpcKind::Event
                                                    | IpcKind::Stream
                                                    | IpcKind::Message
                                                    | IpcKind::Pool
                                            )
                                    })
                            })
                    }
                    IpcKind::Mutex | IpcKind::Event => obj.capacity == 0 && obj.initial == 0,
                };
                if !valid && obj.kind == IpcKind::Pool {
                    return Err(error("SS322",format!("{field}.ipc[{j}]"),"Pool needs 1..256 slots, total <= 256, block_bytes 4..1024 aligned to 4 and initial=0"));
                }
                if !valid
                    || (obj.kind != IpcKind::Pool && obj.block_bytes.is_some())
                    || ipc_count > 256
                    || (obj.kind != IpcKind::WaitSet && !obj.members.is_empty())
                    || !identifier(&obj.name)
                    || !ipc_names.insert(obj.name.to_ascii_uppercase())
                    || obj.ceiling.is_some_and(|v| v >= 32)
                    || (obj.kind != IpcKind::Mutex && (obj.ceiling.is_some() || obj.recursive))
                    || (obj.kind != IpcKind::Queue && obj.overflow != Overflow::Reject)
                {
                    return Err(error(
                        "SS322",
                        format!("{field}.ipc[{j}]"),
                        "invalid IPC name, capacity, policy or quota. WaitSet needs 1..32 distinct local readable members",
                    ));
                }
                bytes += match obj.kind {
                    IpcKind::Queue => u64::from(obj.capacity) * 4,
                    IpcKind::Stream | IpcKind::Message => u64::from(obj.capacity),
                    _ => 0,
                };
            }
            let links = a
                .event_links()
                .map_err(|msg| error("SS322", format!("{field}.{}", msg.field), msg.reason))?;
            event_link_count += links.len();
            if event_link_count > 512 {
                return Err(error(
                    "SS322",
                    format!("{field}.ipc"),
                    "maximum 512 event links per image",
                ));
            }
            let mut ports = BTreeSet::new();
            for (j, p) in a.ports.iter().enumerate() {
                if !p.valid_record(chip.bare()) {
                    return Err(error(
                        "SS315",
                        format!("{field}.ports[{j}]"),
                        "u32, u8 and bytes4 use zero size/version. A custom type needs Cortex-M, message_bytes 1..512, schema_version 1..65535 and State, Queue or Buffer",
                    ));
                }
                if !identifier(&p.name)
                    || !ports.insert(p.name.to_ascii_uppercase())
                    || p.accepts.is_empty()
                    || !identifier(&p.data_type)
                {
                    return Err(error(
                        "SS315",
                        format!("{field}.ports"),
                        "invalid port contract or duplicate name",
                    ));
                }
            }
            for (j, p) in a.permissions.iter().enumerate() {
                let issue = |msg: &str| {
                    error(
                        "SS316",
                        format!("{field}.permissions[{j}]"),
                        format!("{}: {msg}", p.device),
                    )
                };
                let device = h
                    .devices
                    .iter()
                    .zip(&devices)
                    .find(|(d, _)| d.name == h.controller(&p.device))
                    .map(|(_, d)| d)
                    .ok_or_else(|| issue("device not declared in hardware.toml"))?;
                h.bound_permission(p)
                    .validate_target(device, chip.flash..chip.flash + h.flash_bytes, k.mpu)
                    .map_err(issue)?;
                // The owner of an exclusive controller may declare several disjoint
                // ranges (for example a receive filter and a transmit interval).
                if let Some((owner, exclusive)) =
                    used.insert(h.controller(&p.device), (i, p.exclusive))
                {
                    if exclusive != p.exclusive || (exclusive && owner != i) {
                        return Err(issue(
                            "all grants must be shared or exclusive to the same application",
                        ));
                    }
                }
            }
        }
        self.check_flash_owner()?;
        for (i, (source, resolved)) in h.devices.iter().zip(&devices).enumerate() {
            if source.name=="DMA2D" && resolved.enabled && !used.get("DMA2D").is_some_and(|(_,e)| *e){
                return Err(error("SS208",format!("devices[{i}]"),"enabled DMA2D requires one exclusive surface owner"));
            }
            if source.name=="FMC" && resolved.enabled && !used.get("FMC").is_some_and(|(_,e)| *e){
                return Err(error("SS208",format!("devices[{i}]"),"enabled FMC requires an exclusive SDRAM owner"));
            }
            if crate::lptim::instance(&source.name)&&resolved.enabled&&!used.get(source.name.as_str()).is_some_and(|(_,e)|*e){
                return Err(error("SS208",format!("devices[{i}]"),"LPTIM needs an exclusive read and write owner"));
            }
            if source.name == "USB" && resolved.enabled && !used.get("USB").is_some_and(|(_,exclusive)| *exclusive) {
                return Err(error("SS208",format!("devices[{i}]"),"USB needs one exclusive application owner"));
            }
            if let Some(can) = &resolved.can {
                let issue = |message| error("SS208", format!("devices[{i}]"), message);
                if !used
                    .get(source.name.as_str())
                    .is_some_and(|(_, exclusive)| *exclusive)
                {
                    return Err(issue("CAN tickets require an exclusive application owner"));
                }
                let mut reads = s
                    .apps
                    .iter()
                    .flat_map(|a| &a.permissions)
                    .filter(|p| {
                        h.controller(&p.device) == source.name && p.rights.contains(&Right::Read)
                    })
                    .peekable();
                if reads.peek().is_some() {
                    for (lo, hi) in can.ranges() {
                        if !reads.clone().any(|g| g.first <= lo && hi <= g.last) {
                            return Err(issue("CAN receive grant must cover every accepted filter, including extended ID bit 31"));
                        }
                    }
                }
            }
            if source.routed(chip.driver)&&crate::routing::timer(&source.name)
                && !s.apps.iter().flat_map(|a|&a.permissions).any(|g|h.controller(&g.device)==source.name
                   &&g.exclusive&&g.rights.contains(&Right::Manage)&&g.first==0&&g.last==0) {
                return Err(error("SS208",format!("devices[{i}]"),"routed timer needs one exclusive owner with manage on 0 to start"));
            }
            if crate::routing::uart(&source.name) && source.event_bus()
                && !used.get(source.name.as_str()).is_some_and(|(_, exclusive)| *exclusive) {
                return Err(error("SS208",format!("devices[{i}]"),"event_irq on UART needs an exclusive application owner"));
            }
            if source.uart_rx_irq()
                && !s.apps.iter().flat_map(|a| &a.permissions).any(|p| {
                    h.controller(&p.device) == source.name
                        && p.exclusive
                        && p.rights.contains(&Right::Read)
                })
            {
                return Err(error(
                    "SS208",
                    format!("devices[{i}]"),
                    "rx_irq requires an exclusive application owner with UART read permission",
                ));
            }
            if matches!(source.name.as_str(), "SDIO" | "SDMMC1" | "SDMMC2" | "QUADSPI")
                && resolved.parameter != 0
                && !used.contains_key(source.name.as_str())
            {
                return Err(error(
                    "SS208",
                    format!("devices[{i}]"),
                    "block mode requires an exclusive owner",
                ));
            }
        }
        if count > 32 || bytes > u64::from(h.ram_bytes) || flash_bytes > u64::from(h.flash_bytes) {
            return Err(error(
                "SS317",
                "apps",
                "thread limit or physical memory exceeded",
            ));
        }
        let mut topics = BTreeSet::new();
        for t in &s.topics {
            if !identifier(&t.name)
                || !topics.insert(&t.name)
                || self
                    .port(&t.source)
                    .is_none_or(|(_, p)| p.direction != Direction::Output)
            {
                return Err(error("SS318", "topics", "invalid topic or publisher"));
            }
        }
        let mut inputs = BTreeSet::new();
        let mut clients = BTreeSet::new();
        if s.connections.len() > 32 || s.apps.iter().any(|a| a.ports.len() > 256) {
            return Err(error(
                "SS325",
                "connections",
                "V1 allows 32 routes and 256 ports per application",
            ));
        }
        for (i, c) in s.connections.iter().enumerate() {
            let field = format!("connections[{i}]");
            let src = self.source(&c.from).and_then(|p| self.port(p));
            let dst = self.port(&c.to);
            let (Some((_, out)), Some((_, input))) = (src, dst) else {
                return Err(error("SS319", field, "unknown topic or endpoint"));
            };
            if out.message_bytes != input.message_bytes
                || out.schema_version != input.schema_version
            {
                return Err(error(
                    "SS320",
                    field,
                    "message_bytes and schema_version must match both endpoints",
                ));
            }
            if out.direction != Direction::Output
                || input.direction != Direction::Input
                || out.data_type != input.data_type
                || !input.accepts.contains(&c.channel)
                || !out.accepts.contains(&c.channel)
                || !inputs.insert(&c.to)
                || c.capacity == 0
                || c.max_age_ticks > MAX_INTERVAL
                || (matches!(c.channel, Channel::State | Channel::Event | Channel::Rpc)
                    && c.capacity != 1)
                || (c.channel == Channel::Rpc && !clients.insert(self.source(&c.from)))
                || (c.channel == Channel::Stream && out.data_type != "u8")
                || (out.message_bytes == 0
                    && c.channel == Channel::Buffer
                    && out.data_type != "bytes4")
                || (out.message_bytes == 0
                    && !matches!(c.channel, Channel::Stream | Channel::Buffer)
                    && out.data_type != "u32")
                || (c.shared && c.channel != Channel::State)
                || (protected && c.overflow == Overflow::Block)
            {
                return Err(error(
                    "SS320",
                    field,
                    "contract, capacity, single-writer or blocking policy violation",
                ));
            }
        }
        let payload: u64 = s
            .connections
            .iter()
            .map(|c| u64::from(c.capacity) * 24)
            .sum();
        let records = self.record_plan()?;
        if payload + bytes + u64::from(records.bytes) > u64::from(h.ram_bytes) {
            return Err(error("SS326", "connections", "message storage exceeds RAM"));
        }
        self.partitions()?;
        self.validate_services()?;
        if chip.bare() {
            self.validate_bare(&chip)?;
        }
        let mut commands = BTreeSet::new();
        for cmd in &s.commands {
            if !s.apps.iter().any(|a| a.name == cmd.app)
                || !identifier(&cmd.handler)
                || !identifier(&cmd.command)
                || !commands.insert((&cmd.app, &cmd.command))
            {
                return Err(error(
                    "SS321",
                    "commands",
                    "invalid command, handler or owner",
                ));
            }
        }
        Ok(())
    }
}

#[derive(Debug, Clone, Serialize)]
pub struct Partition {
    pub app: String,
    pub flash: u32,
    pub flash_bytes: u32,
    pub ram: u32,
    pub ram_bytes: u32,
    pub stacks: Vec<u32>,
}
impl Project {
    pub fn partitions(&self) -> Result<Vec<Partition>, Diagnostic> {
        self.partitions_for(false)
    }
    pub fn partitions_for(&self, simulation: bool) -> Result<Vec<Partition>, Diagnostic> {
        if !self.system.kernel.mpu {
            return Ok(Vec::new());
        }
        if self.system.build.lto {
            return Err(error(
                "SS404",
                "build.lto",
                "isolated application linking does not support LTO",
            ));
        }
        let chip = self.chip()?;
        let map = chip.memory(simulation, self.hardware.ram_bank);
        let kernel_ram = chip.isolated_kernel_reserve(self.system.mode);
        let mut flash = map.flash + self.hardware.flash_bytes;
        let mut ram = map.ram + self.hardware.ram_bytes;
        let mut result = Vec::new();
        for (i, app) in self.system.apps.iter().enumerate() {
            let f = app.flash_bytes;
            let r = app.ram_bytes;
            let issue = || {
                error("SS405",format!("apps[{i}]"),"MPU partition must be static, power of two, fit the target and leave kernel space")
            };
            if app.dynamic.is_some()
                || f < 1024
                || r < 1024
                || !f.is_power_of_two()
                || !r.is_power_of_two()
            {
                return Err(issue());
            }
            flash = flash.checked_sub(f).ok_or_else(issue)? & !(f - 1);
            ram = ram.checked_sub(r).ok_or_else(issue)? & !(r - 1);
            if flash < map.flash + 0x4000 || ram < map.ram + kernel_ram {
                return Err(issue());
            }
            let mut high = ram + r;
            let mut stacks = Vec::new();
            for t in &app.threads {
                if chip.thumb1() && !t.stack_bytes.is_multiple_of(chip.mpu_guard_bytes()) {
                    return Err(error("SS405", format!("apps[{i}].threads"),
                        "M0+ MPU stack_bytes must be a multiple of 256, including its 256-byte guard"));
                }
                if !t.stack_bytes.is_multiple_of(32)
                    || t.stack_bytes < 512
                    || t.stack_bytes > high - ram
                {
                    return Err(issue());
                }
                high -= t.stack_bytes;
                stacks.push(high);
            }
            if high - ram < 32 {
                return Err(issue());
            }
            result.push(Partition {
                app: app.name.clone(),
                flash,
                flash_bytes: f,
                ram,
                ram_bytes: r,
                stacks,
            });
        }
        Ok(result)
    }
}

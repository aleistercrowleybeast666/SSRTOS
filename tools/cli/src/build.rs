use super::{apps, Fallible, Project};
use serde_json::{json, Value};
use ss_config::Mode;
use std::{
    fs,
    path::{Path, PathBuf},
    process::Command,
};

pub struct Builder {
    pub(super) root: PathBuf,
    pub(super) dir: PathBuf,
    pub out: PathBuf,
    pub(super) destination: PathBuf,
    _lock: fs::File,
    pub(super) p: Project,
    pub(super) sim: bool,
    pub(super) commands: Vec<Vec<String>>,
}

pub(super) fn text(path: &Path) -> String {
    let s = path.to_string_lossy();
    s.strip_prefix(r"\\?\").unwrap_or(&s).to_string()
}
pub(super) fn write_json(path: &Path, value: &impl serde::Serialize) -> Fallible<()> {
    fs::write(path, format!("{}\n", serde_json::to_string_pretty(value)?))?;
    Ok(())
}

impl Builder {
    pub fn new(root: &Path, dir: &Path, sim: bool, generate_only: bool) -> Fallible<Self> {
        let dir = dir.canonicalize()?;
        if !dir.join("system.toml").is_file() || !dir.join("hardware.toml").is_file() {
            return Err("SS013 not an SSRTOS project".into());
        }
        let _lock = super::output::lock(&dir)?;
        let root=&crate::sdk_link::resolve(root,&dir)?;
        let p = Project::read(&dir)?;
        if !sim && !generate_only && p.chip()?.driver == "rvvirt" {
            return Err("SS531 QEMU_RV32_VIRT is simulation-only, use ss test".into());
        }
        if !sim && dir.starts_with(root.join("tests/simulation")) {
            return Err("SS509 use ss test for simulation-only fixtures".into());
        }
        if sim && p.hardware.flash_offset_bytes.is_some() {
            return Err("SS512 the CPU proxy has no resident loader for an offset application".into());
        }
        if sim && (p.hardware.clock.is_some() || p.hardware.sleep_clocks.is_some()) {
            return Err("SS512 the CPU proxy cannot apply or validate board clock plans".into());
        }
        if sim && p.system.kernel.budget_trace {
            return Err("SS512 budget_trace requires the physical compare timer; disable this measurement for CPU simulation".into());
        }
        if sim && super::gen::requires_board(&p)? {
            return Err("SS512 this CPU proxy cannot execute the configured peripheral IP".into());
        }
        let profile = if generate_only {
            "generated"
        } else if sim {
            "simulation"
        } else {
            "build"
        };
        let (out, destination) = super::output::prepare(&dir, profile)?;
        Ok(Self {
            _lock,
            destination,
            dir,
            root: root.to_owned(),
            out,
            p,
            sim,
            commands: vec![],
        })
    }
    pub fn generate(&self) -> Fallible<()> {
        if self.p.chip()?.bare() {
            return super::bare::generate(self);
        }
        let sys = &self.p.system;
        let hw = &self.p.hardware;
        write_json(&self.out.join("resolved.json"), &self.p)?;
        super::vendor::describe(self)?;
        write_json(
            &self.out.join("timing.json"),
            &super::analysis::timing(&self.p),
        )?;
        let mut declarations = String::new();
        let mut objects = String::new();
        let mut notes = 0;
        declarations += &super::gen::ipc(&self.p, &self.out)?;
        apps::headers(&self.p, &self.out)?;
        super::services::plan::generate(&self.p, &self.out)?;
        declarations += &super::services::generate(&self.p, &self.out)?;
        declarations += &apps::tables(&self.p);
        declarations += &super::gen::devices(&self.p, &self.out)?;
        let mut count = 0;
        let mut stacks = 0;
        for (app, a) in sys.apps.iter().enumerate() {
            if !sys.kernel.mpu && a.libraries.contains(&ss_config::Library::Usb) {
                declarations += &format!("extern crate user_{app}_cdc;\n");
            }
            for (i, source) in a.sources.iter().enumerate() {
                if !sys.kernel.mpu && source.ends_with(".rs") {
                    declarations += &format!("extern crate user_{app}_{i};\n");
                }
            }
            for t in &a.threads {
                let (name, priority, threshold, bytes) = (
                    &t.entry,
                    t.priority,
                    t.threshold.unwrap_or(t.priority),
                    t.stack_bytes,
                );
                let entry_alias = format!("__ss_entry_{count}");
                let name = if sys.kernel.mpu { &entry_alias } else { name };
                let slot = if t.notify {
                    notes += 1;
                    notes - 1
                } else {
                    255
                };
                declarations +=
                    &format!("extern \"C\" {{ #[link_name=\"{name}\"] fn thread_{count}(); }}\n");
                objects+=&format!("ThreadDef{{app:{app},priority:{priority},threshold:{threshold},notify:{slot},entry:thread_{count},stack_bytes:{bytes}}},\n");
                count += 1;
                stacks += bytes;
            }
        }
        declarations += &super::gen::dynamic(&self.p, &mut objects, &mut count, &mut stacks);
        let chip = self.p.chip()?;
        let map = chip.memory(self.sim, hw.ram_bank);
        let areas = self.p.partitions_for(self.sim)?;
        if sys.kernel.mpu {
            declarations += &self.partition_sources(&areas)?;
            stacks = 0;
        }
        declarations += &super::gen::timing(&self.p);
        if ((sys.kernel.cycle_trace || sys.kernel.job_trace) && !self.sim)
            || sys.kernel.schedule_trace
        {
            declarations += &format!("const CYCLE_HZ:u32={};\n", hw.cpu_hz);
        }
        let rates = self.p.rates()?;
        if !self.sim && sys.mode == Mode::Protected {
            let counts = rates
                .budget_hz
                .ok_or("SS407 missing physical budget rate")?
                / sys.kernel.tick_hz;
            declarations += &format!("const BUDGET_COUNTS:u32={counts};\n");
            if chip.reset_protected() {
                let clock = chip.compare_bank().ok_or("SS407 missing reviewed budget clock")?;
                declarations += &format!(
                    "const RESET_COMPARE:ss_stm32::budget::Clock=ss_stm32::budget::Clock::{clock:?};\n"
                );
            }
        }
        if self.p.card_idma(false) {
            declarations += &format!("const CARD_DATA_DIV:u16={};\n",rates.sdmmc_data_div.unwrap_or(0));
        }
        if self.p.card_idma(true) {
            declarations += &format!("const CARD2_DATA_DIV:u16={};\n",rates.sdmmc2_data_div.unwrap_or(0));
        }
        if hw.clock.is_some() || self.p.supplementary_setup() {
            let serial=["USART1","USART2","QUADSPI"].map(|name|rates.driver_hz(name,chip.driver).unwrap_or(0));
            declarations += &format!("const SERIAL_HZ:[u32;3]={serial:?};\n");
            let card = ["SDIO","SDMMC1","SDMMC2"].iter().find_map(|n|rates.peripheral_hz.get(*n)).copied().unwrap_or(0);
            declarations += &format!("const CARD_KERNEL_HZ:u32={card};\n");
            let plan = self.p.clock_plan()?;
            declarations += &format!(
                "const BUS_HZ:[u32;4]={:?};\nstatic CLOCK_STEPS:[[u32;5];{}]={:?};\nstatic CLOCK_CHECKS:[[u32;3];{}]={:?};\n",
                rates.bus(), plan.steps.len(), plan.steps, plan.checks.len(), plan.checks);
        }
        let cycles = rates.systick_hz / sys.kernel.tick_hz;
        let quantum = sys.kernel.quantum_ticks;
        let bindings = format!(
            "{declarations}
const THREAD_COUNT:usize={count};
const NOTIFY_COUNT:usize={notes};
const STACK_BYTES:usize={stacks};
const TICK_CYCLES:u32={cycles};
const QUANTUM:Tick={quantum};
static THREADS:[ThreadDef;THREAD_COUNT]=[{objects}];\n"
        );
        fs::write(
            self.out.join("bindings.rs"),
            super::metadata::tables(&self.p, self.sim, bindings)?,
        )?;
        let bdma=self.p.bdma_slots()?;
        let mut script = fs::read_to_string(self.root.join("arch/arm/link.ld.in"))?
            .replace("@FLASH_BASE@", &format!("{:#x}", map.flash))
            .replace("@RAM_BASE@", &format!("{:#x}", map.ram))
            .replace("@FLASH_BYTES@", &hw.flash_bytes.to_string())
            .replace(
                "@RAM_BYTES@",
                &areas
                    .last()
                    .map_or(chip.ram_limit(self.sim,hw.ram_bytes), |a| a.ram - map.ram)
                    .to_string(),
            )
            .replace("@MSP_BYTES@", &self.p.exception_stack_bytes().to_string());
        if bdma != 0 {
            if self.sim || chip.driver!="h743" || bdma>8 {
                return Err("SS208 BDMA requires an H743 target with dedicated D3 SRAM4".into())
            }
            let span=bdma*64+self.p.frame_plan()?.d3_bytes as usize;
            script=script.replace("/* @BDMA_MEMORY@ */",&format!(
                "D3 (rw) : ORIGIN = 0x38000000, LENGTH = {span}"))
                .replace("/* @BDMA_SECTION@ */",&format!(
                ".ss_bdma (NOLOAD) : ALIGN(32) {{ KEEP(*(.ss.bdma)) }} > D3\n    ASSERT(SIZEOF(.ss_bdma) == {span}, \"invalid SRAM4 allocation\")"));
        }
        fs::write(
            self.out.join("link.ld"),
            apps::layout(&self.p, self.partition_script(script, &areas)),
        )?;
        Ok(())
    }
    pub(super) fn run(&mut self, tool: &str, args: &[String]) -> Fallible<String> {
        if self.p.system.mode == Mode::Protected {
            super::policy::check_command(tool, args, &self.p.chip()?)?;
        }
        self.commands.push(
            std::iter::once(tool.to_owned())
                .chain(args.iter().cloned())
                .collect(),
        );
        write_json(&self.out.join("commands.json"), &self.commands)?;
        let mut command = Command::new(tool);
        if tool == "rustc" || tool == crate::esp::xtrust() {
            if let Some(id) = args
                .get(3)
                .and_then(|n| n.strip_prefix("user_"))
                .and_then(|n| n.split('_').next())
            {
                command.env(
                    "SS_APP_CONFIG",
                    text(&self.out.join(format!("app_{id}/config.rs"))),
                );
            }
        }
        let result = command
            .current_dir(&self.out)
            .args(args)
            .env("SS_FIXTURE", &self.p.system.name)
            .env("SS_BINDINGS", text(&self.out.join("bindings.rs")))
            .output()
            .map_err(|e| format!("SS502 cannot launch {tool}: {e}"))?;
        let stderr = String::from_utf8_lossy(&result.stderr);
        if !result.status.success() {
            let detail = format!(
                "SS503 {tool} failed ({})\n{stderr}\n{}",
                result.status,
                String::from_utf8_lossy(&result.stdout)
            );
            let mut failure = super::source::compiler_failure(&self.dir, &self.p, detail);
            if args.iter().any(|a| a == "-Tlink.ld" || a == "-Clink-arg=-Tlink.ld") {
                super::memory::link_failure(&self.p, self.sim, &mut failure);
            }
            return Err(failure.into());
        }
        if !stderr.is_empty() {
            eprint!("{stderr}");
        }
        Ok(String::from_utf8(result.stdout)?)
    }
    pub(super) fn rust(
        &mut self,
        name: &str,
        path: &Path,
        deps: &[&str],
        runtime: bool,
    ) -> Fallible<()> {
        let chip = self.p.chip()?;
        let opt = &self.p.system.build.opt;
        let mut flags = vec![
            text(path),
            "--edition=2021".into(),
            "--crate-name".into(),
            name.into(),
            format!("--target={}", chip.target),
            "-Cpanic=abort".into(),
            "-Ccodegen-units=1".into(),
            format!("-Copt-level={opt}"),
            "-Ldependency=.".into(),
            format!("--remap-path-prefix={}=/sdk", text(&self.root)),
            format!("--remap-path-prefix={}=/project", text(&self.dir)),
            if runtime {
                "--crate-type=staticlib".into()
            } else {
                "--crate-type=rlib".into()
            },
            if runtime && self.p.system.build.lto {
                "-Clto=fat".into()
            } else {
                "-Clto=off".into()
            },
            "-o".into(),
            format!("lib{name}.{}", if runtime { "a" } else { "rlib" }),
        ];
        let xtensa = chip.driver == "esp32s3";
        if xtensa {
            flags.extend([
                format!("--sysroot={}", crate::esp::xtsysroot()),
                "-Crelocation-model=static".into(),
            ]);
        }
        if runtime && chip.bare() && !xtensa {
            let kind = flags
                .iter_mut()
                .find(|s| s.as_str() == "--crate-type=staticlib")
                .unwrap();
            *kind = "--crate-type=bin".into();
            *flags.last_mut().unwrap() = "firmware.elf".into();
            flags.extend([
                "-Crelocation-model=static".into(),
                "-Clink-arg=-Tlink.ld".into(),
                "-Clink-arg=--no-relax".into(),
                "-Clink-arg=--threads=1".into(),
                "-Clink-arg=-Map=firmware.map".into(),
            ]);
            for (ai, a) in self.p.system.apps.iter().enumerate() {
                for (si, path) in a.sources.iter().enumerate() {
                    if path.ends_with(".c") {
                        flags.push(format!("-Clink-arg=user_{ai}_{si}.o"));
                    }
                }
            }
        }
        // v8.1-M uses the scalar Armv8-M Mainline Rust target. Avoid enabling
        // MVE state until the context adapter explicitly supports it.
        if chip.cpu == "cortex-m7" {
            flags.push("-Ctarget-cpu=cortex-m7".into());
            if chip.fpu == Some("fpv5-sp-d16") {
                flags.push("-Ctarget-feature=-fp64".into());
            }
        } else if (chip.cpu_reference() || chip.cubemx_standard()
            || (matches!(chip.driver, "c071" | "g071") && self.p.system.mode == Mode::Protected))
            && matches!(
                chip.cpu,
                "cortex-m0" | "cortex-m0plus" | "cortex-m1" | "cortex-m23" | "cortex-m33" | "cortex-m35p"
            )
        {
            flags.push(format!("-Ctarget-cpu={}", chip.cpu));
        }
        let user = name
            .strip_prefix("user_")
            .and_then(|s| s.split('_').next())
            .and_then(|s| s.parse::<usize>().ok());
        if user.is_some() {
            flags.push(format!("--emit=link,dep-info={name}.d"));
        }
        for (i, app) in self.p.system.apps.iter().enumerate() {
            if app.libraries.is_empty() {
                continue;
            }
            let path = format!("app_{i}/extensions/{}/release", chip.target);
            if user == Some(i) {
                flags.extend([
                    "--extern".into(),
                    format!("ss_extensions={path}/libss_extensions.rlib"),
                ]);
            }
            if user==Some(i) && app.libraries.contains(&ss_config::Library::Usb) && name!=format!("user_{i}_cdc"){
                flags.extend(["--extern".into(),format!("ss_cdc=libuser_{i}_cdc.rlib")]);
            }
            if user == Some(i) || runtime {
                flags.push(format!("-Ldependency={path}/deps"));
            }
        }
        if name == "ss_stm32" {
            for feature in super::gen::selection::features(&self.p)? {
                flags.extend(["--cfg".into(), feature]);
            }
        }
        if runtime {
            flags.extend(["--cfg".into(), format!("ss_{}", chip.driver)]);
            if chip.compact_stm32() {
                flags.extend(["--cfg".into(),"ss_v6m".into(),"--cfg".into(),"ss_compact_stm32".into()]);
            }
            for feature in super::services::features(&self.p) {
                flags.extend(["--cfg".into(), feature.into()]);
            }
            for (active, feature) in [
                (self.p.hardware.clock.is_some(), "ss_clock_plan"),
                (self.p.supplementary_setup(), "ss_vendor_gates"),
                (apps::enabled(&self.p), "ss_apps"),
                (self.p.compact_stack(), "ss_compact_stack"),
                (super::gen::direct_tick(&self.p), "ss_direct_tick"),
                (self.p.system.kernel.mpu, "ss_mpu"),
                (chip.cubemx_standard() && chip.cpu == "cortex-m7" && self.p.system.kernel.mpu, "ss_reset_m7"),
                (apps::lifecycle(&self.p), "ss_lifecycle"),
                (apps::ports(&self.p), "ss_ports"),
                (self.p.uses_records(), "ss_records"),
                (super::gen::timed(&self.p), "ss_time"),
                (
                    !self.sim && self.p.system.mode == Mode::Protected,
                    "ss_cycle_budget",
                ),
                (
                    !self.sim && self.p.system.kernel.budget_trace,
                    "ss_budget_trace",
                ),
                (self.p.system.kernel.tickless, "ss_tickless"),
                (!self.sim && self.p.system.kernel.cycle_trace, "ss_cycles"),
                (self.p.system.kernel.schedule_trace, "ss_schedule_trace"),
                (!self.sim && self.p.system.kernel.job_trace, "ss_job_trace"),
                (super::gen::drivers(&self.p), "ss_driver"),
                (super::gen::ip_routes(&self.p), "ss_routes"),
                (super::gen::fdcan(&self.p), "ss_fdcan"),
                (self.p.exti_enabled(), "ss_exti"),
                (self.p.afio_map()? != 0, "ss_afio"),
                (self.p.has_timer_routes(), "ss_wave"),
                (self.p.has_capture(), "ss_capture"),
                (self.p.has_burst(), "ss_burst"),
                (self.p.has_frames(),"ss_frame"),
                (self.p.frame_plan()?.main_bytes>0,"ss_frame_main"),
                (self.p.bdma_slots()? != 0, "ss_bdma"),
                (self.p.burst_slots()? > self.p.bdma_slots()?, "ss_burst_main"),
                (self.p.burst_uart(), "ss_uart_burst"),
                (self.p.uart_events(), "ss_uart_events"),
                (self.p.has_dma2d(), "ss_dma2d"),
                (self.p.split_uart(),"ss_uart_split"),
                (self.p.has_scan(), "ss_adc_scan"),
                (self.p.bus_recovery(),"ss_bus_recover"),
                (self.p.has_lptim(),"ss_lptim"),
                (self.p.hardware.flash_writable(),"ss_iflash"),
                (self.p.hardware.fmc_enabled(),"ss_fmc"),
                (self.p.usb_enabled(),"ss_usb"),
                (self.p.watchdogs(),"ss_hw_watchdog"),
                (self.p.rtc_enabled(),"ss_rtc"),
                (self.p.dac_pair(),"ss_dac_pair"),
                (self.p.uart_line(),"ss_line"),
                (self.p.has_lin(),"ss_lin"),
                (self.p.restore_dac(),"ss_own_dac"),
                (!self.p.bus_irqs().is_empty(),"ss_bus_irq"),
                (super::gen::can_tx(&self.p), "ss_can_tx"),
                (
                    super::gen::owned_controller(&self.p, &["TIM1", "TIM2"])
                        || self.p.has_timer_routes(),
                    "ss_own_tim",
                ),
                (
                    super::gen::owned_controller(&self.p, &["CAN1", "FDCAN1"]),
                    "ss_own_can",
                ),
                (super::gen::qspi(&self.p), "ss_qspi"),
                (super::gen::timer_control(&self.p), "ss_timer_control"),
                (super::gen::sd_read(&self.p), "ss_sd_read"),
                (self.p.native_storage(), "ss_media"),
                (super::gen::media_only(&self.p), "ss_media_only"),
                (super::gen::sd_read(&self.p) && self.p.block_card(true).is_some(), "ss_sd_read_second"),
                (self.p.named_card(false), "ss_card"),
                (self.p.card_idma(false), "ss_card_idma"),
                (self.p.card_wide(false), "ss_card_wide"),
                (self.p.named_card(true), "ss_card2"),
                (self.p.card_idma(true), "ss_card2_idma"),
                (self.p.card_wide(true), "ss_card2_wide"),
                (self.p.native_nor(), "ss_nor"),
                (super::gen::stepped_bus(&self.p), "ss_bus"),
                (super::gen::stepped_adc(&self.p), "ss_adc_step"),
                (super::gen::uart_rx_irq(&self.p)||self.p.ring_uart(), "ss_uart_rx"),
                (super::gen::uart_rx_irq(&self.p), "ss_rx_irq"),
                (self.p.ring_uart(), "ss_uart_ring"),
                (
                    !self.sim && (self.p.hardware.icache || self.p.hardware.dcache),
                    "ss_cache",
                ),
                (!self.sim && self.p.hardware.icache, "ss_icache"),
                (!self.sim && self.p.hardware.dcache, "ss_dcache"),
                (
                    self.p.hardware.devices.iter().any(|d| d.dma.is_some()),
                    "ss_dma",
                ),
            ] {
                if active {
                    flags.extend(["--cfg".into(), feature.into()]);
                }
            }
        }
        if runtime && self.p.system.apps.iter().any(|a| a.dynamic.is_some()) {
            flags.extend(["--cfg".into(), "ss_dynamic".into()]);
        }
        if runtime && self.p.system.apps.iter().any(|a| !a.ipc.is_empty()) {
            flags.extend(["--cfg".into(), "ss_ipc".into()]);
            for feature in super::gen::ipc_features(&self.p) {
                flags.extend(["--cfg".into(), feature.into()]);
            }
        }
        if self.sim {
            flags.extend(["--cfg".into(), "ss_simulation".into()]);
        }
        for dep in deps {
            flags.extend(["--extern".into(), format!("{dep}=lib{dep}.rlib")]);
        }
        if xtensa {
            self.run(&crate::esp::xtrust(), &flags)?;
        } else {
            self.run("rustc", &flags)?;
        }
        Ok(())
    }
    pub fn compile(&mut self) -> Fallible<Value> {
        if self.p.chip()?.bare() {
            return super::bare::compile(self);
        }
        let toolchain = super::policy::inspect(&self.root, &self.dir, &self.p, self.sim)?;
        write_json(&self.out.join("toolchain.json"), &toolchain)?;
        let proof = if self.p.system.build.lean || self.p.system.mode == Mode::Protected {
            Some(super::proof::run(self)?)
        } else {
            None
        };
        let root = self.root.clone();
        let apps = self.p.system.apps.clone();
        let build = self.p.system.build.clone();
        let hw = self.p.hardware.clone();
        let chip = hw.chip()?;
        let feature = if chip.driver == "v81m" { "+nomve" } else { "" };
        let mut abi = vec!["-mthumb".to_owned(), format!("-mcpu={}{feature}", chip.cpu)];
        if let Some(fpu) = chip.fpu {
            abi.extend([format!("-mfpu={fpu}"), "-mfloat-abi=hard".into()]);
        } else {
            abi.push("-mfloat-abi=soft".into());
        }
        let mut flags: Vec<String> = abi
            .iter()
            .map(|s| s.to_string())
            .chain([
                format!("-O{}", build.opt),
                if build.lto {
                    "-flto".into()
                } else {
                    "-fno-lto".into()
                },
                "-ffreestanding".into(),
                "-fno-short-enums".into(),
                "-ffunction-sections".into(),
                "-fdata-sections".into(),
                "-Wall".into(),
                "-Wextra".into(),
                "-Werror".into(),
                "-std=c11".into(),
                format!("-I{}", text(&root.join("sdk/c/include"))),
                "-I.".into(),
                format!("-ffile-prefix-map={}=/project", text(&self.dir)),
            ])
            .collect();
        flags.push(format!("-DSS_SIMULATION={}", u8::from(self.sim)));
        if !self.sim && self.p.system.mode == Mode::Protected {
            flags.push("-DSS_CYCLE_BUDGET=1".into());
        }
        flags.push(format!(
            "-DSS_CYCLE_TRACE={}",
            u8::from(!self.sim && self.p.system.kernel.cycle_trace)
        ));
        let mut objects = vec![];
        let reset = if chip.thumb1() { "entry_v6m" } else { "entry" };
        for file in [reset, "syscalls"]
            .into_iter()
            .chain(self.p.native_storage().then_some("media"))
        {
            let mut a: Vec<_> = abi.iter().map(|s| s.to_string()).collect();
            for feature in super::services::features(&self.p) {
                a.push(format!("-D{}", feature.to_ascii_uppercase()));
            }
            if self.p.system.mode == Mode::Protected {
                a.extend(["-O0".into(), "-fno-lto".into()]);
            }
            if super::gen::direct_tick(&self.p) {
                a.push("-DSS_DIRECT_TICK".into());
            }
            if self.p.compact_stack() {
                a.push("-DSS_COMPACT_STACK".into());
            }
            if self.p.system.kernel.mpu {
                a.push("-DSS_MPU".into());
            }
            if self.sim {
                a.push("-DSS_SIMULATION".into());
            }
            if super::gen::drivers(&self.p) {
                a.push("-DSS_DRIVER".into());
                if super::gen::stepped_bus(&self.p) {
                    a.push("-DSS_BUS".into());
                }
                if super::gen::uart_rx_irq(&self.p)||self.p.ring_uart() {
                    a.push("-DSS_UART_RX".into());
                }
                if super::gen::sd_read(&self.p) {
                    a.push("-DSS_SD_READ".into());
                }
                if super::gen::timer_control(&self.p) {
                    a.push("-DSS_TIMER_CONTROL".into());
                }
                if super::gen::qspi(&self.p) {
                    a.push("-DSS_QSPI".into());
                }
                if self.p.bus_recovery() { a.push("-DSS_BUS_RECOVER".into()); }
                if self.p.has_lptim(){a.push("-DSS_LPTIM".into());}
                if self.p.hardware.flash_writable(){a.push("-DSS_IFLASH".into());}
                if self.p.hardware.fmc_enabled(){a.push("-DSS_FMC".into());}
                if self.p.usb_enabled(){a.push("-DSS_USB".into());}
                if self.p.watchdogs(){a.push("-DSS_HW_WATCHDOG".into());}
                if self.p.rtc_enabled(){a.push("-DSS_RTC".into());}
                if self.p.dac_pair(){a.push("-DSS_DAC_PAIR".into());}
                if self.p.has_lin(){a.push("-DSS_LIN".into());}
                if self.p.uart_line(){a.push("-DSS_LINE".into());}
                if self.p.has_scan() { a.push("-DSS_ADC_SCAN".into()); }
                if self.p.uart_events() { a.push("-DSS_UART_EVENTS".into()); }
                if self.p.has_dma2d() { a.push("-DSS_DMA2D".into()); }
                if self.p.has_frames(){a.push("-DSS_FRAME".into());}
                if self.p.burst_uart() { a.push("-DSS_UART_BURST".into()); }
                if self.p.has_capture() {
                    a.push("-DSS_CAPTURE".into());
                }
                if self.p.exti_enabled() {
                    a.push("-DSS_EXTI".into());
                }
                if super::gen::can_tx(&self.p) {
                    a.push("-DSS_CAN_TX".into());
                }
                if super::gen::fdcan(&self.p) {
                    a.push("-DSS_FDCAN".into());
                }
            }
            if self.p.hardware.devices.iter().any(|d| d.dma.is_some()) {
                a.push("-DSS_DMA".into());
            }
            if super::gen::timed(&self.p) {
                a.push("-DSS_TIME".into());
                if !self.sim && self.p.system.mode == Mode::Protected {
                    a.push("-DSS_CYCLE_BUDGET".into());
                    let (_, irq) = chip.budget_timer().ok_or("SS407 missing compare source")?;
                    a.push(format!("-DSS_BUDGET_IRQ={irq}"));
                    if self.p.system.kernel.budget_trace {
                        a.push("-DSS_BUDGET_TRACE".into());
                    }
                }
            }
            if apps::ports(&self.p) {
                a.push("-DSS_PORTS".into());
            }
            if self.p.uses_records() {
                a.push("-DSS_RECORDS".into());
            }
            if apps::lifecycle(&self.p) {
                a.push("-DSS_LIFECYCLE".into());
            }
            if apps.iter().any(|a| a.dynamic.is_some()) {
                a.push("-DSS_DYNAMIC".into());
            }
            for feature in super::gen::ipc_features(&self.p) {
                a.push(format!("-D{}", feature.to_ascii_uppercase()));
            }
            a.extend([
                "-c".into(),
                format!("-DSS_IRQ_COUNT={}", chip.irq_count),
                text(&root.join(format!("arch/arm/{file}.S"))),
                "-o".into(),
                format!("{file}.o"),
            ]);
            self.run("arm-none-eabi-gcc", &a)?;
            objects.push(format!("{file}.o"));
        }
        self.rust("ss_core", &root.join("core/src/lib.rs"), &[], false)?;
        self.rust(
            "ss_kernel",
            &root.join("kernel/src/lib.rs"),
            &["ss_core"],
            false,
        )?;
        let mut rust_deps = vec!["ss_core".to_owned(), "ss_kernel".to_owned()];
        if apps
            .iter()
            .any(|a| !a.ipc.is_empty() || a.dynamic.is_some())
        {
            self.rust(
                "ss_comm",
                &root.join("comm/src/lib.rs"),
                &["ss_core", "ss_kernel"],
                false,
            )?;
            rust_deps.push("ss_comm".into());
        }
        if apps.iter().any(|a| a.dynamic.is_some()) {
            self.rust(
                "ss_dynamic",
                &root.join("dynamic/src/lib.rs"),
                &["ss_core", "ss_kernel", "ss_comm"],
                false,
            )?;
            rust_deps.push("ss_dynamic".into());
        }
        if apps::enabled(&self.p) {
            self.rust("ss_app", &root.join("app/src/lib.rs"), &["ss_core"], false)?;
            rust_deps.push("ss_app".into());
        }
        if super::gen::drivers(&self.p)
            || self.p.hardware.clock.is_some()
            || self.p.supplementary_setup()
            || self.p.system.kernel.mpu
            || (!self.sim
                && (self.p.system.kernel.cycle_trace
                    || self.p.hardware.icache
                    || self.p.hardware.dcache))
        {
            self.rust("ss_arm", &root.join("arch/arm/lib.rs"), &["ss_core"], false)?;
            rust_deps.push("ss_arm".into());
        }
        if super::gen::selection::needs_platform(&self.p, self.sim) {
            self.rust(
                "ss_driver",
                &root.join("driver/src/lib.rs"),
                &["ss_core", "ss_kernel"],
                false,
            )?;
            self.rust(
                "ss_stm32",
                &root.join("platform/stm32/src/lib.rs"),
                &["ss_core", "ss_driver", "ss_arm"],
                false,
            )?;
            rust_deps.extend(["ss_driver".into(), "ss_stm32".into()]);
        }
        if self.p.services_enabled() {
            self.rust(
                "ss_service",
                &root.join("service/src/lib.rs"),
                &["ss_core"],
                false,
            )?;
            rust_deps.push("ss_service".into());
        }
        // -ffreestanding permits GCC to emit these four helpers. In an MPU
        // build the kernel's compiler_builtins are deliberately unreachable.
        if self.p.system.kernel.mpu
            && (!self.p.system.services.storage_instances.is_empty()
                || apps
                    .iter()
                    .any(|app| app.sources.iter().any(|p| p.ends_with(".c"))))
        {
            let mut args = flags.clone();
            args.extend([
                "-fno-tree-loop-distribute-patterns".into(),
                "-c".into(),
                text(&root.join("sdk/c/src/ss_memory.c")),
                "-o".into(),
                "ss_memory.o".into(),
            ]);
            self.run("arm-none-eabi-gcc", &args)?;
        }
        if build.libm {
            // Newlib's domain and range handlers reference __errno even with
            // -nostdlib. Static thread IDs index independent BSS cells. This
            // convention is for thread code, never IRQ handlers or the kernel.
            let threads: usize = apps.iter().map(|a| a.threads.len()).sum();
            let shim = r#"#include "ss_kernel.h"
int *__errno(void)
{
    static int errors[SS_STATIC_THREADS + 1];
    SsId id = ss_kernel_thread_id();
    return &errors[id < SS_STATIC_THREADS ? id : SS_STATIC_THREADS];
}
"#;
            fs::write(self.out.join("ss_math_errno.c"), shim)?;
            let mut args = flags.clone();
            args.extend([
                format!("-DSS_STATIC_THREADS={threads}"),
                "-c".into(),
                "ss_math_errno.c".into(),
                "-o".into(),
                "ss_math_errno.o".into(),
            ]);
            self.run("arm-none-eabi-gcc", &args)?;
            objects.push("ss_math_errno.o".into());
        }
        let mut sdk_built = false;
        for (ai, app) in apps.iter().enumerate() {
            if !app.libraries.is_empty() {
                let libraries = app
                    .libraries
                    .iter()
                    .map(|l| l.name())
                    .collect::<Vec<_>>()
                    .join(",");
                let mut args=vec!["build".to_string()];
                // The image is linked by a separate rustc. Cargo otherwise
                // strips the LLVM bitcode needed by the final fat LTO pass.
                if self.p.system.build.lto {
                    args.extend(["--config".into(),"profile.release.lto=true".into()]);
                }
                if root.join("project-sdk.json").is_file(){
                    args.extend(["--offline".to_string(),"--config".to_string(),text(&root.join(".cargo/config.toml"))]);
                }
                args.extend([
                        "--manifest-path".into(),
                        text(&root.join("service/extensions/Cargo.toml")),
                        "--locked".into(),
                        "--release".into(),
                        format!("--target={}", chip.target),
                        format!("--target-dir=app_{ai}/extensions"),
                        "--no-default-features".into(),
                        format!("--features={libraries}"),
                    ]);
                self.run("cargo",&args)?;
            }
            let mut local = Vec::new();
            let mut rust_sources = Vec::new();
            if app.libraries.contains(&ss_config::Library::Usb) {
                if !sdk_built {
                    self.rust("ss", &root.join("sdk/rust/src/lib.rs"), &["ss_core"], false)?;
                    sdk_built = true;
                }
                let name=format!("user_{ai}_cdc");
                self.rust(&name,&root.join("service/extensions/adapter/cdc.rs"),&["ss"],false)?;
                if self.p.system.kernel.mpu {
                    rust_sources.push(name);
                } else {
                    rust_deps.push(name);
                }
            }
            let vendor = self.p.vendor(&app.name).cloned();
            let sources = self.p.build_sources(app).cloned().collect::<Vec<_>>();
            let extra = super::vendor::flags(self, vendor.as_ref())?;
            for (i, src) in sources.iter().enumerate() {
                let source = self
                    .dir
                    .join(src)
                    .canonicalize()
                    .map_err(|e| format!("SS504 {src}: {e}"))?;
                if !source.starts_with(&self.dir) {
                    return Err("SS505 source escapes project".into());
                }
                let name = format!("user_{ai}_{i}");
                if src.ends_with(".c") {
                    let mut args = flags.clone();
                    args.push(format!("-Iapp_{ai}"));
                    args.extend(extra.iter().cloned());
                    if ss_config::vendor::reference_path(src) {
                        // Upstream ST HAL/LL sources may have unused callback parameters;
                        // user translation units keep strict -Wall -Wextra -Werror.
                        args.push("-Wno-unused-parameter".into());
                    }
                    args.extend(["-MMD".into(), "-MF".into(), format!("{name}.d")]);
                    if self.sim {
                        args.push(format!(
                            "-I{}",
                            text(&root.join("tests/simulation/include"))
                        ));
                    }
                    // Application directories share explicit project contracts only.
                    // Keep this after SDK and generated headers. -MMD records
                    // per-application dependencies for verification and impact.
                    if src.starts_with("apps/") {
                        let contracts = self.dir.join("include");
                        if contracts.try_exists()? {
                            if !contracts.is_dir() || contracts.canonicalize()? != contracts {
                                return Err("SS450 redirected project include directory".into());
                            }
                            args.push(format!("-I{}", text(&contracts)));
                        }
                        // Only the host gets the direct package include path.
                        // Do not search a global directory of third-party drivers.
                        for package in &app.drivers {
                            let base = format!("drivers/{}", package.name);
                            if package.sources.iter().any(|f| f.rsplit_once('/').is_some_and(|(d, _)| d == base)) {
                                let folder = self.dir.join(base);
                                if !folder.is_dir() || folder.canonicalize()? != folder {
                                    return Err("SS450 redirected package directory".into());
                                }
                                args.push(format!("-I{}", text(&folder)));
                            }
                        }
                    }
                    let unit = if self.p.system.mode == Mode::Protected {
                        // Inspect and compile the very same preprocessor output. Keep
                        // the line markers for source diagnostics, and retain .i as evidence.
                        let unit = format!("{name}.i");
                        args.extend([
                            "-Wdate-time".into(),
                            "-E".into(),
                            text(&source),
                            "-o".into(),
                            unit.clone(),
                        ]);
                        self.run("arm-none-eabi-gcc", &args)?;
                        super::policy::check_c(&fs::read(self.out.join(&unit))?)?;
                        args = flags.clone();
                        unit
                    } else {
                        text(&source)
                    };
                    args.extend(["-c".into(), unit, "-o".into(), format!("{name}.o")]);
                    self.run("arm-none-eabi-gcc", &args)?;
                    if self.p.hardware.vendor.is_some() {
                        super::vendor::check_symbols(self, &name, src)?;
                    }
                    if self.p.system.kernel.mpu {
                        local.push(format!("{name}.o"));
                    } else {
                        objects.push(format!("{name}.o"));
                    }
                } else {
                    if !sdk_built {
                        self.rust("ss", &root.join("sdk/rust/src/lib.rs"), &["ss_core"], false)?;
                        sdk_built = true;
                    }
                    self.rust(&name, &source, &["ss"], false)?;
                    if self.p.system.kernel.mpu {
                        rust_sources.push(name);
                    } else {
                        rust_deps.push(name);
                    }
                }
            }
            let mut generated = vec![];
            for (name, path) in super::services::plan::sources(&self.p, ai) {
                generated.push((name, root.join("sdk/c/src").join(path)));
            }
            if let Some(v)=vendor.as_ref(){
                if !v.bridges(&self.p)?.is_empty(){
                    generated.push(("vendor_bridge", self.out.join("ss_vendor_bridge.c")));
                }
            }
            if vendor.is_some() {
                generated.push(("hal_time", self.out.join("ss_hal_time.c")));
            }
            if self.p.hardware.fmc_enabled() && app.permissions.iter().any(|g|self.p.hardware.controller(&g.device)=="FMC") {
                generated.push(("sdram",root.join("sdk/c/src/ss_sdram.c")));
            }
            if self.p.shell_owner() == Some(ai) {
                generated.push(("shell", root.join("sdk/c/src/ss_shell.c")));
            }
            if self.p.system.commands.iter().any(|cmd| cmd.app == app.name) {
                generated.push(("dispatch", self.out.join(format!("app_{ai}/ss_dispatch.c"))));
            }
            for (suffix, src) in generated {
                let mut args = flags.clone();
                let obj = format!("user_{ai}_{suffix}.o");
                if suffix=="vendor_bridge"{
                    args.extend(extra.iter().cloned());
                    args.extend(["-MMD".into(),"-MF".into(),format!("user_{ai}_bridge.d")]);
                }
                args.extend([
                    format!("-Iapp_{ai}"),
                    "-c".into(),
                    text(&src),
                    "-o".into(),
                    obj.clone(),
                ]);
                self.run("arm-none-eabi-gcc", &args)?;
                if self.p.system.kernel.mpu {
                    local.push(obj);
                } else {
                    objects.push(obj);
                }
            }
            if self.p.system.kernel.mpu {
                if app.sources.iter().any(|p| p.ends_with(".c"))
                    || !super::services::plan::sources(&self.p, ai).is_empty()
                {
                    local.push("ss_memory.o".into());
                }
                self.link_partition(ai, &flags, &mut local, &rust_sources)?;
            }
        }
        if self.p.system.kernel.mpu {
            self.embed_partitions(&flags)?;
            objects.push("partition_images.o".into());
        }
        self.rust(
            "runtime",
            &root.join("arch/arm/runtime.rs"),
            &rust_deps.iter().map(String::as_str).collect::<Vec<_>>(),
            true,
        )?;
        let mut link = flags;
        link.extend(super::vendor::bridge::link(&self.p)?);
        link.extend([
            "-nostdlib".into(),
            "-Tlink.ld".into(),
            "-Wl,--gc-sections,--build-id=none,--no-relax,-z,noexecstack,-Map=firmware.map".into(),
            "-o".into(),
            "firmware.elf".into(),
        ]);
        link.extend(objects);
        link.extend(["-Wl,--start-group".into(), "libruntime.a".into()]);
        if build.libm {
            link.push("-lm".into());
        }
        link.extend(["-lgcc".into(), "-Wl,--end-group".into()]);
        self.run("arm-none-eabi-gcc", &link)?;
        for (format, ext) in [("binary", "bin"), ("ihex", "hex")] {
            self.run(
                "arm-none-eabi-objcopy",
                &[
                    "-O".into(),
                    format.into(),
                    "firmware.elf".into(),
                    format!("firmware.{ext}"),
                ],
            )?;
        }
        super::gen::selection::audit(&self.p, self.sim, &self.commands)?;
        let size = self.run("arm-none-eabi-size", &["firmware.elf".into()])?;
        if self.p.system.mode == Mode::Protected {
            super::policy::audit(&self.out, &self.commands, &self.p.chip()?)?;
        }
        let image = ss_verify::inspect(&self.dir, &self.out, self.sim)
            .map_err(|e| format!("SS430 image verification failed: {e}"))?;
        write_json(&self.out.join("image.json"), &image)?;
        let report = json!({"elf":text(&self.destination.join("firmware.elf")),"size":size,
            "flash_programmed":image["flash"]["programmed_bytes"],"ram_reserved":image["ram"]["all_banks_bytes"],"image":image["outcome"],
            "mode":self.p.system.mode,"status":if self.p.system.mode==Mode::Protected{"PROTECTED"}else{"STANDARD"},"simulation":self.sim,"lean_theorems":proof.as_ref().map(|v|&v["theorems"])});
        Ok(report)
    }

    pub fn simulate(&self) -> Fallible<String> {
        if self.p.chip()?.bare() {
            return super::bare::simulate(self);
        }
        if !self.sim {
            return Err("SS506 simulation build required".into());
        }
        super::smoke::run(self)
    }
}

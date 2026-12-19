//! Configuration and tool selection for the experimental bare targets.
//! Shared validation, app headers, dependencies, evidence and output locks
//! are the same as on Cortex-M.
use crate::{
    apps,
    build::{text, write_json, Builder},
    gen, policy, Fallible, Project,
};
use serde_json::{json, Value};
use std::{
    fs,
    path::{Path, PathBuf},
    process::{Command, Stdio},
    time::{Duration, Instant},
};

pub(super) fn objcopy() -> Fallible<PathBuf> {
    let rustc = Command::new("rustc")
        .args(["--print", "sysroot"])
        .output()?;
    let version = Command::new("rustc").arg("-vV").output()?;
    let v = String::from_utf8(version.stdout)?;
    let host = v
        .lines()
        .find_map(|l| l.strip_prefix("host: "))
        .ok_or("SS502 rustc host unavailable")?;
    let name = if cfg!(windows) {
        "rust-objcopy.exe"
    } else {
        "rust-objcopy"
    };
    let file = Path::new(String::from_utf8(rustc.stdout)?.trim())
        .join("lib/rustlib")
        .join(host)
        .join("bin")
        .join(name);
    if !file.is_file() {
        return Err("SS502 unable to find rust-objcopy in Rust host sysroot".into());
    }
    Ok(file)
}

fn routes(p: &Project) -> Fallible<String> {
    let mut code = String::new();
    let mut wires = String::new();
    let endpoint = |path: &str| -> Fallible<(usize, usize)> {
        let (a, x) = p.port(path).ok_or("SS530 missing AMP endpoint")?;
        Ok((
            p.system.apps.iter().position(|v| v.name == a.name).unwrap(),
            a.ports.iter().position(|v| v.name == x.name).unwrap(),
        ))
    };
    for (index, c) in p.system.connections.iter().enumerate() {
        let src = endpoint(&c.from)?;
        let dst = endpoint(&c.to)?;
        code += &format!(
            "static LANE_{index}:port::Lane<{}>=port::Lane::new();\n",
            c.capacity
        );
        wires += &format!("port::Route{{src:{src:?},dst:{dst:?},channel:&LANE_{index}}},\n");
    }
    code += &format!(
        "static ROUTES:[port::Route;{}]=[{wires}];\n",
        p.system.connections.len()
    );
    Ok(code)
}

pub(super) fn generate(b: &Builder) -> Fallible<()> {
    let p = &b.p;
    let chip = p.chip()?;
    let s = &p.system;
    let out = &b.out;
    write_json(&out.join("resolved.json"), p)?;
    write_json(&out.join("timing.json"), &crate::analysis::timing(p))?;
    gen::ipc(p, out)?;
    apps::headers(p, out)?;
    let mut source = String::new();
    let mut tasks = String::new();
    let mut owners = String::new();
    let mut limits = String::new();
    let mut bind = String::new();
    let mut slots = vec![String::new(); chip.cores() as usize];
    let mut count = 0;
    let mut enabled = 0u32;
    let mut note_counts = vec![0usize; usize::from(chip.cores())];
    let mut offset = 0;
    let mut topology = Vec::new();
    for (i, app) in s.apps.iter().enumerate() {
        owners += &format!("{},", app.cpu);
        limits += &format!(
            "Limit{{budget:{},replenish:{}}},",
            app.budget_ticks, app.replenish_ticks
        );
        for (j, name) in app.sources.iter().enumerate() {
            if name.ends_with(".rs") {
                source += &format!("extern crate user_{i}_{j};\n")
            }
        }
        for t in &app.threads {
            if t.notify {
                enabled |= 1 << count;
                note_counts[app.cpu as usize] += 1;
            }
            let symbol = &t.entry;
            // Numeric Rust names permit entries which are Rust keywords.
            source += &format!("extern \"C\" {{#[link_name={symbol:?}] fn entry_{count}();}}\n");
            tasks+=&format!("Task{{entry:entry_{count},offset:{offset},bytes:{},app:{i},cpu:{},priority:{},notify:{}}},\n",
                t.stack_bytes,app.cpu,t.priority,u8::from(t.notify));
            bind+=&format!("Binding{{priority:{},threshold:{},job:Job{{app:{i},limit:Limit{{budget:{},replenish:{}}},period:0,deadline:0}}}},\n",
                 t.priority,t.threshold.unwrap_or(t.priority),t.budget_ticks,t.replenish_ticks);
            topology.push(json!({"thread":count,"entry":symbol,"app":app.name,"cpu":app.cpu,"stack_offset":offset,"stack_bytes":t.stack_bytes}));
            offset += t.stack_bytes;
            count += 1;
        }
    }
    for w in &s.windows {
        let i = s.apps.iter().position(|a| a.name == w.app).unwrap();
        slots[s.apps[i].cpu as usize] += &format!(
            "Window{{app:{i},start:{},length:{}}},",
            w.start_ticks, w.length_ticks
        );
    }
    let lists = slots.iter().map(|v| format!("[{v}],")).collect::<String>();
    let mut digest = if chip.driver == "esp32s3" {
        *b"SSXT3201"
    } else {
        *b"SSRV3201"
    }
    .to_vec();
    digest.extend([
        u8::from(b.sim),
        chip.cores(),
        count as u8,
        s.apps.len() as u8,
    ]);
    use sha2::{Digest, Sha256};
    digest.extend(Sha256::digest(serde_json::to_vec(p)?));
    let k = &s.kernel;
    let notes = note_counts.into_iter().max().unwrap();
    source += &format!(
        "
const COUNT:usize={count};
const NOTES:usize={notes};
const ENABLED:u32={enabled};
const APPS:usize={};
const CORES:usize={};
const WINDOWS:usize={};
const STACK_BYTES:usize={offset};
const HZ:u32={};
const FRAME:u32={};
const QUANTUM:u32={};
#[used] #[link_section=\".ss.config\"] static CONFIG:[u8;44]={digest:?};
#[used] #[link_section=\".ss.tasks\"] static TASKS:[Task;COUNT]=[{tasks}];
static LIMITS:[Limit;APPS]=[{limits}];
static SLOTS:[[Window;WINDOWS];CORES]=[{lists}];
const MAP:Partition<CORES,APPS,COUNT>=match Partition::new([{owners}],[{bind}]) {{
    Ok(p)=>p,Err(_)=>panic!(\"invalid binding\"),
}};
static JOBS:[Job;COUNT]=MAP.jobs();
",
        s.apps.len(),
        chip.cores(),
        s.windows.len() / chip.cores() as usize,
        k.tick_hz,
        k.frame_ticks,
        k.quantum_ticks
    );
    if chip.cores() > 1 {
        source += &routes(p)?;
    }
    write_json(
        &out.join("cpu.json"),
        &json!({"threads":topology,"cpus":chip.cores(),
        "model":chip.simulation,"migration":false,"windows":s.windows,"routes":s.connections,
        "hardware_verified":false,"wcet":null,"cache_coherency":"requires platform confirmation",
        "shared_bus_latency":null,"max_ipi_latency":null,"wireless_enabled":false}),
    )?;
    fs::write(out.join("bindings.rs"), source)?;
    fs::copy(
        b.root.join(match chip.driver {
            "esp32c3" => "platform/esp32/c3/link.ld",
            "esp32s3" => "platform/esp32/s3/link.ld",
            _ => "platform/virt/link.ld",
        }),
        out.join("link.ld"),
    )?;
    Ok(())
}

pub(super) fn compile(b: &mut Builder) -> Fallible<Value> {
    let toolchain = policy::inspect(&b.root, &b.dir, &b.p, b.sim)?;
    write_json(&b.out.join("toolchain.json"), &toolchain)?;
    let root = b.root.clone();
    let xtensa = b.p.chip()?.driver == "esp32s3";
    for (name, file, deps) in [
        ("ss_core", "core/src/lib.rs", &[] as &[&str]),
        ("ss_kernel", "kernel/src/lib.rs", &["ss_core"]),
        ("ss_amp", "multicore/src/lib.rs", &["ss_core", "ss_kernel"]),
        ("ss", "sdk/rust/src/lib.rs", &["ss_core"]),
    ] {
        b.rust(name, &root.join(file), deps, false)?;
    }
    let mut deps = vec![
        "ss_core".to_owned(),
        "ss_kernel".to_owned(),
        "ss_amp".to_owned(),
    ];
    for (i, app) in b.p.system.apps.clone().iter().enumerate() {
        for (j, relative) in app.sources.iter().enumerate() {
            let source = crate::inputs::local(&b.dir, relative)?;
            let name = format!("user_{i}_{j}");
            if relative.ends_with(".rs") {
                b.rust(&name, &source, &["ss"], false)?;
                deps.push(name);
            } else {
                let mut options = vec![
                    "-std=c11".to_owned(),
                    format!("-DSS_SIMULATION={}", u8::from(b.sim)),
                    "-ffreestanding".into(),
                    "-fno-common".into(),
                    "-fno-short-enums".into(),
                    "-fno-builtin".into(),
                    "-ffunction-sections".into(),
                    "-fdata-sections".into(),
                    "-Wall".into(),
                    "-Wextra".into(),
                    "-Werror".into(),
                    format!("-Iapp_{i}"),
                    format!("-I{}", text(&root.join("sdk/c/include"))),
                    "-MMD".into(),
                    "-MF".into(),
                    format!("{name}.d"),
                    format!("-O{}", b.p.system.build.opt),
                ];
                options.extend(["-c".into(), text(&source), "-o".into(), format!("{name}.o")]);
                if xtensa {
                    options.push("-mtext-section-literals".into());
                    b.run(&crate::esp::xtcc(), &options)?;
                } else {
                    options.push(
                        if b.p.chip()?.driver == "esp32c3" {
                            "-march=rv32imc_zicsr"
                        } else {
                            "-march=rv32imac_zicsr"
                        }
                        .into(),
                    );
                    options.push("-mabi=ilp32".into());
                    b.run(&crate::esp::rvcc(), &options)?;
                }
            }
        }
    }
    b.rust(
        "ss_runtime",
        &root.join("arch/common/runtime.rs"),
        &deps.iter().map(String::as_str).collect::<Vec<_>>(),
        true,
    )?;
    let convert = if xtensa {
        crate::esp::link_s3(b)?;
        crate::esp::xtcopy()
    } else {
        text(&objcopy()?)
    };
    for (format, ext) in [("binary", "bin"), ("ihex", "hex")] {
        if ext == "bin" && b.p.chip()?.driver.starts_with("esp32") {
            crate::esp::pack(b)?;
            continue;
        }
        b.run(
            &convert,
            &[
                "-O".into(),
                format.into(),
                "firmware.elf".into(),
                format!("firmware.{ext}"),
            ],
        )?;
    }
    let image = ss_verify::inspect(&b.dir, &b.out, b.sim)
        .map_err(|e| format!("SS430 experimental image failed: {e}"))?;
    write_json(&b.out.join("image.json"), &image)?;
    Ok(
        json!({"elf":text(&b.destination.join("firmware.elf")),"flash_programmed":image["flash"]["programmed_bytes"],
       "ram_reserved":image["ram"]["loaded_or_reserved"],"image":image["outcome"],"mode":"Standard","status":"STANDARD_EXPERIMENTAL",
       "simulation":b.sim,"verified_protected":false,"lean_theorems":null}),
    )
}

pub(super) fn simulate(b: &Builder) -> Fallible<String> {
    if b.p.chip()?.driver.starts_with("esp32") {
        return crate::esp::simulate(b);
    }
    let log = b.out.join("simulation.log");
    let file = fs::File::create(&log)?;
    let mut child = Command::new("qemu-system-riscv32")
        .current_dir(&b.out)
        .args([
            "-machine",
            "virt",
            "-m",
            "32M",
            "-smp",
            "2",
            "-bios",
            "none",
            "-kernel",
            "firmware.elf",
            "-display",
            "none",
            "-monitor",
            "none",
            "-serial",
            "stdio",
            "-no-reboot",
            "-icount",
            "shift=0,align=off,sleep=off",
            "-nic",
            "none",
        ])
        .stdin(Stdio::null())
        .stdout(file.try_clone()?)
        .stderr(file)
        .spawn()?;
    let start = Instant::now();
    let timed_out = loop {
        if child.try_wait()?.is_some() {
            break false;
        }
        if start.elapsed() > Duration::from_secs(15) || fs::metadata(&log)?.len() > 256 * 1024 {
            let _ = child.kill();
            break true;
        }
        std::thread::sleep(Duration::from_millis(20));
    };
    let status = child.wait()?;
    let result = fs::read_to_string(log)?;
    if timed_out
        || !status.success()
        || !result
            .lines()
            .any(|l| l == format!("PASS SSRTOS {} RV32 virt", b.p.system.name))
    {
        return Err(format!(
            "SS534 RV32 simulation failed ({status}, timeout={timed_out}): {result}"
        )
        .into());
    }
    Ok(result)
}

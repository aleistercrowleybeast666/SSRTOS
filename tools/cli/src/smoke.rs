//! Exercise the actual generated image under a local QEMU debug session.
//! No semihosting, GDB startup files, embedded debug scripts or project
//! commands. Both boot smoke checks and firmware assertions use this path.
use crate::{build::Builder, Fallible};
use object::{Object, ObjectSymbol};
use std::{
    collections::BTreeMap,
    fs,
    net::TcpListener,
    process::{Child, Command, Stdio},
    time::{Duration, Instant},
};

struct Machine(Child);
impl Drop for Machine {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}
pub(super) fn run(b: &Builder) -> Fallible<String> {
    let chip =
        ss_config::chip::profile(&b.p.hardware.mcu).ok_or("SS506 unknown simulation target")?;
    let machine = chip
        .simulation
        .ok_or("SS506 no applicable simulation for target")?;
    let image = fs::read(b.out.join("firmware.elf"))?;
    let obj = object::File::parse(&*image)?;
    let symbols: BTreeMap<_, _> = obj
        .symbols()
        .filter_map(|s| s.name().ok().map(|id| (id, s.address() & !1)))
        .collect();
    let addr = |name: &str| {
        symbols
            .get(name)
            .copied()
            .filter(|addr| *addr != 0)
            .ok_or_else(|| format!("SS506 missing test symbol {name}"))
    };
    let expected =
        b.p.system
            .self_test
            .as_ref()
            .map(|test| test.expected_faults);
    let allowed = expected.unwrap_or_default();
    let mut capture = if b.p.system.kernel.schedule_trace {
        let start = addr("ss_arch_schedule_samples")?;
        let end = start
            .checked_add(32 + 1024 * 28)
            .ok_or("SS506 schedule address overflow")?;
        format!("dump binary memory schedule.bin 0x{start:x} 0x{end:x}\n")
    } else {
        String::new()
    };
    if b.p.system.services.debug_snapshot {
        let start = addr("ss_arch_debug_snapshot")?;
        let end = start
            .checked_add(u64::from(ss_verify::inspection_bytes(&b.p)))
            .ok_or("SS506 SSD1 address overflow")?;
        capture += &format!("dump binary memory inspection.bin 0x{start:x} 0x{end:x}\n");
    }
    // All breakpoint addresses are numeric, derived from the verified ELF.
    // No source strings, file names, startup scripts or user GDB expressions.
    let mut script=String::from(
        "set confirm off\nset pagination off\nset $entered=0\nset $ticks=0\nset $first=0\nset $faults=0\n"
    );
    script += &format!(
        "hbreak *0x{:x}\ncommands\nsilent\nset $faults=$faults+1\nprintf \"FAULT %u kind=%u handler_pc=%#x sp=%#x\\n\", $faults, $r2, $pc, $r0\nif $faults > {allowed}\nquit 5\nend\ncontinue\nend\n",
        addr("ss_arch_fault")?
    );
    script+=&format!(
        "hbreak *0x{:x}\ncommands\nsilent\nset $first=1\nprintf \"FIRST pc=%#x\\n\", $pc\ndisable 2\ncontinue\nend\n",
        addr("ss_arch_first")?
    );
    for (i, t) in
        b.p.system
            .apps
            .iter()
            .flat_map(|app| &app.threads)
            .enumerate()
    {
        let entry = if b.p.system.kernel.mpu {
            addr(&format!("__ss_entry_{i}"))?
        } else {
            addr(&t.entry)?
        };
        script+=&format!("hbreak *0x{entry:x}\ncommands\nsilent\nset $entered=1\nprintf \"THREAD {i} pc=%#x\\n\", $pc\ndisable {}\ncontinue\nend\n",i+3);
    }
    // The firmware supplies the assertion result via the simulation-only
    // SVC. Self-tests are functional evidence, not independent attestation.
    let terminal = addr("ss_arch_test_finish")?;
    script+=&format!("hbreak *0x{terminal:x}\ncommands\nsilent\nprintf \"RESULT %u FAULTS %u\\n\", $r0, $faults\n");
    script += &capture;
    if expected.is_some() {
        script +=
            &format!("if $entered && $first && $r0 == 0 && $faults == {allowed}\nquit 0\nend\n");
    }
    script += "quit 6\nend\n";
    if expected.is_none() {
        script+=&format!("hbreak *0x{:x}\ncommands\nsilent\nif $entered && $first\nset $ticks=$ticks+1\nend\nif $ticks >= 3\n{capture}printf \"TICKS %d\\n\", $ticks\nquit 0\nend\ncontinue\nend\n",addr("ss_arch_tick")?);
    }
    script += "continue\nquit 7\n";
    fs::write(b.out.join("smoke.gdb"), script)?;
    let endpoint = TcpListener::bind(("127.0.0.1", 0))?
        .local_addr()?
        .to_string();
    let mut qemu = Machine(
        Command::new("qemu-system-arm")
            .args([
                "-M",
                machine,
                "-nographic",
                "-monitor",
                "none",
                "-serial",
                "none",
                "-icount",
                "shift=0,align=off,sleep=off",
                "-no-reboot",
                "-S",
                "-gdb",
                &format!("tcp:{endpoint}"),
                "-kernel",
                "firmware.elf",
            ])
            .current_dir(&b.out)
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::from(fs::File::create(b.out.join("qemu.log"))?))
            .spawn()?,
    );
    let mut gdb = Command::new("arm-none-eabi-gdb")
        .args([
            "-nx",
            "-nh",
            "-batch",
            "-q",
            "-iex",
            "set auto-load off",
            "-ex",
            "set tcp connect-timeout 4",
            "-ex",
            &format!("target remote {endpoint}"),
            "-x",
            "smoke.gdb",
            "firmware.elf",
        ])
        .current_dir(&b.out)
        .stdin(Stdio::null())
        .stdout(Stdio::from(fs::File::create(b.out.join("debugger.log"))?))
        .stderr(Stdio::from(fs::File::create(
            b.out.join("debugger-stderr.log"),
        )?))
        .spawn()?;
    // The two diagnostic workloads can execute hundreds of millions of
    // instructions under AN500 icount. This bounds the host debugger only.
    let timeout = Duration::from_secs(
        if b.p.system.kernel.schedule_trace || b.p.system.services.debug_snapshot {
            60
        } else {
            20
        },
    );
    let clock = Instant::now();
    while gdb.try_wait()?.is_none() {
        if clock.elapsed() > timeout || qemu.0.try_wait()?.is_some() {
            let _ = gdb.kill();
            let _ = gdb.wait();
            return Err(format!(
                "SS507 QEMU or debugger exited early or exceeded {} s on the host. {} {}",
                timeout.as_secs(),
                fs::read_to_string(b.out.join("qemu.log")).unwrap_or_default(),
                fs::read_to_string(b.out.join("debugger.log")).unwrap_or_default()
            )
            .into());
        }
        std::thread::sleep(Duration::from_millis(20));
    }
    let status = gdb.wait()?;
    let mut log = fs::read_to_string(b.out.join("debugger.log"))?;
    let stderr = fs::read(b.out.join("debugger-stderr.log"))?;
    let mark = expected
        .map(|n| format!("RESULT 0 FAULTS {n}"))
        .unwrap_or_else(|| "TICKS 3".into());
    if !status.success()
        || !log.lines().any(|l| l.starts_with("FIRST pc="))
        || !log.lines().any(|l| l.starts_with("THREAD "))
        || !log.lines().any(|l| l == mark)
    {
        log += &String::from_utf8_lossy(&stderr);
        return Err(format!("SS508 QEMU test failed, expected {mark}: {log}").into());
    }
    drop(qemu);
    let visited = log
        .lines()
        .filter(|s| {
            ["THREAD ", "FIRST ", "TICKS ", "FAULT ", "RESULT "]
                .iter()
                .any(|p| s.starts_with(p))
        })
        .collect::<Vec<_>>()
        .join("\n");
    let test = if expected.is_some() {
        format!("{} firmware self-test", b.p.system.name)
    } else {
        "boot, thread entry and three ticks".into()
    };
    let summary = format!(
        "PASS SSRTOS {test} on {machine} ({})\n{visited}\n",
        chip.simulation_scope
    );
    fs::write(b.out.join("simulation.log"), &summary)?;
    Ok(summary)
}

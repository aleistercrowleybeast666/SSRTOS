//! Exercise the actual generated image under a local QEMU debug session.
//! No semihosting, GDB startup files, embedded debug scripts or project
//! commands are permitted for ordinary application smoke tests.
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
    let mut script = String::from(
        "set confirm off\nset pagination off\nset $entered=0\nset $ticks=0\nset $first=0\n",
    );
    script += &format!(
        "hbreak *0x{:x}\ncommands\nsilent\nprintf \"FAIL exception PC=%#x\\n\", $pc\nquit 5\nend\n",
        addr("ss_arch_fault")?
    );
    script+=&format!("hbreak *0x{:x}\ncommands\nsilent\nset $first=1\nprintf \"FIRST pc=%#x\\n\", $pc\ncontinue\nend\n",addr("ss_arch_first")?);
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
        // The entry address is parsed from the verified ELF. Do not place
        // symbolic expressions or user-provided strings in GDB commands.
        script+=&format!("hbreak *0x{entry:x}\ncommands\nsilent\nset $entered=1\nprintf \"THREAD {i} pc=%#x\\n\", $pc\ndisable {}\ncontinue\nend\n",i+3);
    }
    script+=&format!("hbreak *0x{:x}\ncommands\nsilent\nif $entered && $first\nset $ticks=$ticks+1\nend\nif $ticks >= 3\nprintf \"TICKS %d\\n\", $ticks\nquit 0\nend\ncontinue\nend\ncontinue\nquit 7\n",addr("ss_arch_tick")?);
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
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()?;
    let clock = Instant::now();
    while gdb.try_wait()?.is_none() {
        if clock.elapsed() > Duration::from_secs(20) || qemu.0.try_wait()?.is_some() {
            let _ = gdb.kill();
            let _ = gdb.wait();
            return Err(format!(
                "SS507 smoke test timed out or stopped: {}",
                fs::read_to_string(b.out.join("qemu.log")).unwrap_or_default()
            )
            .into());
        }
        std::thread::sleep(Duration::from_millis(20));
    }
    let result = gdb.wait_with_output()?;
    let log = format!(
        "{}{}",
        String::from_utf8_lossy(&result.stdout),
        String::from_utf8_lossy(&result.stderr)
    );
    fs::write(b.out.join("debugger.log"), &log)?;
    if !result.status.success()
        || !log.contains("FIRST pc=")
        || !log.contains("THREAD ")
        || !log.contains("TICKS 3")
    {
        return Err(format!("SS508 smoke test failed: {log}").into());
    }
    drop(qemu);
    let visited = log
        .lines()
        .filter(|s| s.starts_with("THREAD ") || s.starts_with("FIRST ") || s.starts_with("TICKS "))
        .collect::<Vec<_>>()
        .join("\n");
    let summary = format!(
        "PASS SSRTOS boot, thread entry and three ticks on {machine} ({})\n{visited}\n",
        chip.simulation_scope
    );
    fs::write(b.out.join("simulation.log"), &summary)?;
    Ok(summary)
}

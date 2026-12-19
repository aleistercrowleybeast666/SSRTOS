//! Espressif tooling lives beside the other cross tools. Do not resolve
//! ESP QEMU through PATH: a stock QEMU lacks the chip interrupt matrix.
use crate::{
    build::{text, Builder},
    Fallible,
};
use std::{
    env, fs,
    io::{Read, Write},
    path::PathBuf,
    process::{Command, Stdio},
    time::{Duration, Instant},
};

fn root() -> PathBuf {
    env::var_os("SS_ESP_TOOLS")
        .map(PathBuf::from)
        .unwrap_or_else(|| {
            env::var_os("SS_TOOLS")
                .map(PathBuf::from)
                .unwrap_or_else(|| PathBuf::from(r"D:\Tools\Environment"))
                .join("Espressif")
        })
}
fn tool(var: &str, folder: &str, name: &str) -> String {
    if let Some(path) = env::var_os(var) {
        return path.to_string_lossy().into_owned();
    }
    let exe = if cfg!(windows) {
        format!("{name}.exe")
    } else {
        name.to_owned()
    };
    let file = root().join(folder).join(exe);
    if file.is_file() {
        text(&file)
    } else {
        name.into()
    }
}
pub(super) fn packer() -> String {
    tool("SS_ESPTOOL", "esptool/Scripts", "esptool")
}
pub(super) fn rvcc() -> String {
    tool(
        "SS_ESP_RISCV_GCC",
        "riscv32-esp-elf-14.2.0_20251107/bin",
        "riscv32-esp-elf-gcc",
    )
}
pub(super) fn qemu(driver: &str) -> String {
    match driver {
        "esp32c3" => tool(
            "SS_ESP_QEMU_C3",
            "qemu-riscv32-9.2.2_20250817/bin",
            "qemu-system-riscv32",
        ),
        "esp32s3" => tool(
            "SS_ESP_QEMU_S3",
            "qemu-xtensa-9.2.2_20250817/bin",
            "qemu-system-xtensa",
        ),
        _ => "qemu-system-riscv32".into(),
    }
}
pub(super) fn has_model(tool: &str, part: &str) -> bool {
    Command::new(tool)
        .args(["-machine", "help"])
        .output()
        .is_ok_and(|output| {
            output.status.success()
                && String::from_utf8_lossy(&output.stdout)
                    .lines()
                    .any(|line| line.split_ascii_whitespace().next() == Some(part))
        })
}
pub(super) fn pack(b: &mut Builder) -> Fallible<()> {
    let chip = b.p.chip()?;
    let args = [
        "--chip",
        chip.driver,
        "elf2image",
        "--use-segments",
        "--flash-size",
        "2MB",
        "--flash-freq",
        "40m",
        "--flash-mode",
        "dio",
        "--output",
        "firmware.bin",
        "firmware.elf",
    ];
    let log = b.run(&packer(), &args.map(str::to_owned))?;
    fs::write(b.out.join("packing.log"), log)?;
    Ok(())
}
fn execute(b: &Builder, rom: bool) -> Fallible<String> {
    let part = b.p.chip()?.driver;
    let label = if part == "esp32c3" {
        "ESP32-C3"
    } else {
        "ESP32-S3"
    };
    let engine = qemu(part);
    let mode = if rom { "rom" } else { "ram" };
    let file = b.out.join(format!("qemu-{mode}.log"));
    let log = fs::File::create(&file)?;
    let diagnostic = fs::File::create(b.out.join(format!("qemu-{mode}-stderr.log")))?;
    let mut command = Command::new(&engine);
    command.current_dir(&b.out).args([
        "-M",
        part,
        "-display",
        "none",
        "-monitor",
        "none",
        "-serial",
        "stdio",
        "-no-reboot",
        "-nic",
        "none",
        "-icount",
        "shift=0,align=off,sleep=off",
    ]);
    let tmp = b.out.join("simulated-flash.img");
    if rom {
        let binary = fs::read(b.out.join("firmware.bin"))?;
        let mut flash = fs::File::create_new(&tmp)?;
        flash.write_all(&binary)?;
        flash.write_all(&vec![0xff; 2 * 1024 * 1024 - binary.len()])?;
        drop(flash);
        command.args([
            "-drive",
            "file=simulated-flash.img,if=mtd,format=raw,snapshot=on",
        ]);
    } else {
        command.args(["-kernel", "firmware.elf"]);
    }
    let mut child = command
        .stdin(Stdio::null())
        .stdout(log)
        .stderr(diagnostic)
        .spawn()?;
    let start = Instant::now();
    let key = format!("PASS SSRTOS {} {label}", b.p.system.name);
    let mut data = Vec::new();
    let mut input = fs::File::open(&file)?;
    // No exit peripheral is required. The target halts after the terminal
    // UART line. Kill only the QEMU process we started, even on failure.
    let terminal = loop {
        if let Err(e) = Read::by_ref(&mut input).take(65536).read_to_end(&mut data) {
            break Err(e);
        }
        let s = String::from_utf8_lossy(&data);
        if s.contains("FAIL SSRTOS") || data.len() > 262144 {
            break Ok(false);
        }
        if s.lines().any(|line| line == key) && s.ends_with('\n') {
            break Ok(true);
        }
        if start.elapsed() > Duration::from_secs(15) {
            break Ok(false);
        }
        match child.try_wait() {
            Ok(Some(_)) => break Ok(false),
            Err(e) => break Err(e),
            _ => std::thread::sleep(Duration::from_millis(20)),
        }
    };
    let _ = child.kill();
    child.wait()?;
    if rom {
        fs::remove_file(tmp)?;
    }
    if !terminal? {
        if let Ok(file) = fs::File::open(b.out.join(format!("qemu-{mode}-stderr.log"))) {
            file.take(1000).read_to_end(&mut data)?;
        }
        let body = String::from_utf8_lossy(&data[..data.len().min(1600)]);
        return Err(format!("SS535 {label} {mode} boot failed in {engine}: {body}").into());
    }
    Ok(format!("{key} ({mode} boot)\n"))
}

pub(super) fn simulate(b: &Builder) -> Fallible<String> {
    let mut result = execute(b, false)?;
    result += &execute(b, true)?;
    fs::write(b.out.join("simulation.log"), &result)?;
    Ok(result)
}

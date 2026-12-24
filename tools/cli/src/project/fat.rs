//! Optional, local FatFs R0.12c source import for a named card owner.
//! Reject every unreviewed file before creating the project directory.
use crate::{args::Args, Fallible, Project};
use serde_json::{json, Value};
use ss_config::{Device, FileSystem, Mode, Permission, Right, StorageBackend};
use std::{collections::BTreeMap, fs, path::Path};

const PINS: [(&str, &str); 3] = [
    (
        "ff.c",
        "d63c152f2c6cb10388b7ec8721c6510c5632ef46ceb55e77af3acc737788cf3a",
    ),
    (
        "ff.h",
        "e05e0fa39f796590e03bf8ca369ea61fe3e567e7d00a6fe258508972ac54e845",
    ),
    (
        "diskio.h",
        "d6c1d42c52a72796f7d2d4ebea1420026f55eb8bc4d31ff29f763ba4c9116f1a",
    ),
];

pub(super) fn options(args: &Args<'_>, template: &str) -> Fallible<bool> {
    let grouped = [
        "--card-write",
        "--card-first",
        "--card-count",
        "--card-idma",
        "--card-wide",
        "--card-sdmmc2",
        "--card-standard",
    ];
    if !args.has("--fatfs") {
        if grouped.iter().any(|&arg| args.has(arg)) {
            return Err("SS653 card options require --fatfs on dual_storage".into());
        }
        return Ok(false);
    }
    if template != "dual_storage" || !args.has("--mcu") || args.has("--ioc") {
        return Err("SS653 use dual_storage --mcu <part> --fatfs <FatFs/src> --card-first <lba> --card-count <sectors> without IOC".into());
    }
    Ok(true)
}

fn sources(root: &Path, folder: &Path, files: &mut BTreeMap<String, Vec<u8>>) -> Fallible<Value> {
    let mut digests = BTreeMap::new();
    for (name, expected) in PINS {
        let path = folder.join(name);
        let meta = fs::symlink_metadata(&path)
            .map_err(|_| format!("SS654 missing FatFs R0.12c {name}"))?;
        if !meta.is_file() || meta.len() > 1024 * 1024 {
            return Err("SS654 regular local FatFs module files required".into());
        }
        let bytes = fs::read(&path)?;
        if ss_verify::hash(&bytes) != expected {
            return Err(format!(
                "SS654 {name} does not match reviewed FatFs R0.12c in STM32CubeH7 1.12.1"
            )
            .into());
        }
        files.insert(name.into(), bytes);
        digests.insert(name, expected);
    }
    let src = root.join("community/storage");
    for (from, to) in [
        ("ss_fatfs.c", "ss_fatfs.c"),
        ("ss_fat_card.c", "ss_fat_card.c"),
        ("ss_fat_card.h", "ss_fat_card.h"),
        ("fat_worker.c", "card.c"),
        ("fat_control.c", "control.c"),
    ] {
        files.insert(to.into(), fs::read(src.join(from))?);
    }
    // Use a distinct file name and guard for the filesystem namespace.
    files.insert(
        "ss_fs_media.h".into(),
        fs::read_to_string(src.join("ss_media.h"))?
            .replace("__SS_MEDIA_H", "__SS_FS_MEDIA_H")
            .into_bytes(),
    );
    files.insert(
        "media_internal.h".into(),
        fs::read_to_string(src.join("media_internal.h"))?
            .replace("\"ss_media.h\"", "\"ss_fs_media.h\"")
            .into_bytes(),
    );
    let headers = root.join("tests/host/media");
    files.insert("integer.h".into(), fs::read(headers.join("integer.h"))?);
    let conf = fs::read_to_string(headers.join("ffconf.h"))?;
    if !(conf.contains("#define _FS_READONLY 0") && conf.contains("#define _USE_MKFS 1")) {
        return Err("SS654 incompatible file system profile template".into());
    }
    files.insert(
        "ffconf.h".into(),
        conf.replace(
            "#define _FS_READONLY 0",
            "#include \"ss_services.h\"\n#define _FS_READONLY (1 - SS_STORAGE_WRITABLE)",
        )
        .replace("#define _USE_MKFS 1", "#define _USE_MKFS 0")
        .into_bytes(),
    );
    Ok(
        json!({"module":"FatFs R0.12c","source":"local STM32CubeH7 1.12.1",
         "sha256":digests,"license":"Retain each upstream file notice. SSRTOS MIT does not replace those terms."}),
    )
}

fn schedule(
    p: &mut Project,
    controller: &str,
    first: u32,
    last: u32,
    writable: bool,
    standard: bool,
) -> Fallible<()> {
    let s = &mut p.system;
    s.self_test = None;
    if standard {
        s.mode = Mode::Standard;
        s.build.lean = false;
        s.build.impact = false;
        s.build.opt = "s".into();
    }
    s.kernel.tick_hz = 1000;
    s.kernel.frame_ticks = 500;
    for window in &mut s.windows {
        match window.app.as_str() {
            "card" => window.length_ticks = 460,
            "audit" => window.start_ticks = 480,
            "control" => (),
            _ => return Err("SS654 unexpected owner in dual_storage".into()),
        }
    }
    for app in &mut s.apps {
        app.replenish_ticks = 500;
        for thread in &mut app.threads {
            thread.replenish_ticks = 500;
            thread.period_ticks = 500;
            thread.deadline_ticks = 500;
        }
    }
    let slot = s
        .services
        .storage_instances
        .iter_mut()
        .find(|slot| slot.owner == "card")
        .ok_or("SS654 missing card instance")?;
    slot.backend = StorageBackend::Device;
    slot.device = Some(controller.into());
    slot.filesystem = FileSystem::FatFs;
    slot.timeout_ticks = 10000;
    let [client] = slot.clients.as_mut_slice() else {
        return Err("SS654 expected one file client".into());
    };
    client.write = writable;
    for c in &mut s.connections {
        if c.from == client.request || c.from == client.response {
            c.max_age_ticks = slot.timeout_ticks
        }
    }
    let owner = s
        .apps
        .iter()
        .position(|a| a.name == "card")
        .ok_or("SS654 missing card worker")?;
    // Put the largest power-of-two MPU allocation first. Windows are named.
    s.apps.swap(0, owner);
    let app = &mut s.apps[0];
    app.sources = ["card.c", "ss_fatfs.c", "ss_fat_card.c", "ff.c"]
        .map(String::from)
        .to_vec();
    app.flash_bytes = 65536;
    app.ram_bytes = 32768;
    app.budget_ticks = 446;
    let [t] = app.threads.as_mut_slice() else {
        return Err("SS654 single card worker required".into());
    };
    t.stack_bytes = 16384;
    t.budget_ticks = 430;
    let mut rights = vec![Right::Read];
    if writable {
        rights.push(Right::Write)
    }
    app.permissions = vec![Permission {
        device: controller.into(),
        first,
        last,
        rights,
        exclusive: true,
    }];
    Ok(())
}

pub(super) fn apply(
    root: &Path,
    args: &Args<'_>,
    p: &mut Project,
    files: &mut BTreeMap<String, Vec<u8>>,
) -> Fallible<Value> {
    let part = p.chip()?;
    let h7 = part.driver == "h743";
    let idma = args.has("--card-idma");
    let second = args.has("--card-sdmmc2");
    if !(h7 || part.driver == "f407") || ((idma || second) && !h7) || part.flash_bytes < 262144 {
        return Err("SS653 select a modeled F4 SDIO or H7 SDMMC part with at least 256 KiB flash. IDMA and SDMMC2 are H743 only".into());
    }
    let num = |name: &str| {
        args.value(name)
            .and_then(|s| s.parse::<u32>().ok())
            .ok_or_else(|| format!("SS653 supply {name} in decimal sectors"))
    };
    let first = num("--card-first")?;
    let count = num("--card-count")?;
    let last = count
        .checked_sub(1)
        .and_then(|n| first.checked_add(n))
        .filter(|_| count >= 128)
        .ok_or("SS653 assign at least 128 sectors without overflowing the LBA")?;
    let write = args.has("--card-write");
    let controller = if second {
        "SDMMC2"
    } else if h7 {
        "SDMMC1"
    } else {
        "SDIO"
    };
    let max_blocks = if idma { 4 } else { 2 };
    p.hardware.flash_bytes = 262144;
    let wide = args.has("--card-wide");
    let width = if wide { 4 } else { 1 };
    p.hardware.board = format!("{controller}-{width}bit-FatFs");
    p.hardware.icache = h7;
    p.hardware.dcache = h7;
    let mut pads = if second {
        vec![("PB14", "D0"), ("PC1", "CK"), ("PA0", "CMD")]
    } else {
        vec![("PC8", "D0"), ("PC12", "CK"), ("PD2", "CMD")]
    };
    if wide {
        pads.extend(if second {
            [("PB15", "D1"), ("PB3", "D2"), ("PB4", "D3")]
        } else {
            [("PC9", "D1"), ("PC10", "D2"), ("PC11", "D3")]
        });
    }
    let wiring = pads
        .iter()
        .map(|(p, s)| format!("{p}/{s}"))
        .collect::<Vec<_>>()
        .join(", ");
    let debug = if second && wide {
        " Use two-wire SWD and release PB3/PB4 from JTAG and SWO."
    } else {
        ""
    };
    for &(pin, signal) in &pads {
        p.hardware
            .pins
            .insert(pin.into(), format!("{controller}_{signal}"));
    }
    let mut settings = BTreeMap::from([
        ("init".into(), 1),
        ("read_blocks".into(), 1),
        ("max_blocks".into(), max_blocks),
    ]);
    if write {
        settings.insert("write_blocks".into(), 1);
    }
    if wide {
        settings.insert("bus_width".into(), width);
    }
    if idma {
        settings.insert("idma".into(), 1);
    }
    p.hardware.devices.push(Device {
        name: controller.into(),
        pins: pads.into_iter().map(|(pin, _)| pin.to_owned()).collect(),
        irq: None,
        dma: None,
        settings,
    });
    schedule(
        p,
        controller,
        first,
        last,
        write,
        args.has("--card-standard"),
    )?;
    p.validate()?;
    let source = sources(
        root,
        Path::new(args.value("--fatfs").ok_or("SS653 missing --fatfs")?),
        files,
    )?;
    let manifest = json!({"source":source,"controller":controller,"first":first,"count":count,"last":last,"writable":write,
      "max_blocks":max_blocks,"idma":idma,"bus_width":width,"hardware":"UNKNOWN","formats_media":false});
    files.insert(
        "fatfs-origin.json".into(),
        serde_json::to_vec_pretty(&manifest)?,
    );
    files.insert("README.md".into(),format!("# SD card file worker\n\n{controller}, {wiring}, {width}-bit.{debug} Review the LBA grant {first} through {last} and board clocks before use. Check the current configuration in hardware.toml and system.toml.\n\nDrive 0 maps logical sector zero to LBA {first}. Use an existing FAT12/16/32 volume with a nonempty SS000000.BIN in its root. The example only reads byte zero. It never formats a card. Keep the separate audit job in RAM. No physical test is implied.\n\nThe imported ff.c, ff.h and diskio.h keep their original notices. See fatfs-origin.json for the initial checksums. The MIT grant applies only to SSRTOS code.\n").into_bytes());
    Ok(manifest)
}

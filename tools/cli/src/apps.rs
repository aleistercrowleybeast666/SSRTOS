use super::Fallible;
use ss_config::{Project, Recovery};
use std::fs;
use std::path::Path;

pub fn lifecycle(p: &Project) -> bool {
    p.system.kernel.mpu
        || p.system.apps.iter().any(|a| {
            !a.supervises.is_empty()
                || a.shell_control
                || matches!(
                    a.recovery,
                    Recovery::RestartApp | Recovery::RestartJob | Recovery::StopApp
                )
        })
}
pub fn ports(p: &Project) -> bool {
    !p.system.connections.is_empty()
}
pub fn enabled(p: &Project) -> bool {
    lifecycle(p) || ports(p) || super::gen::timed(p) || p.services_enabled()
}

pub fn tables(p: &Project) -> String {
    if !enabled(p) {
        return String::new();
    }
    let apps = &p.system.apps;
    let mut src = format!("const APP_COUNT:usize={};\n", apps.len());
    if lifecycle(p) {
        let mut access = String::new();
        let mut memory = String::new();
        for (i, a) in apps.iter().enumerate() {
            let mut mask = 0u32;
            for (j, b) in apps.iter().enumerate() {
                if a.supervises.contains(&b.name) {
                    mask |= 1 << j;
                }
            }
            access += &format!("{mask},");
            src+=&format!("extern \"C\" {{ static mut __a{i}_ds:u8; static mut __a{i}_de:u8; static __a{i}_load:u8;
                static mut __a{i}_bs:u8; static mut __a{i}_be:u8; }}\n");
            memory+=&format!("apps::Memory{{data:core::ptr::addr_of_mut!(__a{i}_ds),end:core::ptr::addr_of_mut!(__a{i}_de),
                load:core::ptr::addr_of!(__a{i}_load),bss:core::ptr::addr_of_mut!(__a{i}_bs),zero_end:core::ptr::addr_of_mut!(__a{i}_be)}},\n");
        }
        src+=&format!("static CONTROL:[u32;APP_COUNT]=[{access}];\nconst MEMORY:[apps::Memory;APP_COUNT]=[{memory}];\n");
    }
    if ports(p) {
        let endpoint = |path: &str| {
            let (a, port) = p.port(path).expect("validated endpoint");
            let ai = apps.iter().position(|v| v.name == a.name).unwrap();
            let pi = a.ports.iter().position(|v| v.name == port.name).unwrap();
            (ai, pi)
        };
        let mut offset = 0;
        let mut routes = String::new();
        for c in &p.system.connections {
            let (writer, source) = endpoint(p.source(&c.from).unwrap());
            let (reader, target) = endpoint(&c.to);
            routes+=&format!("ss_app::Route{{writer:{writer},source:{source},reader:{reader},target:{target},offset:{offset},
                capacity:{},mode:ss_app::Mode::{:?},policy:ss_app::Policy::{:?},max_age:{}}},\n",
                c.capacity,c.channel,c.overflow,c.max_age_ticks);
            offset += u32::from(c.capacity);
        }
        src+=&format!("const ROUTE_COUNT:usize={};\nconst PORT_WORDS:usize={offset};\nstatic ROUTES:[ss_app::Route;ROUTE_COUNT]=[{routes}];\n",p.system.connections.len());
        if p.uses_records() {
            let plan = p.record_plan().expect("validated record storage");
            let max_width = plan.lanes.iter().map(|r| r.width).max().unwrap();
            src += &format!("const RECORD_MAX_WIDTH:usize={max_width};\n");
            src += &format!(
                "const RECORD_BYTES:usize={};\nstatic RECORD_LAYOUT:[ss_app::RecordLayout;ROUTE_COUNT]=[\n",
                plan.bytes
            );
            for lane in plan.lanes {
                src += &format!(
                    "ss_app::RecordLayout{{offset:{},width:{},version:{}}},\n",
                    lane.offset, lane.width, lane.version
                );
            }
            src +=
                "];\ntype PortFabric=ss_app::RecordFabric<ROUTE_COUNT,PORT_WORDS,RECORD_BYTES>;\n";
        } else {
            src += "type PortFabric=ss_app::Fabric<ROUTE_COUNT,PORT_WORDS>;\n";
        }
    }
    src
}

pub fn layout(p: &Project, script: String) -> String {
    if p.system.kernel.mpu {
        return script;
    }
    let script = p
        .system
        .apps
        .iter()
        .map(super::packages::keep)
        .collect::<String>()
        + &script;
    // Reserve the prefix in one linked image even if the compiler combines
    // application objects under LTO. The kernel scrubs blocks on revocation.
    let mut pools = String::new();
    for (i, app) in p.system.apps.iter().enumerate() {
        let bytes = app.pool_bytes();
        if bytes != 0 {
            pools += &format!(" __a{i}_pool = .; . += {bytes}; __a{i}_pool_end = .;\n");
        }
    }
    if !lifecycle(p) {
        if pools.is_empty() {
            return script;
        }
        return script.replace("__bss_start = .;", &format!("__bss_start = .;\n{pools}"));
    }
    let mut data = String::new();
    let mut bss = String::new();
    let mut symbols = String::new();
    for i in 0..p.system.apps.len() {
        data +=
            &format!(" . = ALIGN(8); __a{i}_ds = .; *user_{i}_*.o(.data .data.*) __a{i}_de = .;\n");
        bss += &format!(
            " . = ALIGN(8); __a{i}_bs = .; *user_{i}_*.o(.bss .bss.* COMMON) __a{i}_be = .;\n"
        );
        symbols += &format!("__a{i}_load = LOADADDR(.data) + __a{i}_ds - ADDR(.data);\n");
    }
    script
        .replace("__data_start = .;", &format!("__data_start = .;\n{data}"))
        .replace(
            "__bss_start = .;",
            &format!("__bss_start = .;\n{pools}{bss}"),
        )
        + &symbols
}

pub fn headers(p: &Project, dir: &Path) -> Fallible<()> {
    for (i, a) in p.system.apps.iter().enumerate() {
        let app = dir.join(format!("app_{i}"));
        let header = app.join("ss_config.h");
        let mut rust = fs::read_to_string(app.join("config.rs"))?;
        let mut c = String::new();
        let mut constant = |prefix: &str, name: &str, value: usize| {
            let n = format!("{prefix}_{}", name.to_ascii_uppercase());
            c += &format!("#define SS_{n} UINT16_C({value})\n");
            rust += &format!("pub const {n}:u16={value};\n");
        };
        if a.pool_bytes() > 0 {
            let first = p.system.apps[..i]
                .iter()
                .map(|app| app.threads.len())
                .sum::<usize>();
            for (local, thread) in a.threads.iter().enumerate() {
                constant("THREAD", &thread.entry, first + local);
            }
        }
        for (pi, port) in a.ports.iter().enumerate() {
            constant("PORT", &port.name, pi);
            if port.message_bytes != 0 {
                constant("RECORD_BYTES", &port.name, usize::from(port.message_bytes));
                constant(
                    "RECORD_VERSION",
                    &port.name,
                    usize::from(port.schema_version),
                );
            }
        }
        for (param_id, param) in p.system.services.parameters.iter().enumerate() {
            if param.owner == a.name {
                constant("PARAM", &param.name, param_id);
            }
        }
        // One device can have multiple disjoint endpoint grants. Preserve
        // each capability in the kernel table but name the device only once.
        let mut seen = std::collections::BTreeSet::new();
        let devices: Vec<_> = a
            .permissions
            .iter()
            .map(|g|&g.device)
            .chain(p.vendor(&a.name).into_iter().flat_map(|v|v.devices.iter())
                .filter(|n|p.hardware.devices.iter().any(|d|d.name==p.hardware.controller(n) && d.settings.get("init")==Some(&1))))
            .filter(|n| seen.insert(*n))
            .collect();
        for name in &devices {
            let id = p
                .hardware
                .devices
                .iter()
                .position(|d| d.name == p.hardware.controller(name))
                .unwrap();
            constant("DEVICE", name, id);
        }
        for (j, peer) in p.system.apps.iter().enumerate() {
            if a.supervises.contains(&peer.name) {
                // An application named "running" would shadow the C phase
                // SS_APP_RUNNING. PEER_ is unambiguous for every legal name.
                constant("PEER", &peer.name, j);
                if !matches!(
                    peer.name.to_ascii_uppercase().as_str(),
                    "STOPPED" | "STARTING" | "RUNNING" | "PAUSED" | "STOPPING" | "FAULTED"
                ) {
                    constant("APP", &peer.name, j);
                }
            }
        }
        fs::write(
            &header,
            fs::read_to_string(&header)?.replace("#endif", &(c + "#endif")),
        )?;
        for device in devices {
            let name = device.to_ascii_uppercase();
            rust += &format!(
                "pub const HANDLE_{name}:ss::driver::Device=ss::driver::Device(DEVICE_{name});\n"
            );
        }
        super::packages::headers(a, &app, &mut rust)?;
        fs::write(app.join("config.rs"), rust)?;
    }
    Ok(())
}

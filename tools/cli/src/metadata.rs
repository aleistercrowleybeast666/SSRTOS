//! Retain the *actual* runtime tables under stable symbol names for the ELF
//! verifier. Size data is emitted by the target compiler in a non-load section.
use crate::{apps, gen, Fallible, Project};
use sha2::{Digest, Sha256};
use ss_config::Mode;

pub fn tables(p: &Project, simulation: bool, mut code: String) -> Fallible<String> {
    let digest = Sha256::digest(serde_json::to_vec(p)?);
    let mut header = Vec::from(*b"SSCFG01\0");
    header.extend([
        simulation as u8,
        (p.system.mode == Mode::Protected) as u8,
        p.system.kernel.mpu as u8,
        1,
    ]);
    header.extend(&digest[..]);
    code += &format!(
        "#[used]\n#[link_section=\".ss.config\"]\nstatic IMAGE_CONFIG:[u8;44]={header:?};\n"
    );
    for name in [
        "THREADS",
        "IPC",
        "IPC_MEMBERS",
        "EVENT_LINKS",
        "POOL_BASE",
        "CONTROL",
        "REGIONS",
        "STACK_BASE",
        "WINDOWS",
        "JOBS",
        "BUDGETS",
        "POLICIES",
        "GRANTS",
        "DEVICES",
        "CAN_PLAN",
        "FMC_PLAN",
        "FLASH_REGION",
        "IP_ROUTES",
        "EDGE_PLAN",
        "AFIO_PLAN",
        "BURST_PLAN",
        "FRAME_PLAN",
        "RX_IDS",
        "RING_IDS",
        "LP_VECTORS",
        "BUS_VECTORS",
        "PINS",
        "ROUTES",
        "RECORD_LAYOUT",
        "CLOCK_STEPS",
        "CLOCK_CHECKS",
    ] {
        let target = format!("static {name}:");
        code=code.replace(&target,&format!("#[used]\n#[export_name=\"ss_table_{name}\"]\n#[link_section=\".ss.table.{name}\"]\n{target}"));
    }
    let s = &p.system;
    let v = &s.services;
    let selected = |active: bool, t: &str| {
        if active {
            format!("core::mem::size_of::<{t}>() as u32")
        } else {
            "0".into()
        }
    };
    let entries = [
        selected(true, "Runtime"),
        selected(true, "CoreState<THREAD_COUNT>"),
        selected(true, "[Context;CONTEXTS]"),
        selected(true, "[Notification;NOTIFY_COUNT]"),
        selected(s.apps.iter().any(|a| !a.ipc.is_empty()), "ipc::Objects"),
        selected(
            s.apps.iter().any(|a| a.dynamic.is_some()),
            "dynamic::Resources",
        ),
        selected(apps::enabled(p), "apps::Applications"),
        selected(s.kernel.mpu, "ss_kernel::protection::FaultLog<8>"),
        selected(gen::timed(p), "timing::Timing"),
        selected(gen::drivers(p), "driver::Devices"),
        selected(p.services_enabled(), "services::Services"),
        selected(v.log, "[ss_service::Journal<8>;APP_COUNT]"),
        selected(v.trace, "ss_service::Journal<32>"),
        selected(
            v.work_queue != 0,
            "[ss_service::WorkQueue<WORK_SLOTS>;APP_COUNT]",
        ),
        selected(!s.commands.is_empty(), "ss_service::Mailbox"),
        selected(
            !v.parameters.is_empty(),
            "[ss_service::Parameter;PARAM_COUNT]",
        ),
        selected(v.watchdog_ticks != 0, "ss_service::Watchdog<APP_COUNT>"),
        selected(apps::ports(p), "PortFabric"),
        selected(true, "Stacks"),
    ];
    code += &format!(
        "#[used]\n#[link_section=\".ss.sizes\"]\nstatic TARGET_SIZES:[u32;{}]=[{}];\n",
        entries.len(),
        entries.join(",")
    );
    Ok(code)
}

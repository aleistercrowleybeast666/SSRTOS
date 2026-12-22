//! Host-only inventory and partition-local queue bindings. No generated
//! table of callbacks or thread descriptors is passed to the kernel.
use crate::{build::write_json, Fallible, Project};
use serde_json::{json, Value};
use std::{fs, path::Path};
mod instances;

pub(crate) fn report(p: &Project) -> Value {
    let sys = &p.system;
    let svc = &sys.services;
    let apps = sys
        .apps
        .iter()
        .map(|a| {
            let threads = a
                .threads
                .iter()
                .map(|t| {
                    json!({
                        "entry":t.entry, "rt_class":t.rt_class.or(a.rt_class),
                        "budget_ticks":t.budget_ticks, "replenish_ticks":t.replenish_ticks,
                        "priority":t.priority, "deadline_ticks":t.deadline_ticks,
                        "best_effort_without_deadline":t.best_effort_without_deadline(a)
                    })
                })
                .collect::<Vec<_>>();
            json!({"name":a.name, "rt_class":a.rt_class, "threads":threads,
            "libraries":a.libraries, "budget_ticks":a.budget_ticks, "supervises":a.supervises,
            "storage":svc.storage.as_ref().filter(|x|x.participant(&a.name))
                .map(|x| if x.owner==a.name {"owner"} else {"client"}),
            "diagnostics":p.diagnostics_participant(&a.name)})
        })
        .collect::<Vec<_>>();
    let queue = |source: &str| {
        let c = p.service_lane(source).expect("validated service lane");
        json!({"from":source,"to":c.to,"slots":c.capacity,"payload_bytes":64*u32::from(c.capacity),
                "overflow":c.overflow,"max_age_ticks":c.max_age_ticks})
    };
    let storage = svc.storage.as_ref().map(|s| {
        let links = s
            .clients
            .iter()
            .map(|c| {
                json!({"app":c.app,"write":c.write,
            "request":queue(&c.request),"response":queue(&c.response)})
            })
            .collect::<Vec<_>>();
        json!({"owner":s.owner,"backend":s.backend,"device":s.device,
            "controller":s.device.as_ref().map(|n|p.hardware.controller(n)),
            "timeout_ticks":s.timeout_ticks,"links":links})
    });
    let streams = svc
        .diagnostic_streams
        .iter()
        .map(|d| json!({"kind":d.kind,"route":queue(&d.source)}))
        .collect::<Vec<_>>();
    let mut report = json!({
        "schema":1, "mode":sys.mode, "mpu":sys.kernel.mpu,
        "class_policy":"intent only, thread overrides application, no change to scheduling or protection",
        "implicit_threads":0, "apps":apps,
        "caller":{"shell":svc.shell,"rom_files":svc.files.len(),"command_handlers":sys.commands.len()},
        "kernel_backed":{"bus_routes":sys.connections.len(),"topics":sys.topics.len(),
            "log_entries_per_app":if svc.log {8} else {0}, "trace_entries":if svc.trace {32} else {0},
            "work_per_app":svc.work_queue, "watchdog_ticks":svc.watchdog_ticks,
            "watchdog_apps":svc.watchdog_apps,"parameters":svc.parameters.len()},
        "background":{"storage":storage,"diagnostic_streams":streams}
    });
    if !svc.storage_instances.is_empty() {
        report["background"]["instances"] = instances::report(p);
    }
    report
}

pub(crate) fn enabled(p: &Project) -> bool {
    let s = &p.system.services;
    s.storage.is_some()
        || !s.storage_instances.is_empty()
        || !s.diagnostic_streams.is_empty()
        || p.system
            .apps
            .iter()
            .any(|a| a.rt_class.is_some() || a.threads.iter().any(|t| t.rt_class.is_some()))
}

pub(crate) fn generate(p: &Project, out: &Path) -> Fallible<()> {
    write_json(&out.join("services.json"), &report(p))?;
    let svc = &p.system.services;
    let port = |path: &str| {
        format!(
            "SS_PORT_{}",
            p.port(path).unwrap().1.name.to_ascii_uppercase()
        )
    };
    let target = |path: &str| port(&p.service_lane(path).unwrap().to);
    for (index, a) in p.system.apps.iter().enumerate() {
        let mut defs = String::new();
        if let Some(s) = svc.storage.as_ref().filter(|s| s.participant(&a.name)) {
            defs += "#include \"ss_storage.h\"\n";
            for c in &s.clients {
                let (label, req, res) = if s.owner == a.name {
                    (
                        format!("SERVER_{}", c.app.to_ascii_uppercase()),
                        target(&c.request),
                        port(&c.response),
                    )
                } else if a.name == c.app {
                    ("CLIENT".to_owned(), port(&c.request), target(&c.response))
                } else {
                    continue;
                };
                defs += &format!(
                    "#define SS_STORAGE_{label}_INIT {{ {req}, {res}, UINT32_C({}), {}u }}\n",
                    s.timeout_ticks,
                    u8::from(c.write)
                );
            }
        }
        if p.diagnostics_participant(&a.name) {
            defs += "#include \"ss_diagnostics.h\"\n";
            for d in &svc.diagnostic_streams {
                let c = p.service_lane(&d.source).unwrap();
                for (path, dir) in [(&c.from, "OUT"), (&c.to, "IN")] {
                    let (owner, name) = p.port(path).unwrap();
                    if a.name == owner.name {
                        defs += &format!(
                            "#define SS_DIAGNOSTIC_{dir}_{}_INIT {{ {}, SS_DIAGNOSTIC_{} }}\n",
                            name.name.to_ascii_uppercase(),
                            port(path),
                            format!("{:?}", d.kind).to_ascii_uppercase()
                        );
                    }
                }
            }
        }
        defs += &instances::bindings(p, &a.name);
        let extra = instances::rust(p, &a.name);
        if !extra.is_empty() {
            let file = out.join(format!("app_{index}/config.rs"));
            fs::write(&file, fs::read_to_string(&file)? + &extra)?;
        }
        if !defs.is_empty() {
            fs::write(out.join(format!("app_{index}/ss_services.h")),format!(
                "#ifndef __SS_SERVICES_H\n#define __SS_SERVICES_H\n#include \"ss_config.h\"\n{defs}#endif\n"))?;
        }
    }
    Ok(())
}

/// A protected app has its own linker invocation. A flat image only needs
/// the first copy. Rust-only users may use the record ports directly.
pub(crate) fn sources(p: &Project, index: usize) -> Vec<(&'static str, &'static str)> {
    let need = |i: usize, storage: bool| {
        let a = &p.system.apps[i];
        if p.system.services.storage_instances.iter().any(|s| {
            if storage {
                s.participant(&a.name)
            } else {
                s.records(&a.name) || s.owner == a.name && !s.routes.is_empty()
            }
        }) {
            return true;
        }
        a.sources.iter().any(|s| s.ends_with(".c"))
            && if storage {
                p.system
                    .services
                    .storage
                    .as_ref()
                    .is_some_and(|s| s.participant(&a.name))
            } else {
                p.diagnostics_participant(&a.name)
            }
    };
    [
        (true, "storage", "ss_storage.c"),
        (false, "diagnostics", "ss_diagnostics.c"),
    ]
    .into_iter()
    .filter(|(storage, _, _)| {
        need(index, *storage) && (p.system.kernel.mpu || !(0..index).any(|i| need(i, *storage)))
    })
    .map(|(_, key, path)| (key, path))
    .chain(
        p.system
            .services
            .storage_instances
            .iter()
            .filter(|s| s.owner == p.system.apps[index].name)
            .map(|_| ("store", "ss_store.c")),
    )
    .chain(
        p.system
            .services
            .storage_instances
            .iter()
            .filter(|s| {
                s.owner == p.system.apps[index].name
                    && s.device
                        .as_ref()
                        .is_some_and(|name| p.stepped_media(p.hardware.controller(name)))
            })
            .map(|_| ("media", "ss_media.c")),
    )
    .collect()
}

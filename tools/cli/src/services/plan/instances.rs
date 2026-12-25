//! Generate only partition-local constants. There is no global owner dispatcher.
use super::*;

pub(super) fn report(p: &Project) -> Value {
    let queue = |path: &str| {
        let c = p
            .record_queue(path)
            .expect("validated recording or client queue");
        json!({"from":c.from, "to":c.to, "capacity":c.capacity, "overflow":c.overflow,
            "payload_bytes":64*u32::from(c.capacity),"max_age_ticks":c.max_age_ticks})
    };
    Value::Array(
        p.system
            .services
            .storage_instances
            .iter()
            .map(|s| {
                let a = p.system.apps.iter().find(|a| a.name == s.owner).unwrap();
                let mut routes: Vec<_> = s.routes.iter().collect();
                routes.sort_by_key(|r| r.priority);
                let channels: Vec<_> = routes
                    .iter()
                    .map(|r| json!({"route":r,"queue":queue(&r.source)}))
                    .collect();
                let links: Vec<_> = s
                    .clients
                    .iter()
                    .map(|c| {
                        json!({"app":c.app,"write":c.write,
            "request":queue(&c.request),"response":queue(&c.response)})
                    })
                    .collect();
                json!({"name":s.name,"owner":s.owner,"entry":a.threads[0].entry,
            "controller":s.device.as_ref().map(|n|p.hardware.controller(n)),
            "backend":s.backend,"device":s.device,"filesystem":s.filesystem,
            "buffer_bytes":s.buffer_bytes,"timeout_ticks":s.timeout_ticks,"recovery":a.recovery,
            "budget_ticks":a.budget_ticks,"worker_ticks":a.threads[0].budget_ticks,
            "replenish_ticks":a.replenish_ticks,"permissions":a.permissions,
            "links":links,"channels":channels})
            })
            .collect(),
    )
}

pub(super) fn bindings(p: &Project, app: &str) -> String {
    let port = |path: &str| {
        format!(
            "SS_PORT_{}",
            p.port(path).unwrap().1.name.to_ascii_uppercase()
        )
    };
    let dest = |path: &str| port(&p.record_queue(path).unwrap().to);
    let mut defs = String::new();
    for s in &p.system.services.storage_instances {
        let id = s.name.to_ascii_uppercase();
        if s.participant(app) {
            defs += "#include \"ss_storage.h\"\n";
        }
        for c in &s.clients {
            let (label, request, response) = if app == s.owner {
                (
                    format!("SERVER_{}", c.app.to_ascii_uppercase()),
                    dest(&c.request),
                    port(&c.response),
                )
            } else if app == c.app {
                ("CLIENT".to_owned(), port(&c.request), dest(&c.response))
            } else {
                continue;
            };
            defs+=&format!("#define SS_STORAGE_{id}_{label}_INIT {{ {request}, {response}, UINT32_C({}), {}u }}\n",s.timeout_ticks,u8::from(c.write));
        }
        if s.records(app) {
            defs += "#include \"ss_diagnostics.h\"\n";
            for r in &s.routes {
                let (a, n) = p.port(&r.source).unwrap();
                if a.name == app {
                    defs += &format!(
                        "#define SS_RECORD_{id}_{}_INIT {{ {}, SS_DIAGNOSTIC_{} }}\n",
                        n.name.to_ascii_uppercase(),
                        port(&r.source),
                        format!("{:?}", r.kind).to_ascii_uppercase()
                    );
                }
            }
        }
        if app != s.owner {
            continue;
        }
        defs += "#include \"ss_store.h\"\n";
        defs+=&format!("#define SS_STORAGE_OWNER_{id} 1\n#define SS_STORAGE_BUFFER_BYTES {}u\n#define SS_STORAGE_TIMEOUT_TICKS {}u\n#define SS_STORAGE_ROUTE_COUNT {}u\n",s.buffer_bytes,s.timeout_ticks,s.routes.len());
        defs += &format!(
            "#define SS_STORAGE_FS_{} 1\n#define SS_STORAGE_BACKEND_{} 1\n",
            format!("{:?}", s.filesystem).to_ascii_uppercase(),
            format!("{:?}", s.backend).to_ascii_uppercase()
        );
        if let Some(device) = &s.device {
            let physical = p.hardware.controller(device);
            if p.stepped_media(physical) {
                let number = p
                    .hardware
                    .devices
                    .iter()
                    .position(|d| d.name == physical)
                    .unwrap();
                if matches!(physical, "SDIO" | "SDMMC1" | "SDMMC2") {
                    if s.filesystem == ss_config::FileSystem::FatFs {
                        let app = p.system.apps.iter().find(|a| a.name == s.owner).unwrap();
                        let grants: Vec<_> = app
                            .permissions
                            .iter()
                            .filter(|g| p.hardware.controller(&g.device) == physical)
                            .collect();
                        if let [grant] = grants.as_slice() {
                            if let Some(count) = grant
                                .last
                                .checked_sub(grant.first)
                                .and_then(|n| n.checked_add(1))
                            {
                                defs+=&format!("#define SS_STORAGE_CARD_FIRST {}u\n#define SS_STORAGE_CARD_COUNT {count}u\n",grant.first);
                            }
                        }
                        let windows: Vec<_> = p
                            .system
                            .windows
                            .iter()
                            .filter(|w| w.app == app.name)
                            .collect();
                        if let [window] = windows.as_slice() {
                            defs+=&format!("#define SS_STORAGE_CARD_WINDOW_END {}u\n#define SS_STORAGE_CARD_TICK_HZ {}u\n",window.start_ticks + window.length_ticks,p.system.kernel.tick_hz);
                        }
                    }
                    let second=physical=="SDMMC2";
                    defs+=&format!("#define SS_STORAGE_CARD_MAX_BLOCKS {}u\n#define SS_STORAGE_CARD_IDMA {}u\n#define SS_STORAGE_CARD_BUS_WIDTH {}u\n",p.card_blocks(second),u8::from(p.card_idma(second)),if p.card_wide(second){4}else{1});
                }
                defs+=&format!("#include \"ss_media.h\"\n#define SS_STORAGE_DEVICE UINT16_C({number})\n#define SS_STORAGE_WRITABLE {}u\n",u8::from(p.writable_media(physical)));
            }
            defs += &format!(
                "#define SS_STORAGE_CONTROLLER_{} 1\n",
                p.hardware.controller(device)
            );
        }
        defs += &format!("#define SS_STORAGE_CLIENT_COUNT {}u\n", s.clients.len());
        if !s.clients.is_empty() {
            let entries = s
                .clients
                .iter()
                .map(|c| {
                    format!(
                        "{{ .server = {{ .link = SS_STORAGE_{id}_SERVER_{}_INIT }} }}",
                        c.app.to_ascii_uppercase()
                    )
                })
                .collect::<Vec<_>>()
                .join(", ");
            defs += &format!("#define SS_STORAGE_WORKERS_INIT {{ {entries} }}\n");
        }
        let mut routes = s.routes.iter().collect::<Vec<_>>();
        routes.sort_by_key(|r| r.priority);
        if !routes.is_empty() {
            let entries = routes
                .iter()
                .map(|r| {
                    format!(
                        "{{ {{ {}, SS_DIAGNOSTIC_{} }}, {}u, {}u, {}u }}",
                        dest(&r.source),
                        format!("{:?}", r.kind).to_ascii_uppercase(),
                        r.file,
                        r.slots,
                        r.priority
                    )
                })
                .collect::<Vec<_>>()
                .join(", ");
            defs += &format!("#define SS_STORAGE_ROUTES_INIT {{ {entries} }}\n");
        }
    }
    defs
}

pub(super) fn rust(p: &Project, app: &str) -> String {
    let mut out = String::new();
    for s in &p.system.services.storage_instances {
        let id = s.name.to_ascii_uppercase();
        if s.owner == app {
            out += &format!("pub const STORAGE_BUFFER_BYTES:usize={};\npub const STORAGE_TIMEOUT_TICKS:u32={};\n", s.buffer_bytes, s.timeout_ticks);
        }
        for c in s.clients.iter().filter(|c| c.app == app) {
            let request = p.port(&c.request).unwrap().1.name.to_ascii_uppercase();
            let response = p
                .port(&p.service_lane(&c.response).unwrap().to)
                .unwrap()
                .1
                .name
                .to_ascii_uppercase();
            out += &format!("pub const STORAGE_{id}_CLIENT:ss::storage::Link=ss::storage::Link{{request:PORT_{request},response:PORT_{response},timeout_ticks:{},write:{}}};\n",s.timeout_ticks,u8::from(c.write));
        }
    }
    out
}

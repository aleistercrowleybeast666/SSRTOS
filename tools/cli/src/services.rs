//! Generate read-only UI data for the console and ordinary per-owner C
//! dispatchers. The kernel sees command numbers, never application callbacks.
pub(crate) mod plan;
use super::{Fallible, Project};
use std::{fs, path::Path};

pub(super) fn features(p: &Project) -> Vec<&'static str> {
    let s = &p.system.services;
    [
        (p.services_enabled(), "ss_service"),
        (s.shell.is_some(), "ss_shell"),
        (s.debug_snapshot, "ss_debug_snapshot"),
        (!p.system.commands.is_empty(), "ss_commands"),
        (s.work_queue != 0, "ss_work"),
        (s.log, "ss_log"),
        (s.trace, "ss_trace"),
        (s.watchdog_ticks != 0, "ss_watchdog"),
        (!s.parameters.is_empty(), "ss_parameters"),
    ]
    .into_iter()
    .filter_map(|(v, k)| v.then_some(k))
    .collect()
}
fn c_str(s: &str) -> String {
    // Octal escapes have a fixed three-digit width. No trigraphs, escaped
    // newlines, quotes or injected preprocessing directives in generated C.
    let mut out = String::from("\"");
    for b in s.bytes() {
        if (32..=126).contains(&b) && !b"\"\\?".contains(&b) {
            out.push(b as char);
        } else {
            out += &format!("\\{b:03o}");
        }
    }
    out + "\""
}
fn c_table(name: &str, values: impl IntoIterator<Item = String>) -> String {
    let items = values
        .into_iter()
        .map(|s| c_str(&s) + ",")
        .collect::<String>();
    format!("static const char *const {name}[] = {{{items}NULL}};\n")
}
pub(super) fn generate(p: &Project, out: &Path) -> Fallible<String> {
    if !p.services_enabled() {
        return Ok(String::new());
    }
    let sys = &p.system;
    let apps = &sys.apps;
    let s = &sys.services;
    let id = |name: &str| apps.iter().position(|a| a.name == name).unwrap();
    let mut src = String::new();
    if s.shell.is_some() || s.log || s.watchdog_ticks != 0 {
        src += &format!("const CONSOLE:u8={};\n", p.shell_owner().unwrap_or(255));
    }
    if s.work_queue != 0 {
        src += &format!("const WORK_SLOTS:usize={};\n", s.work_queue);
    }
    if s.watchdog_ticks != 0 {
        let mask = s.watchdog_apps.iter().fold(0u32, |v, a| v | (1 << id(a)));
        src += &format!(
            "const WATCHED:u32={mask};\nconst WATCHDOG_TICKS:u32={};\n",
            s.watchdog_ticks
        );
    }
    if !s.parameters.is_empty() {
        let rows = s
            .parameters
            .iter()
            .map(|x| {
                format!(
                    "ss_service::Parameter::new({},{},{},{}),",
                    id(&x.owner),
                    x.minimum,
                    x.maximum,
                    x.initial
                )
            })
            .collect::<String>();
        src+=&format!("const PARAM_COUNT:usize={};\nconst PARAMETERS:[ss_service::Parameter;PARAM_COUNT]=[{rows}];\n",s.parameters.len());
    }
    let Some(console) = p.shell_owner() else {
        return Ok(src);
    };
    let mut mask = 0u32;
    for (i, a) in apps.iter().enumerate() {
        if a.shell_control {
            mask |= 1 << i;
        }
    }
    src += &format!("const SHELL_CONTROL:u32={mask};\n");
    let mut header = String::from("#ifndef __SS_SHELL_CONFIG_H\n#define __SS_SHELL_CONFIG_H\n");
    for f in features(p) {
        header += &format!("#define {} 1\n", f.to_ascii_uppercase());
    }
    if sys.kernel.mpu {
        header += "#define SS_MPU 1\n";
    }
    if s.filesystem {
        header += "#define SS_FILESYSTEM 1\n";
    }
    let status = if sys.mode == ss_config::Mode::Protected {
        "PROTECTED"
    } else {
        "Standard"
    };
    let info = format!(
        "SSRTOS 0.1 {} {} {} {} Hz",
        sys.name, status, p.hardware.mcu, sys.kernel.tick_hz
    );
    header += &format!("#define SS_SYSTEM_INFO {}\n", c_str(&info));
    header += &c_table("s_apps", apps.iter().map(|a| a.name.clone()));
    let mut threads = apps
        .iter()
        .flat_map(|a| a.threads.iter().map(|t| t.entry.clone()))
        .collect::<Vec<_>>();
    for app in apps {
        if let Some(d) = &app.dynamic {
            for i in 0..d.threads {
                threads.push(format!("{}.dynamic{i}", app.name));
            }
        }
    }
    header += &c_table("s_threads", threads);
    header += &c_table(
        "s_devices",
        p.hardware.devices.iter().map(|d| {
            format!(
                "{} {}",
                d.name,
                if d.settings.get("init") == Some(&1) {
                    "enabled"
                } else {
                    "inactive"
                }
            )
        }),
    );
    header += &c_table(
        "s_ipc",
        apps.iter().flat_map(|a| {
            a.ipc
                .iter()
                .map(|o| format!("{}.{} {:?}", a.name, o.name, o.kind))
        }),
    );
    header += &c_table(
        "s_routes",
        sys.connections
            .iter()
            .map(|c| format!("{} -> {} {:?} x{}", c.from, c.to, c.channel, c.capacity)),
    );
    header += &c_table(
        "s_topics",
        sys.topics
            .iter()
            .map(|t| format!("@{} <- {}", t.name, t.source)),
    );
    if s.filesystem {
        header += &c_table("s_files", s.files.keys().cloned());
        header += &c_table("s_contents", s.files.values().cloned());
    }
    let mut help=String::from("help\nsys info | uptime\napp list\nthread list | stack | budget\ndevice list\ncomm list\nbus list | status\n");
    if mask != 0 {
        help += "app start | stop | pause | resume | restart <name>\n";
    }
    if sys.kernel.mpu {
        help += "fault list | show <age>\n";
    }
    if s.log {
        help += "log level <0..5> | show <app> | status <app>\n";
    }
    if s.work_queue > 0 {
        help += "work status <app>\n";
    }
    if s.trace {
        help += "trace start | stop | show | status\n";
    }
    if s.watchdog_ticks > 0 {
        help += "watchdog status [app]\n";
    }
    if s.filesystem {
        help += "fs ls | cat <name>\n";
    }
    if !sys.commands.is_empty() {
        let ttl = (sys.kernel.tick_hz as u64)
            .max(2 * sys.kernel.frame_ticks as u64 + 1)
            .min(i32::MAX as u64);
        let commands = sys
            .commands
            .iter()
            .map(|c| format!("({},{}),", id(&c.app), c.argument.is_some()))
            .collect::<String>();
        src += &format!(
            "const COMMANDS:[(u8,bool);{}]=[{commands}];\nconst COMMAND_TTL:u32={ttl};\n",
            sys.commands.len()
        );
        header += &format!("#define SS_COMMAND_TTL UINT32_C({ttl})\n");
        header += &c_table("s_owners", sys.commands.iter().map(|c| c.app.clone()));
        header += &c_table("s_actions", sys.commands.iter().map(|c| c.command.clone()));
        let args = sys
            .commands
            .iter()
            .map(|c| if c.argument.is_some() { "1," } else { "0," })
            .collect::<String>();
        header += &format!("static const uint8_t s_args[] = {{{args}}};\n");
        for cmd in &sys.commands {
            help += &format!(
                "{} {}{}  {}{}\n",
                cmd.app,
                cmd.command,
                if cmd.argument.is_some() { " <u32>" } else { "" },
                cmd.help,
                if cmd.admin { " [admin]" } else { "" }
            );
        }
        for (i, a) in apps.iter().enumerate() {
            let mut decl = String::new();
            let mut cases = String::new();
            for (n, c) in sys
                .commands
                .iter()
                .enumerate()
                .filter(|(_, c)| c.app == a.name)
            {
                decl += &format!(
                    "extern SsResult {}(uint32_t argument, uint32_t *value);\n",
                    c.handler
                );
                cases+=&format!("        case {n}u:\n            status = {}(request.argument, &value);\n            break;\n",c.handler);
            }
            if cases.is_empty() {
                continue;
            }
            let path = out.join(format!("app_{i}"));
            let function = format!("ss_service_{}_dispatch_try", a.name);
            let signature = format!("SsResult {function}(void)");
            let config = path.join("ss_config.h");
            let extra=format!("#include \"ss_service.h\"\n#ifdef __cplusplus\nextern \"C\"\n#endif\n{signature};\n#endif");
            fs::write(
                &config,
                fs::read_to_string(&config)?.replace("#endif", &extra),
            )?;
            fs::write(
                path.join("ss_dispatch.c"),
                format!(
                    "#include \"ss_config.h\"\n{decl}\n{signature}
{{
    SsCommand request;
    uint32_t value = 0;
    SsResult status = ss_service_command_take_try(&request);
    if (status != SS_OK)
    {{
        return status;
    }}
    switch (request.command)
    {{
{cases}        default:
            status = SS_DENIED;
            break;
    }}
    return ss_service_command_reply(request.ticket, status, value);
}}
"
                ),
            )?;
        }
    }
    let helps = help.lines().map(|s| s.to_owned()).collect::<Vec<_>>();
    header += &c_table("s_help", helps);
    header += "#endif\n";
    fs::write(out.join(format!("app_{console}/ss_shell_config.h")), header)?;
    Ok(src)
}

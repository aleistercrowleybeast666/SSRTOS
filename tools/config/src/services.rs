use super::*;
use crate::validate::error;
use std::collections::BTreeSet;
impl Project {
    pub fn shell_owner(&self) -> Option<usize> {
        self.system
            .services
            .shell
            .as_ref()
            .and_then(|name| self.system.apps.iter().position(|a| &a.name == name))
    }
    pub fn services_enabled(&self) -> bool {
        let s = &self.system.services;
        s.shell.is_some()
            || s.log
            || s.trace
            || s.work_queue > 0
            || s.watchdog_ticks > 0
            || !s.parameters.is_empty()
    }
    pub(super) fn validate_services(&self) -> Result<(), Diagnostic> {
        self.check_lanes()?;
        let sys = &self.system;
        let s = &sys.services;
        let owner = |name: &str| sys.apps.iter().find(|a| a.name == name);
        let issue = |msg: &str| error("SS328", "services", msg);
        let shell = s.shell.as_ref().and_then(|name| owner(name));
        if shell.is_none()
            && (s.shell.is_some()
                || s.shell_admin
                || s.filesystem
                || s.trace
                || !sys.commands.is_empty()
                || sys.apps.iter().any(|a| a.shell_control))
        {
            return Err(issue("shell must name an existing application"));
        }
        if s.work_queue > 16 || s.parameters.len() > 32 || sys.commands.len() > 32 {
            return Err(issue("excessive work, parameter or command quota"));
        }
        let mut watched = BTreeSet::new();
        if (s.watchdog_ticks > 0) == s.watchdog_apps.is_empty()
            || s.watchdog_ticks > ss_core::MAX_INTERVAL
            || (s.watchdog_ticks > 0 && sys.kernel.tickless)
            || s.watchdog_apps
                .iter()
                .any(|a| owner(a).is_none() || !watched.insert(a))
        {
            return Err(issue("watchdog requires periodic tick, finite interval and distinct, known watched applications"));
        }
        let mut parameters = BTreeSet::new();
        for p in &s.parameters {
            if owner(&p.owner).is_none()
                || !identifier(&p.name)
                || !parameters.insert((&p.owner, p.name.to_ascii_uppercase()))
                || !(p.minimum..=p.maximum).contains(&p.initial)
            {
                return Err(issue("invalid parameter bounds, name or owner"));
            }
        }
        if (!s.filesystem && !s.files.is_empty())
            || s.files.len() > 16
            || s.files.iter().any(|(k, v)| {
                k.is_empty()
                    || k.len() > 31
                    || k.starts_with('.')
                    || !k
                        .bytes()
                        .all(|c| c.is_ascii_alphanumeric() || b"._-".contains(&c))
                    || v.len() > 512
                    || v.chars().any(|c| c.is_control() && c != '\n')
            })
        {
            return Err(issue(
                "invalid ROM file name, file size or control character",
            ));
        }
        if let Some(console) = shell {
            if console.threads.iter().all(|t| t.stack_bytes < 1024) {
                return Err(issue(
                    "console requires a thread stack of at least 1024 bytes",
                ));
            }
            if sys.apps.iter().any(|a| {
                a.shell_control && (!console.supervises.contains(&a.name) || a.name == console.name)
            }) {
                return Err(issue(
                    "shell_control requires an explicit supervisor grant to the console",
                ));
            }
            for cmd in &sys.commands {
                if cmd.app == console.name
                    || cmd.handler.starts_with("ss_")
                    || (s.work_queue > 0 && cmd.app == "work" && cmd.command == "status")
                    || [
                        "app", "thread", "sys", "device", "comm", "bus", "fault", "log", "trace",
                        "fs", "help", "watchdog",
                    ]
                    .contains(&cmd.app.as_str())
                    || cmd.argument.as_deref().is_some_and(|a| a != "u32")
                    || cmd.help.trim().is_empty()
                    || cmd.help.len() > 96
                    || cmd.help.chars().any(char::is_control)
                    || (cmd.admin && (!s.shell_admin || !console.supervises.contains(&cmd.app)))
                {
                    return Err(error("SS321","commands","command requires a separate owner, non-reserved names, u32 or no argument, printable help and explicit admin access"));
                }
            }
        }
        Ok(())
    }
}

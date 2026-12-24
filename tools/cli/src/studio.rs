//! Narrow GUI transport. Only native file pickers supply paths; form values
//! never become a free-form command line. All operations reuse ss handlers.
use crate::{args::Args, assess, clocks, project, sdk_link, stm32, toolchain, vendor, Fallible};
use serde::Deserialize;
use serde_json::Value;
use std::{io::Read, path::Path};

#[derive(Default, Deserialize)]
#[serde(deny_unknown_fields, default)]
struct Fields {
    mcu: String,
    hse_hz: String,
    hse_mode: String,
    lse_hz: String,
    lse_mode: String,
    pll_source: String,
    vdd_min_mv: String,
    usb_power:String,
    ldo: bool,
    keep_clock: bool,
    prefer: String,
    enable: String,
    endpoints: String,
    template: String,
    first: String,
    sectors: String,
    write_card: bool,
    idma: bool,
    sdmmc2: bool,
    wide: bool,
    standard: bool,
    name: String,
    owner: String,
    select: String,
    transfer: bool,
    shared: bool,
    review: String,
    component: String,
    clock: Value,
    filter: String,
    generation: String,
    entry: String,
}

fn optional(cmd: &mut Vec<String>, flag: &str, value: &str) {
    if !value.is_empty() {
        cmd.extend([flag.to_owned(), value.to_owned()])
    }
}

fn path<'a>(args: &'a Args, key: &str) -> Fallible<&'a str> {
    let s = args
        .value(key)
        .ok_or_else(|| format!("SS652 select {key} in the host first"))?;
    if !Path::new(s).is_absolute() {
        return Err("SS652 expected absolute picker path".into());
    }
    Ok(s)
}

impl Fields {
    fn board(&self, cmd: &mut Vec<String>) {
        for (key, value) in [
            ("--mcu", &self.mcu),
            ("--enable", &self.enable),
            ("--endpoints", &self.endpoints),
            ("--hse-hz", &self.hse_hz),
            ("--hse-mode", &self.hse_mode),
            ("--lse-hz", &self.lse_hz),
            ("--lse-mode", &self.lse_mode),
            ("--pll-source", &self.pll_source),
            ("--vdd-min-mv", &self.vdd_min_mv),
            ("--usb-power",&self.usb_power),
        ] {
            optional(cmd, key, value)
        }
        if self.ldo {
            cmd.push("--ldo".into())
        }
        if self.keep_clock {
            cmd.push("--keep-clock".into())
        }
    }
    fn apply(&self, cmd: &mut Vec<String>, apply: bool) -> Fallible<()> {
        if apply {
            if self.review.len() != 64 || !self.review.bytes().all(|b| b.is_ascii_hexdigit()) {
                return Err("SS652 review a current plan before applying".into());
            }
            cmd.extend(["--apply".into(), "--review".into(), self.review.clone()]);
        } else if !self.review.is_empty() {
            return Err("SS652 unexpected review digest".into());
        }
        Ok(())
    }
    fn starter(&self, args: &Args, apply: bool) -> Fallible<Vec<String>> {
        if !ss_config::identifier(&self.name)
            || !ss_config::portable_component(&self.name)
            || self.name.len() > 48
            || !ss_config::identifier(&self.template)
        {
            return Err("SS652 expected a project name and template".into());
        }
        let dir = Path::new(path(args, "--parent")?).join(&self.name);
        let mut cmd = vec![crate::build::text(&dir), self.template.clone()];
        if args.words[0] == "create-card" {
            if self.template != "dual_storage" || self.mcu.is_empty() || args.has("--ioc") {
                return Err("SS652 select dual_storage and a card controller".into());
            }
            cmd.extend([
                "--mcu".into(),
                self.mcu.clone(),
                "--fatfs".into(),
                path(args, "--asset")?.into(),
                "--card-first".into(),
                self.first.clone(),
                "--card-count".into(),
                self.sectors.clone(),
            ]);
            for (on, flag) in [
                (self.write_card, "--card-write"),
                (self.standard, "--card-standard"),
                (self.idma, "--card-idma"),
                (self.sdmmc2, "--card-sdmmc2"),
                (self.wide, "--card-wide"),
            ] {
                if on {
                    cmd.push(flag.into());
                }
            }
        } else {
            cmd.extend(["--ioc".into(), path(args, "--ioc")?.into()]);
            self.board(&mut cmd);
            optional(&mut cmd, "--owner", &self.owner);
        }
        cmd.push(
            if self.shared {
                "--shared-sdk"
            } else {
                "--embed-sdk"
            }
            .into(),
        );
        if !apply && self.review.is_empty() {
            cmd.push("--preview".into())
        } else if apply && !self.review.is_empty() {
            cmd.extend(["--review".into(), self.review.clone()])
        } else {
            return Err("SS652 review the new project first".into());
        }
        Ok(cmd)
    }
    fn dispatch(&self, root: &Path, args: &Args) -> Fallible<Value> {
        let op = args.words[0];
        let apply = args.has("--apply");
        if apply
            && !matches!(
                op,
                "create"
                    | "create-card"
                    | "reimport"
                    | "vendor"
                    | "vendor-clear"
                    | "sdk-upgrade"
                    | "sdk-rollback"
                    | "install"
            )
        {
            return Err("SS652 no --apply for this operation".into());
        }
        let asset = || path(args, "--asset");
        let dir = || path(args, "--project");
        match op {
            "assess-project" => assess::run(root, &[dir()?.into()]),
            "assess-chip" => assess::run(root, &["--mcu".into(), self.mcu.clone()]),
            "assess-ioc" => {
                let mut cmd = vec![path(args, "--ioc")?.to_owned()];
                self.board(&mut cmd);
                assess::run(root, &cmd)
            }
            "reimport" => {
                if !self.endpoints.is_empty() || !self.enable.is_empty() || !self.mcu.is_empty() {
                    return Err("SS652 import preserves project ownership and part identity".into());
                }
                let mut cmd = vec![path(args, "--ioc")?.to_owned(), dir()?.to_owned()];
                self.board(&mut cmd);
                optional(&mut cmd, "--prefer", &self.prefer);
                self.apply(&mut cmd, apply)?;
                crate::ioc::import(root, &cmd)
            }
            "create" | "create-card" => project::run(root, &self.starter(args, apply)?),
            "solve" | "check" => clocks::from_json(op, &self.mcu, self.clock.clone()),
            "tools" => {
                let mut cmd = vec!["list".into()];
                optional(&mut cmd, "--mcu", &self.mcu);
                toolchain::run(&cmd)
            }
            "install" => {
                let mut cmd = vec!["install".into(), self.component.clone()];
                self.apply(&mut cmd, apply)?;
                toolchain::run(&cmd)
            }
            "sdk-list" => sdk_link::run(root, &["list".into()]),
            "sdk-status" => sdk_link::run(root, &["status".into(), dir()?.into()]),
            "sdk-register" => sdk_link::run(root, &["register".into(), asset()?.into()]),
            "sdk-upgrade" | "sdk-rollback" => {
                let mut cmd = vec![op[4..].into(), dir()?.into()];
                if op == "sdk-upgrade" {
                    cmd.extend(["--from".into(), asset()?.into()])
                } else {
                    optional(&mut cmd, "--entry", &self.entry)
                }
                self.apply(&mut cmd, apply)?;
                sdk_link::run(root, &cmd)
            }
            "vendor" | "vendor-clear" => {
                let mut cmd = vec![dir()?.into()];
                if op == "vendor" {
                    if self.select.is_empty() || !ss_config::identifier(&self.owner) {
                        return Err("SS652 select an owner and controllers".into());
                    }
                    cmd.extend([
                        "--owner".into(),
                        self.owner.clone(),
                        "--select".into(),
                        self.select.clone(),
                        "--pack".into(),
                        asset()?.into(),
                    ]);
                    if self.transfer {
                        cmd.push("--transfer".into())
                    }
                } else {
                    cmd.push("--remove".into())
                }
                self.apply(&mut cmd, apply)?;
                vendor::setup::run(root, &cmd)
            }
            "chip-list" | "chip-inspect" | "chip-generate" | "chip-select" => {
                let mut cmd = vec![op[5..].into()];
                if op == "chip-list" {
                    optional(&mut cmd, "--filter", &self.filter)
                } else if op == "chip-select" {
                    cmd.extend(["--generation".into(), self.generation.clone()])
                } else {
                    if self.mcu.is_empty() {
                        return Err("SS652 select a part number".into());
                    }
                    cmd.extend(["--mcu".into(), self.mcu.clone()]);
                    optional(&mut cmd, "--select", &self.select)
                }
                if op == "chip-generate" || op == "chip-select" {
                    cmd.extend(["--out".into(), asset()?.into()])
                }
                stm32::run(root, &cmd)
            }
            _ => Err("SS652 unknown studio operation".into()),
        }
    }
}

pub(super) fn run(root: &Path, list: &[String]) -> Fallible<Value> {
    let args = Args::parse(
        list,
        &["--apply"],
        &["--project", "--ioc", "--parent", "--asset"],
        1,
        1,
    )?;
    let mut input = String::new();
    std::io::stdin().take(65537).read_to_string(&mut input)?;
    if input.len() > 65536 {
        return Err("SS652 studio form too large".into());
    }
    let fields: Fields =
        serde_json::from_str(&input).map_err(|e| format!("SS652 invalid studio form: {e}"))?;
    fields.dispatch(root, &args)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn only_fixed_actions_and_picker_paths() {
        for form in [
            r#"{"project":"other"}"#,
            r#"{"asset":"other"}"#,
            r#"{"args":["--apply"]}"#,
        ] {
            assert!(serde_json::from_str::<Fields>(form).is_err())
        }
        for action in [
            "flash",
            "monitor",
            "clean",
            "assess-project",
            "reimport",
            "sdk-register",
            "create",
            "create-card",
            "vendor",
        ] {
            let words = [action.to_owned(), "--asset".into(), "relative".into()];
            let args = Args::parse(&words, &[], &["--asset"], 1, 1).unwrap();
            assert!(Fields::default().dispatch(Path::new("."), &args).is_err());
        }
    }
}

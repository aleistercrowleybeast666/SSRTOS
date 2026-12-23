//! Read-only clock design, shared by the desktop, VS Code and command line.
use crate::{args::Args, Fallible};
use serde_json::{json, Value};
use ss_config::{
    chip,
    clock::{self, Options, Request},
};
use std::io::Read;
pub fn run(list: &[String]) -> Fallible<Value> {
    let (op, rest) = list
        .split_first()
        .ok_or("SS003 expected clock solve or clock check")?;
    let args = Args::parse(
        rest,
        &["--bypass", "--ldo", "--stdin"],
        &[
            "--mcu",
            "--source",
            "--cpu-hz",
            "--hse-hz",
            "--tolerance-ppm",
            "--vdd-min-mv",
            "--ahb-hz",
            "--apb1-hz",
            "--apb2-hz",
        ],
        0,
        0,
    )?;
    let part = args.value("--mcu").ok_or("SS003 expected --mcu")?;
    let c = chip::profile(part).ok_or("SS220 no installed MCU profile")?;
    let mut input = String::new();
    if args.has("--stdin") {
        if rest.len() != 3 {
            return Err("SS003 --stdin only accepts --mcu alongside the JSON input".into());
        }
        std::io::stdin().take(65537).read_to_string(&mut input)?;
        if input.len() > 65536 {
            return Err("SS003 clock request too large".into());
        }
    }
    let result = match op.as_str() {
        "check" if args.has("--stdin") => clock::check(c, serde_json::from_str(&input)?)?,
        "solve" => {
            let r: Request = if args.has("--stdin") {
                serde_json::from_str(&input)?
            } else {
                let number = |k: &str| -> Fallible<Option<u32>> {
                    Ok(args.value(k).map(str::parse).transpose()?)
                };
                let hse_hz = number("--hse-hz")?;
                let source = args.value("--source").unwrap_or(if hse_hz.is_some() {
                    "PLL_HSE"
                } else {
                    "PLL_HSI"
                });
                Request {
                    cpu_hz: number("--cpu-hz")?.ok_or("SS003 expected --cpu-hz")?,
                    hse_hz,
                    source: serde_json::from_value(json!(source))?,
                    bypass: args.has("--bypass"),
                    options: Options {
                        confirm_ldo: args.has("--ldo"),
                        vdd_min_mv: number("--vdd-min-mv")?,
                        tolerance_ppm: number("--tolerance-ppm")?,
                        ..Options::default()
                    },
                    ahb_hz: number("--ahb-hz")?,
                    apb1_hz: number("--apb1-hz")?,
                    apb2_hz: number("--apb2-hz")?,
                    peripheral_hz: Default::default(),
                }
            };
            r.solve(c)?
        }
        _ => return Err("SS003 use clock solve or clock check --stdin".into()),
    };
    describe(c, result)
}

pub(super) fn from_json(op: &str, part: &str, input: Value) -> Fallible<Value> {
    let c = chip::profile(part).ok_or("SS220 no installed MCU profile")?;
    let result = match op {
        "check" => clock::check(c, serde_json::from_value(input)?)?,
        "solve" => serde_json::from_value::<Request>(input)?.solve(c)?,
        _ => return Err("SS003 expected solve or check".into()),
    };
    describe(c, result)
}

fn describe(c: &chip::Chip, result: clock::Solution) -> Fallible<Value> {
    let mut v = json!(result);
    v["toml"] = json!(toml::to_string_pretty(
        &json!({"cpu_hz":result.cpu_hz,"clock":result.clock})
    )?);
    v["mcu"] = json!(c.mcu);
    v["scope"] = json!("static_clock_plan");
    v["board_evidence"] = json!("UNKNOWN");
    v["review"] = json!(
        "Confirm physical sources, supply and pin availability, then validate both project files."
    );
    Ok(v)
}

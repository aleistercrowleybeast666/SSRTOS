//! Read-only clock design, shared by the desktop, VS Code and command line.
use crate::{args::Args, Fallible};
use serde_json::{json, Value};
use ss_config::{
    chip,
    clock::{self, Options, Request},
};
use std::io::Read;
pub(crate) fn timers(p: &crate::Project) -> Fallible<Value> {
    let mut timers = serde_json::Map::new();
    if p.has_timer_routes() {
        for route in p
            .resolve_devices()?
            .into_iter()
            .filter_map(|d| d.route)
            .filter(|r| ss_config::routing::timer(&r.name))
        {
            let d = p
                .hardware
                .devices
                .iter()
                .find(|d| d.name == route.name)
                .ok_or("missing timer configuration")?;
            let s = &d.settings;
            let [input, psc, counts, ..] = route.words;
            let encoder = s.get("encoder") == Some(&1);
            let center = s.get("counter_mode").is_some_and(|v| *v >= 2);
            let raw = encoder
                || ["period_counts", "period_ns", "frequency_hz"]
                    .iter()
                    .any(|k| s.contains_key(*k));
            let ticks = if center {
                2 * u64::from(counts - 1)
            } else {
                u64::from(counts)
            };
            let divisor = ticks * (u64::from(psc) + 1);
            timers.insert(
                route.name,
                json!({"source_hz":input,"psc":psc,"arr":counts-1,"counts":counts,
              "units":if raw {"count"}else{"us"},"center_aligned":center,"external_encoder":encoder,
              "cycle_clocks":(!encoder).then_some(divisor),
              "nominal_hz":(!encoder).then_some(f64::from(input)/divisor as f64),
              "scope":"one nominal counter cycle, before repetition and one-pulse gating"}),
            );
        }
    }
    Ok(Value::Object(timers))
}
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

//! Ground integer certificates checked independently by the Lean kernel.
//! No application text, identifiers or paths are interpolated into a proof.
use crate::{
    analysis,
    build::{write_json, Builder},
    Fallible, Project,
};
use serde_json::{json, Value};
use ss_config::{Channel, Direction, Mode, Right};
use std::{
    collections::{BTreeMap, BTreeSet},
    fs,
};

#[derive(serde::Serialize)]
struct MpuStack {
    app: usize,
    thread: usize,
    low: u32,
    high: u32,
    guard_bytes: u32,
    fp: bool,
    max_context_bytes: u32,
    max_user_bytes: u32,
}

impl MpuStack {
    /// SSFrame.ctxSufficient accepts an explicit reserve. For PMSAv6 the
    /// generic 32-byte CtxProvision abbreviation would credit 224 bytes of
    /// protected memory as usable. Prove the actual aligned slot instead.
    fn certificate(&self, i: usize) -> Fallible<String> {
        let (low, high, available) = (self.low, self.high, self.max_user_bytes);
        let statement = match (self.guard_bytes, self.fp, self.max_context_bytes) {
            (32, _, _) => {
                let args = format!("{low} {high} {available} {}", self.fp);
                format!("CtxProvision {args} := ctxProvisionSound {args} (by decide)")
            }
            (256, false, 72) => format!(
                "{high} < 4294967296 ∧ {low} % 256 = 0 ∧ {high} % 8 = 0 ∧
    {low} + 256 + {available} + 72 = {high} ∧
    (∀ psp used pad : Nat, used ≤ {available} → psp % 8 = 0 → pad ≤ 1 →
      psp + ctxHW false + pad*4 + used = {high} →
      ctxRestorable false {low} {high} psp 256 pad = true) := by
  refine ⟨by decide, by decide, by decide, by decide, ?_⟩
  intro psp used pad bound aligned padding shape
  exact ctxSufficient false {low} {high} psp 256 used pad aligned padding shape (by change {low} + 256 + used + 72 ≤ {high}; omega)"
            ),
            _ => return Err("SS422 unreviewed MPU stack reserve or context".into()),
        };
        Ok(format!("theorem cfgMpuStack{i} : {statement}\n#print axioms cfgMpuStack{i}\n"))
    }
}

#[derive(Default)]
struct Facts {
    thread_slots: usize,
    mpu_stacks: Vec<MpuStack>,
    groups: BTreeMap<&'static str, Vec<String>>,
    unsupported: Vec<String>,
}
impl Facts {
    fn add(&mut self, name: &'static str, term: String) {
        self.groups.entry(name).or_default().push(term);
    }
    fn source(&self) -> String {
        let mut s = String::from(
            "\nnamespace SS\nset_option maxRecDepth 4096\nset_option maxHeartbeats 1600000\n",
        );
        for (name, facts) in &self.groups {
            // Grouping only affects Decidable instance search. A fifth route
            // with two membership checks exceeds Lean 4.19's instance size.
            let width = match *name {
                "Endpoints" | "Grants" | "SpiTargets" => 3,
                "Route" => 4,
                _ => 8,
            };
            for (n, chunk) in facts.chunks(width).enumerate() {
                let props = chunk
                    .iter()
                    .map(|x| format!("({x})"))
                    .collect::<Vec<_>>()
                    .join(" ∧\n    ");
                s+=&format!("theorem cfg{name}{n} :\n    {props} := by decide\n#print axioms cfg{name}{n}\n");
            }
        }
        s + "end SS\n"
    }
}
fn right_bit(r: &Right) -> u8 {
    match r {
        Right::Read => 1,
        Right::Write => 2,
        Right::Configure => 4,
        Right::Manage => 8,
        Right::Reset => 16,
        Right::Dma => 32,
    }
}
fn transport(c: Channel) -> u8 {
    match c {
        Channel::State => 1,
        Channel::Queue => 2,
        Channel::Event => 3,
        Channel::Stream => 4,
        Channel::Rpc => 5,
        Channel::Buffer => 6,
    }
}
/// Ground obligations for the statically emitted, owner-local tables. The
/// ELF checker separately decodes the actual addresses and numeric offsets.
fn communication(f: &mut Facts, p: &Project, partitions: &[ss_config::Partition]) -> Fallible<()> {
    use ss_config::IpcKind::*;
    let apps = &p.system.apps;
    let total = apps.iter().map(|a| a.ipc.len()).sum::<usize>();
    if total == 0 {
        return Ok(());
    }
    let mut first = 0usize;
    let mut slots = 0u64;
    let mut bytes = 0u64;
    let mut rings = 0usize;
    let mut words = 0u64;
    let mut source_count = 0usize;
    let mut member_words = 0usize;
    let mut event_links = 0usize;
    let available = p.hardware.ram_bytes;
    let count = apps.len();
    for (ai, app) in apps.iter().enumerate() {
        let stop = first + app.ipc.len();
        let mut payload = 0u64;
        for (local, obj) in app.ipc.iter().enumerate() {
            let id = first + local;
            f.add("IpcOwners", format!("{ai} < {count} ∧ {first} ≤ {id} ∧ {id} < {stop} ∧ {stop} ≤ {total} ∧ {total} ≤ 256"));
            let cap = u64::from(obj.capacity);
            match obj.kind {
                Semaphore => f.add(
                    "Semaphore",
                    format!("{} ≤ {cap} ∧ 0 < {cap} ∧ {cap} ≤ 65535", obj.initial),
                ),
                Mutex => f.add(
                    "Mutex",
                    format!("{} < 32 ∧ {cap} = 0", obj.ceiling.unwrap_or(0)),
                ),
                Event => f.add("Event", format!("{cap} = 0")),
                Queue => {
                    f.add(
                        "Queue",
                        format!("0 < {cap} ∧ {cap} ≤ 65535 ∧ ({words} + {cap}) * 4 ≤ {available}"),
                    );
                    words += cap;
                }
                Message | Stream => {
                    let min = if obj.kind == Message { 3 } else { 1 };
                    f.add("ByteRings", format!("{min} ≤ {cap} ∧ {cap} ≤ 65535 ∧ {bytes} + {cap} ≤ {available} ∧ {rings} < {total}"));
                    rings += 1;
                    bytes += cap;
                }
                WaitSet => {
                    let size = obj.members.len();
                    let mut ids = Vec::new();
                    for (bit, name) in obj.members.iter().enumerate() {
                        let (index, item) = app
                            .ipc
                            .iter()
                            .enumerate()
                            .find(|(_, item)| item.name == *name)
                            .ok_or("SS422 missing wait set source")?;
                        let source = first + index;
                        let readable = matches!(
                            item.kind,
                            Semaphore | Queue | Event | Stream | Message | Pool
                        );
                        f.add("WaitMembers",format!("{bit} < {size} ∧ {first} ≤ {source} ∧ {source} < {stop} ∧ {source} ≠ {id} ∧ {readable} = true"));
                        ids.push(source);
                    }
                    f.add("WaitSets",format!("0 < {size} ∧ {size} ≤ 32 ∧ {source_count} + {size} ≤ 8192 ∧ ({ids:?} : List Nat).Nodup"));
                    source_count += size;
                    member_words += 1;
                }
                Pool => {
                    let stride = u64::from(obj.block_bytes.ok_or("SS422 missing pool stride")?);
                    let code = stride / 4 - 1;
                    f.add("BlockSlots",format!("0 < {cap} ∧ {slots} + {cap} ≤ 256 ∧ {code} ≤ 255 ∧ {stride} = ({code}+1) * 4"));
                    f.add("BlockStorage",format!("{payload} % 4 = 0 ∧ {payload} + {cap} * {stride} ≤ {} ∧ {} ≤ {available}",app.pool_bytes(),app.pool_bytes()));
                    payload += cap * stride;
                    slots += cap;
                }
            }
        }
        let mut previous = 0;
        for hop in app.event_links()? {
            let src = first + hop.source;
            let dest = first + hop.target;
            let a = first + hop.source_rank;
            let b = first + hop.target_rank;
            let events = app.ipc[hop.source].kind == Event && app.ipc[hop.target].kind == Event;
            event_links += 1;
            let (mask, bits) = (hop.mask, hop.bits);
            f.add("EventLinks", format!("{first} ≤ {src} ∧ {src} < {stop} ∧ {first} ≤ {dest} ∧ {dest} < {stop} ∧ {src} ≠ {dest} ∧ {events} = true ∧ {event_links} ≤ 512"));
            f.add("EventOrder", format!("{previous} ≤ {a} ∧ {first} ≤ {a} ∧ {a} < {b} ∧ {b} < {stop} ∧ 0 < {mask} ∧ {mask} < 4294967296 ∧ 0 < {bits} ∧ {bits} < 4294967296"));
            previous = a;
        }
        if payload > 0 {
            let stacks = app
                .threads
                .iter()
                .map(|t| u64::from(t.stack_bytes))
                .sum::<u64>();
            let dynamic = app.dynamic.as_ref().map_or(0, |d| d.total_bytes);
            let limit = if app.ram_bytes == 0 {
                available
            } else {
                app.ram_bytes
            };
            f.add(
                "PrivateBlocks",
                format!(
                    "{payload} = {} ∧ {payload} + {stacks} + {dynamic} ≤ {limit}",
                    app.pool_bytes()
                ),
            );
            if let Some(part) = partitions.get(ai) {
                let high = part
                    .stacks
                    .iter()
                    .min()
                    .ok_or("SS422 missing stack boundary")?;
                f.add(
                    "PartitionCapacity",
                    format!(
                        "{} + {payload} ≤ {high} ∧ {high} ≤ {} + {}",
                        part.ram, part.ram, part.ram_bytes
                    ),
                );
            }
        }
        first = stop;
    }
    f.add("IpcCapacity",format!("{first} = {total} ∧ {slots} ≤ 256 ∧ {bytes} + 4 * {words} ≤ {available} ∧ {source_count} ≤ 32 * {member_words}"));
    Ok(())
}

/// Re-express peripheral restrictions as ground arithmetic. Only integers and
/// boolean literals reach Lean. No device name from a project enters the term.
fn endpoint_facts(
    f: &mut Facts,
    g: &ss_config::Permission,
    d: &ss_config::hardware::ResolvedDevice,
    bits: u8,
    flash: std::ops::Range<u32>,
    mpu: bool,
) -> Fallible<()> {
    let (lo, hi) = (g.first, g.last);
    let rw = bits % 4;
    let rx = d.parameter;
    let routed = d.route.is_some();
    let single_spi=d.dma && d.route.as_ref().is_some_and(|r|r.words[5]&64!=0);
    f.add("Endpoints", format!(
        "{} = true ∧ {lo} ≤ {hi} ∧ {hi} < 4294967296 ∧ ({bits} / 4 % 8 > 0 → {hi} = 0) ∧ ({bits} ≥ 32 → {} = true ∧ ({routed} = true ∨ {hi} = 0)) ∧ {bits} % 4 = {rw}",
        d.enabled, d.dma
    ));
    if d.route.is_none() && matches!(g.device.as_str(), "TIM1" | "TIM2") && d.mask != 0 {
        f.add(
            "Endpoints",
            format!(
                "{} = 1 ∧ {} = 0 ∧ {} = 0 ∧ 2 ≤ {rx} ∧ {rx} ≤ 65535",
                d.mask,
                d.outputs,
                d.pins.len()
            ),
        );
    }
    if rw == 0 {
        f.add(
            "Endpoints",
            format!("{bits} / 4 % 8 > 0 ∧ {bits} < 32 ∧ {hi} = 0"),
        );
        return Ok(());
    }
    let check = match g.device.as_str() {
        name if ss_config::routing::uart(name) => format!("{hi} = 0"),
        n if ss_config::routing::spi(n) && !d.selects.is_empty() => {
            let count=d.selects.len();
            // All selected formats must refer to this physical controller
            // and each software latch must identify a distinct output.
            let ports:Vec<_>=d.route.iter().chain(d.selects.iter()).collect();
            for (i,p) in ports.iter().enumerate(){
                if single_spi {
                    f.add("SpiTargets",format!("{} / 64 % 2 = 1",p.words[5]));
                }
                let bit=p.words[4].trailing_zeros();
                f.add("SpiTargets",format!("{} = {} ∧ 0 < {} ∧ {} = 2 ^ {bit} ∧ {bit} < 16",p.hw.base,ports[0].hw.base,p.words[3],p.words[4]));
                for other in &ports[..i]{
                    f.add("SpiDistinct",format!("{} ≠ {} ∨ {} ≠ {}",p.words[3],other.words[3],p.words[4],other.words[4]));
                }
            }
            let access=if single_spi {format!("0 < {rw} ∧ {bits} ≥ 32")} else {format!("{rw} = 3")};
            format!("{access} ∧ {hi} ≤ {count} ∧ {count} ≤ 7 ∧ {rx} % 256 = {count} ∧ 0 < {rx} / 256 ∧ {routed} = true")
        }
        n if ss_config::routing::spi(n) && single_spi => {
            let format=d.route.as_ref().ok_or("SPI DMA requires static route")?.words[5];
            format!("{hi} = 0 ∧ 0 < {rw} ∧ {bits} ≥ 32 ∧ {format} / 64 % 2 = 1")
        }
        n if ss_config::routing::spi(n) => format!("{hi} = 0 ∧ {rw} = 3"),
        n if ss_config::routing::i2c(n) && d.route.as_ref().is_some_and(|p|p.words[5]&(1<<26)!=0) => {
            let flags=d.route.as_ref().map_or(0,|p|p.words[5]);
            format!("{flags} / 67108864 % 2 = 1 ∧ {hi} < 1024 ∧ {} = 1",d.mask)
        }
        n if ss_config::routing::i2c(n) => format!("8 ≤ {lo} ∧ {hi} ≤ 119"),
        n if ss_config::can::instance(n)&&d.can.is_some() => format!(
            "{} = true ∧ ({hi} < 2048 ∨ (2147483648 ≤ {lo} ∧ {hi} < 2684354560))",
            g.exclusive
        ),
        "CAN1" => format!("{hi} < 2048"),
        "FDCAN1" => format!("{hi} < 2048 ∧ ({rw} % 2 = 1 → {lo} = {hi} ∧ {lo} = {rx} / 2)"),
        n if ss_config::routing::timer(n) && d.route.is_some() => {
            let mask = if rw == 1 { d.mask } else { d.outputs };
            let ranges = (1..=4)
                .map(|i| {
                    format!(
                        "({i} < {lo} ∨ {hi} < {i} ∨ {mask} / {} % 2 = 1)",
                        1 << (i - 1)
                    )
                })
                .collect::<Vec<_>>()
                .join(" ∧ ");
            format!("{} = true ∧ (({rw} = 1 ∧ {hi} = 0) ∨ (({rw} = 1 ∨ {rw} = 2) ∧ 1 ≤ {lo} ∧ {hi} ≤ 4 ∧ {ranges}))",g.exclusive)
        }
        "TIM1" | "TIM2" => format!(
            "({rw} = 1 ∧ {hi} = 0) ∨ ({rw} = 2 ∧ {lo} = 1 ∧ {hi} = 1 ∧ ({} = 1 ∨ {} = 1))",
            d.outputs, d.mask
        ),
        n if ss_config::dac::instance(n) => format!(
            "1 ≤ {lo} ∧ {hi} ≤ 2 ∧ {rw} = 2 ∧ ({lo} = 1 → {} % 2 = 1) ∧ ({hi} = 2 → {} / 2 = 1) ∧ ({} = 1 → {} = true)",
            d.outputs,d.outputs,d.parameter,g.exclusive
        ),
        "FLASH" if d.outputs>0 && rw==3 => format!(
            "{mpu} = false ∧ {bits} = 3 ∧ {} = true ∧ {lo} = {} + 1024 * {} ∧ {} ≤ {lo} ∧ {hi} + 1 = {lo} + 1024 * {}",
            g.exclusive,flash.start,d.mask,flash.end,d.outputs
        ),
        "FLASH" => format!(
            "{mpu} = false ∧ {rw} = 1 ∧ {} ≤ {lo} ∧ {hi} < {} ∧ {lo} % 4 = 0 ∧ {hi} % 4 = 3",
            flash.start, flash.end
        ),
        "QUADSPI" | "SDIO" | "SDMMC1" | "SDMMC2" if rx != 0 => {
            let end = if g.device == "QUADSPI" {
                2048u64
            } else {
                1u64 << 32
            };
            format!("({rx} = 1 ∨ {rx} = 2) ∧ ({bits} = 1 ∨ ({bits} = 3 ∧ {rx} = 2)) ∧ {} = true ∧ {hi} < {end}", g.exclusive)
        }
        "DMA2D"=>{
            let (width,height)=(rx&0xffff,rx>>16);
            f.add("Endpoints",format!(
                "{rx} = {height} * 65536 + {width} ∧ 0 < {width} ∧ {width} ≤ 1024 ∧ 0 < {height} ∧ {height} ≤ 1024 ∧ 2 * {width} * {height} ≤ 262144 ∧ (2 * {width} * {height}) % 32 = 0"
            ));
            format!("{lo} = 0 ∧ {hi} = 0 ∧ {bits} = 35 ∧ {} = true ∧ {} = 1 ∧ {} = 0",g.exclusive,d.mask,d.pins.len())
        }
        "FMC"=>format!("{mpu} = false ∧ {} = true ∧ {bits} = {rw} ∧ {lo} % 4 = 0 ∧ {hi} % 4 = 3 ∧ {hi} < {rx}",g.exclusive),
        n if ss_config::lptim::instance(n)=>format!("{hi} = 0 ∧ {bits} = 3 ∧ {} = true ∧ {routed} = true ∧ {rx} > 0",g.exclusive),
        "USB"=>format!("{hi} = 0 ∧ {bits} = 3 ∧ {} = true",g.exclusive),
        "RTC"|"WWDG"|"IWDG"=>format!("{hi} = 0 ∧ {bits} = {rw} ∧ ({rw} ≥ 2 → ({} = true ∧ {rx} ≥ 2147483648))",g.exclusive),
        "QUADSPI" => format!("{rw} = 1 ∧ {hi} ≤ 64"),
        "SDIO" | "SDMMC1" | "SDMMC2" => format!(
            "{rw} = 3 ∧ {lo} = {hi} ∧ ({lo} = 0 ∨ {lo} = 8 ∨ {lo} = 13 ∨ {lo} = 41 ∨ {lo} = 55)"
        ),
        n if ss_config::scan::adc(n) && d.route.is_some() => {
            let mask = d.route.as_ref().unwrap().words[1];
            for ch in lo..=hi.min(19) {
                f.add("Endpoints", format!("{mask} / (2 ^ {ch}) % 2 = 1"));
            }
            format!("{} = true ∧ {rw} = 1 ∧ {hi} < 20", g.exclusive)
        }
        "ADC1" | "ADC3" if lo >= 17 => {
            format!("{rw} = 1 ∧ {lo} = {hi} ∧ {hi} = {rx} ∧ 17 ≤ {rx} ∧ {rx} ≤ 19")
        }
        name if matches!(name, "ADC1" | "ADC3") || name.starts_with("GPIO") => {
            for n in lo..=hi.min(15) {
                f.add(
                    "Endpoints",
                    format!(
                        "{} / (2 ^ {n}) % 2 = 1 ∧ ({rw} ≥ 2 → {} / (2 ^ {n}) % 2 = 1)",
                        d.mask, d.outputs
                    ),
                );
            }
            format!(
                "{hi} < 16 ∧ ({} = true → {rw} = 1)",
                name.starts_with("ADC")
            )
        }
        _ => return Err("SS421 endpoint constraints missing for device".into()),
    };
    f.add("Endpoints", check);
    Ok(())
}

/// Concrete layout obligations for the additional payload arena. The ELF
/// verifier decodes the actual lanes independently of this source.
fn record_facts(f: &mut Facts, p: &Project) -> Fallible<()> {
    if !p.uses_records() {
        return Ok(());
    }
    let plan = p.record_plan()?;
    let mut next = 0;
    let mut groups = BTreeMap::new();
    for (lane, link) in plan.lanes.iter().zip(&p.system.connections) {
        if lane.width == 0 {
            continue;
        }
        let source = p.source(&link.from).ok_or("unknown record source")?;
        let input = p.port(&link.to).ok_or("unknown record reader")?.1;
        let expected = if link.shared {
            *groups.entry(source).or_insert(next)
        } else {
            next
        };
        let (width, version, offset) = (lane.width, lane.version, lane.offset);
        let count = link.capacity;
        f.add("RecordLane", format!(
            "0 < {width} ∧ {width} ≤ 512 ∧ {width} = {} ∧ 0 < {version} ∧ {version} = {} ∧ {offset} = {expected} ∧ {offset} + {count} * {width} ≤ {}",
            input.message_bytes, input.schema_version, plan.bytes
        ));
        if expected == next {
            next += u32::from(count) * u32::from(width);
        }
    }
    f.add(
        "RecordArea",
        format!(
            "{next} = {} ∧ {next} ≤ {} ∧ {} ≤ 1024",
            plan.bytes, p.hardware.ram_bytes, plan.max_fanout_bytes
        ),
    );
    Ok(())
}

fn facts(p: &Project, sim: bool) -> Fallible<Facts> {
    let s = &p.system;
    let k = &s.kernel;
    let h = &p.hardware;
    let count = s.apps.len();
    let protected = s.mode == Mode::Protected;
    let app_id = |name: &str| {
        s.apps
            .iter()
            .position(|a| a.name == name)
            .expect("validated app")
    };
    let mut f = Facts::default();
    let total: usize = s
        .apps
        .iter()
        .map(|a| a.threads.len() + a.dynamic.as_ref().map_or(0, |d| d.threads as usize))
        .sum();
    f.thread_slots = total;
    f.add(
        "Resources",
        format!(
            "0 < {count} ∧ {count} ≤ 32 ∧ {count} ≤ {total} ∧ {total} ≤ 32 ∧ {} ≤ 32",
            s.connections.len()
        ),
    );
    f.add(
        "Clock",
        format!(
            "{} % {} = 0 ∧ 2 ≤ {} / {} ∧ {} / {} ≤ 16777216",
            h.cpu_hz, k.tick_hz, h.cpu_hz, k.tick_hz, h.cpu_hz, k.tick_hz
        ),
    );
    if protected && !sim {
        let timer = p.rates()?.budget_hz.ok_or("SS407 missing budget rate")?;
        let tick = k.tick_hz;
        f.add(
            "Resources",
            format!("{timer} % {tick} = 0 ∧ 2 ≤ {timer} / {tick} ∧ {timer} / {tick} ≤ 16777216"),
        );
    }
    let chip = p.chip()?;
    let map = chip.memory(sim, h.ram_bank);
    let kernel_ram = chip.isolated_kernel_reserve(s.mode);
    let mut high_flash = map.flash + h.flash_bytes;
    let mut high_ram = map.ram + h.ram_bytes;
    let partitions = p.partitions_for(sim)?;
    communication(&mut f, p, &partitions)?;
    record_facts(&mut f, p)?;
    if protected {
        f.add(
            "Fixed",
            format!(
                "{} = {count} ∧ {} = true ∧ {} = true ∧ {} = false ∧ {} = true ∧ {} = true",
                partitions.len(),
                k.mpu,
                k.enforce_permissions,
                s.build.lto,
                s.build.lean,
                s.build.impact
            ),
        );
    }
    for part in &partitions {
        for (base, bytes, low, high) in [
            (part.flash, part.flash_bytes, map.flash + 0x4000, high_flash),
            (part.ram, part.ram_bytes, map.ram + kernel_ram, high_ram),
        ] {
            f.add("Memory",format!("{low} ≤ {base} ∧ {base} + {bytes} ≤ {high} ∧ {base} % {bytes} = 0 ∧ {bytes} = 2 ^ {}",bytes.trailing_zeros()));
        }
        high_flash = part.flash;
        high_ram = part.ram;
        let mut top = part.ram + part.ram_bytes;
        let app = app_id(&part.app);
        let fp = chip.fpu.is_some();
        let guard = chip.mpu_guard_bytes();
        let max_context_bytes = if fp { 208 } else { 72 };
        for (thread, (addr, t)) in part.stacks.iter().zip(&s.apps[app].threads).enumerate() {
            let len = t.stack_bytes;
            f.mpu_stacks.push(MpuStack {
                app,
                thread,
                low: *addr,
                high: top,
                guard_bytes: guard,
                fp,
                max_context_bytes,
                max_user_bytes: len
                    .checked_sub(guard + max_context_bytes)
                    .ok_or("SS422 stack too small for context")?,
            });
            f.add(
                "Stacks",
                format!(
                    "{} + 32 ≤ {addr} ∧ {addr} + {len} = {top} ∧ {addr} % {guard} = 0 ∧ 512 ≤ {len}",
                    part.ram
                ),
            );
            top = *addr;
        }
    }
    let mut until = 0u32;
    for w in &s.windows {
        let (owner, start, len) = (app_id(&w.app), w.start_ticks, w.length_ticks);
        f.add(
            "Windows",
            format!(
                "{owner} < {count} ∧ {until} ≤ {start} ∧ 0 < {len} ∧ {start} + {len} ≤ {}",
                k.frame_ticks
            ),
        );
        until = start + len;
    }
    let mut used = BTreeMap::<usize, (usize, bool)>::new();
    let devices = p.resolve_devices()?;
    let base = p.chip()?.flash;
    let dma_routes = p.dma_plan()?;
    if !dma_routes.is_empty() {
        let mut lines = Vec::new();
        let mut buffers = Vec::new();
        let n = p.burst_slots()?;
        let d3=p.bdma_slots()?;
        let main=n-d3;
        if d3!=0 {
            f.add("Grants",format!("{d3} ≤ 8 ∧ {d3} * 64 ≤ 65536 ∧ {main} + {d3} = {n}"));
        }
        if h.devices.iter().any(|dev| dev.dma.is_some()) {
            lines.push(if p.chip()?.driver == "f407" { 7 } else { 1 });
        }
        for &[dev, app, tx, tx_request, rx, rx_request, out, input] in &dma_routes {
            f.add(
                "Grants",
                format!(
                    "{dev} < {} ∧ {app} < {count} ∧ 0 < {tx} + {rx}",
                    devices.len()
                ),
            );
            for (line, request, slot) in [(tx, tx_request, out), (rx, rx_request, input)] {
                if line != 0 {
                    lines.push(line);
                    buffers.push(slot);
                    f.add(
                        "Grants",
                        if line>16 {
                            format!("16 < {line} ∧ {line} ≤ 24 ∧ {main} ≤ {slot} ∧ {slot} < {n} ∧ 9 ≤ {request} ∧ {request} ≤ 14")
                        } else {
                            format!("0 < {line} ∧ {line} ≤ 16 ∧ {slot} < {main} ∧ {request} < 128")
                        },
                    );
                } else {
                    f.add("Grants", format!("{slot} = 255 ∧ {request} = 0"));
                }
            }
        }
        f.add(
            "Grants",
            format!("({lines:?} : List Nat).Nodup ∧ ({buffers:?} : List Nat).Nodup"),
        );
    }
    if p.has_frames(){
        let layout=p.frame_plan()?;
        let mut cursor=[0u32;2];
        for [dev,n,tx,rx] in layout.windows{
            f.add("Grants",format!("{dev} < {} ∧ 64 < {n} ∧ {n} ≤ 4096",devices.len()));
            for offset in [tx,rx].into_iter().filter(|v|*v!=ss_config::frames::ABSENT){
                let bank=(offset>>31) as usize;
                let pos=offset&0x7fff_ffff;
                let top=[layout.main_bytes,layout.d3_bytes][bank];
                let prev=cursor[bank];
                // Disjoint line-aligned slices. No physical timing or device claims.
                f.add("Grants",format!("{prev} ≤ {pos} ∧ {pos} % 32 = 0 ∧ {pos} + {n} ≤ {top}"));
                cursor[bank]=pos+n;
            }
        }
        let d3=p.bdma_slots()?;
        f.add("Grants",format!("{d3} * 64 + {} ≤ 65536 ∧ {} ≤ {}",layout.d3_bytes,layout.main_bytes,h.ram_bytes));
    }
    let mut caps = 0usize;
    for (ai, a) in s.apps.iter().enumerate() {
        for grant in &a.permissions {
            let d = h
                .devices
                .iter()
                .position(|d| d.name == h.controller(&grant.device))
                .unwrap();
            let mask = grant.rights.iter().fold(0u8, |mask, r| mask | right_bit(r));
            let exclusive = grant.exclusive;
            let rule = if let Some(&[_, owner, tx, _, rx, _, _, _]) =
                dma_routes.iter().find(|r| r[0] as usize == d)
            {
                if ss_config::routing::spi(&h.devices[d].name) && h.devices[d].settings.get("half_duplex")==Some(&1) {
                    let fmt=devices[d].route.as_ref().ok_or("missing single-line SPI route")?.words[5];
                    let bounded=p.chip()?.driver=="h743";
                    format!("{fmt} / 64 % 2 = 1 ∧ {mask} ≥ 32 ∧ {exclusive} = true ∧ {owner} = {ai} ∧ ({mask} % 2 = 1 → 0 < {rx} ∧ {bounded} = true) ∧ ({mask} / 2 % 2 = 1 → 0 < {tx})")
                } else if h.devices[d].split_uart() {
                    let words=devices[d].route.as_ref().ok_or("missing split serial route")?.words;
                    let read=(words[5] >> 25) & 1;
                    let write=(words[5] >> 24) & 1;
                    let cr=words[1] >> 2 & 3;
                    // DMA and CPU are mutually exclusive for each direction.
                    format!("{mask} ≥ 32 ∧ {exclusive} = true ∧ {owner} = {ai} ∧ {cr} = 3 ∧ {read} + {write} = 1 ∧ ({tx} = 0 ↔ {write} = 1) ∧ ({rx} = 0 ↔ {read} = 1) ∧ ({mask} % 2 = 1 → 0 < {rx} + {read}) ∧ ({mask} / 2 % 2 = 1 → 0 < {tx} + {write})")
                } else if h.devices[d].clearable() && mask == 8 {
                    format!(
                        "{mask} = 8 ∧ {exclusive} = true ∧ {owner} = {ai} ∧ {} = 0 ∧ {} = 0",
                        grant.first, grant.last
                    )
                } else {
                    format!("{mask} ≥ 32 ∧ {exclusive} = true ∧ {owner} = {ai} ∧ ({mask} % 2 = 1 → 0 < {rx}) ∧ ({mask} / 2 % 2 = 1 → 0 < {tx})")
                }
            } else if h.devices[d].name=="DMA2D" {
                let bytes=p.raster_bytes().ok_or("missing DMA2D surface")?;
                let param=devices[d].parameter;
                format!("{mask} = 35 ∧ {exclusive} = true ∧ {bytes} = 2 * ({param} % 65536) * ({param} / 65536) ∧ {} = false",h.devices[d].dma.is_some())
            } else {
                format!(
                    "{mask} ≥ 32 → {} = true ∧ {mask} / 2 % 2 = 1",
                    h.devices[d].dma.is_some()
                )
            };
            endpoint_facts(
                &mut f,
                &h.bound_permission(grant),
                &devices[d],
                mask,
                base..base + h.flash_bytes,
                k.mpu,
            )?;
            f.add("Grants",format!("{ai} < {count} ∧ {d} < {} ∧ {} ≤ {} ∧ 0 < {mask} ∧ {mask} < 64 ∧ ({mask} / 4 % 8 > 0 → {exclusive} = true) ∧ ({rule})",h.devices.len(),grant.first,grant.last));
            if let Some((owner, prev)) = used.insert(d, (ai, exclusive)) {
                f.add(
                    "Grants",
                    format!("{prev} = {exclusive} ∧ ({exclusive} = true → {owner} = {ai})"),
                );
            }
            caps += 1;
        }
        if k.frame_ticks > 0 {
            let sum = s
                .windows
                .iter()
                .filter(|w| w.app == a.name)
                .map(|w| w.length_ticks.to_string())
                .collect::<Vec<_>>()
                .join(" + ");
            f.add("Supply", format!("0 < {sum} ∧ {sum} ≤ {}", k.frame_ticks));
        }
        if protected || a.budget_ticks != 0 {
            f.add(
                "AppBudget",
                format!(
                    "0 < {} ∧ {} ≤ {} ∧ {} ≤ 2147483647",
                    a.budget_ticks, a.budget_ticks, a.replenish_ticks, a.replenish_ticks
                ),
            );
        }
        for t in &a.threads {
            if protected || t.budget_ticks != 0 {
                f.add(
                    "ThreadBudget",
                    format!(
                        "0 < {} ∧ {} ≤ {} ∧ {} ≤ 2147483647",
                        t.budget_ticks, t.budget_ticks, t.replenish_ticks, t.replenish_ticks
                    ),
                );
            }
            f.add(
                "Priority",
                format!(
                    "{} ≤ {} ∧ {} < 32",
                    t.threshold.unwrap_or(t.priority),
                    t.priority,
                    t.priority
                ),
            );
            if protected && t.best_effort_without_deadline(a) {
                // No application completion claim. Certify the explicit
                // absence of a deadline and both finite budget accounts.
                f.add(
                    "BestEffort",
                    format!(
                        "{} = 0 ∧ 0 < {} ∧ {} ≤ {} ∧ 0 < {} ∧ {} ≤ {}",
                        t.deadline_ticks,
                        t.budget_ticks,
                        t.budget_ticks,
                        t.replenish_ticks,
                        a.budget_ticks,
                        a.budget_ticks,
                        a.replenish_ticks
                    ),
                );
            } else if protected {
                f.add(
                    "Deadline",
                    format!(
                        "0 < {} ∧ ({} = 0 ∨ {} ≤ {})",
                        t.deadline_ticks, t.period_ticks, t.deadline_ticks, t.period_ticks
                    ),
                );
            }
        }
        if let Some(bound) = a.max_block_ticks {
            f.add("Blocking", format!("{bound} ≤ 2147483647"));
        } else {
            f.unsupported
                .push(format!("{}: missing blocking bound", a.name));
        }
    }
    f.add(
        "Permissions",
        format!(
            "{} ≤ 65535 ∧ ({caps} > 0 → 0 < {})",
            h.devices.len(),
            h.devices.len()
        ),
    );
    let mut targets = Vec::new();
    let mut mtypes = BTreeMap::new();
    let mut kind = |name: &str| {
        let n = mtypes.len();
        *mtypes.entry(name.to_owned()).or_insert(n)
    };
    for c in &s.connections {
        let (writer, from) = p.port(p.source(&c.from).unwrap()).unwrap();
        let (reader, to) = p.port(&c.to).unwrap();
        let (w, r) = (app_id(&writer.name), app_id(&reader.name));
        let src = writer
            .ports
            .iter()
            .position(|v| v.name == from.name)
            .unwrap();
        let dst = reader.ports.iter().position(|v| v.name == to.name).unwrap();
        targets.push(r * 256 + dst);
        let mode = transport(c.channel);
        let accepts = |port: &ss_config::Port| {
            port.accepts
                .iter()
                .map(|c| transport(*c))
                .collect::<Vec<_>>()
        };
        f.add("Route",format!("{w} < {count} ∧ {r} < {count} ∧ {src} < {} ∧ {dst} < {} ∧ {} = true ∧ {} = true ∧ {} = {} ∧ {mode} ∈ {:?} ∧ {mode} ∈ {:?} ∧ 0 < {} ∧ ({} = true → {mode} = 1)",
            writer.ports.len(),reader.ports.len(),from.direction==Direction::Output,to.direction==Direction::Input,kind(&from.data_type),kind(&to.data_type),accepts(from),accepts(to),c.capacity,c.shared));
    }
    f.add("SingleWriter", format!("({targets:?} : List Nat).Nodup"));
    if let (Some(irq), Some(overhead)) = (k.irq_bound_ticks, k.overhead_ticks) {
        f.add(
            "IrqAssumptions",
            format!("{irq} ≤ 2147483647 ∧ {overhead} ≤ 2147483647"),
        );
    } else {
        f.unsupported.push("no IRQ/overhead bound".into());
    }
    let timing = analysis::timing(p);
    for row in timing["rows"].as_array().unwrap() {
        if row["status"] == "conditional" {
            let demand = row["known_demand_ticks"].as_u64().unwrap();
            let supply = row["gross_supply_ticks"].as_u64().unwrap();
            let net = row["net_supply_if_stated_bounds_hold"].as_u64().unwrap();
            let app = &s.apps[app_id(row["app"].as_str().unwrap())];
            let t = app
                .threads
                .iter()
                .find(|t| row["entry"] == t.entry)
                .unwrap();
            let (frame, span, block) = (
                k.frame_ticks,
                t.deadline_ticks,
                app.max_block_ticks.unwrap(),
            );
            let (irq, os) = (k.irq_bound_ticks.unwrap(), k.overhead_ticks.unwrap());
            let mut costs = vec![block.to_string()];
            let mut load = vec!["0".to_string()];
            for peer in &app.threads {
                let wcet = peer.wcet_ticks.unwrap();
                load.push(wcet.to_string());
                f.add(
                    "AlignedJob",
                    format!(
                        "{} = {frame} ∧ {} = {frame} ∧ 0 < {wcet} ∧ {wcet} ≤ {}",
                        peer.period_ticks, peer.replenish_ticks, peer.budget_ticks
                    ),
                );
                if peer.priority <= t.priority {
                    // Constrained deadlines and synchronous jobs give one release each.
                    costs.push(wcet.to_string());
                }
            }
            let gross = s
                .windows
                .iter()
                .filter(|w| w.app == app.name)
                .map(|w| w.length_ticks.to_string())
                .collect::<Vec<_>>()
                .join(" + ");
            f.add("FrameLoad", format!("0 < {span} ∧ {span} ≤ {frame} ∧ {frame} = {} ∧ {} ≤ {} ∧ {supply} ≤ {gross} ∧ ({frame} = {span} → {supply} = {gross})",
                app.replenish_ticks,load.join(" + "),app.budget_ticks));
            f.add(
                "ConditionalDemand",
                format!("{} = {demand} ∧ (({span} + {frame} - 1) / {frame} + 1) * ({irq} + {os}) + {net} = {supply} ∧ {demand} ≤ {net}",costs.join(" + ")),
            );
        } else {
            f.unsupported.push(format!(
                "{}: {} {}",
                row["entry"], row["status"], row["missing_or_unsupported"]
            ));
        }
    }
    Ok(f)
}

pub(super) fn audit(source: &str, log: &str) -> Fallible<BTreeMap<String, Vec<String>>> {
    let mut required = BTreeSet::new();
    for line in source.lines() {
        if let Some(t) = line.trim().strip_prefix("theorem ") {
            required.insert(format!(
                "SS.{}",
                t.split_whitespace().next().ok_or("SS420 unnamed theorem")?
            ));
        }
    }
    let mut results = BTreeMap::new();
    for row in log.lines() {
        let Some((_, rest)) = row.split_once('\'') else {
            continue;
        };
        let Some((name, tail)) = rest.split_once('\'') else {
            continue;
        };
        let axioms = if tail.trim() == "does not depend on any axioms" {
            Vec::new()
        } else if let Some(list) = tail
            .trim()
            .strip_prefix("depends on axioms: [")
            .and_then(|v| v.strip_suffix(']'))
        {
            list.split(',')
                .map(|s| s.trim().to_string())
                .collect::<Vec<_>>()
        } else {
            continue;
        };
        if !required.contains(name)
            || axioms
                .iter()
                .any(|a| !matches!(a.as_str(), "propext" | "Quot.sound" | "Classical.choice"))
        {
            return Err(format!("SS421 unapproved axiom or declaration {row}").into());
        }
        if results.insert(name.into(), axioms).is_some() {
            return Err("SS420 duplicate theorem evidence".into());
        }
    }
    if results.len() != required.len() || results.is_empty() {
        return Err(format!(
            "SS420 missing transitive axiom checks ({}/{})",
            results.len(),
            required.len()
        )
        .into());
    }
    Ok(results)
}

pub(super) fn model(root: &std::path::Path, id: &str) -> Fallible<String> {
    let base = fs::read_to_string(root.join("proof").join(format!("{id}.lean")))?;
    if !base.starts_with("import Std\n") {
        return Err("SS421 unexpected proof prelude".into());
    }
    for word in base.split(|c: char| !c.is_alphanumeric() && c != '_') {
        if matches!(
            word,
            "sorry" | "admit" | "axiom" | "native_decide" | "unsafe" | "run_tac"
        ) {
            return Err(format!("SS421 forbidden declaration or tactic {word}").into());
        }
    }
    Ok(base)
}

fn evidence_source(root: &std::path::Path, p: &Project, facts: &Facts) -> Fallible<String> {
    let mut source = model(root, "SSProof")? + &facts.source();
    let ready = model(root, "SSReady")?;
    source.push_str(ready.trim_start_matches("import Std\n"));
    let slots = facts.thread_slots;
    source.push_str(&format!(
        "
namespace SS
theorem cfgReadyCost (x mask : ReadyWord) (lanes : RqLanes)
    (shape : RqShape x lanes {slots}) (unique : ((rqLevels x 32).flatMap lanes).Nodup)
    (fixed perLevel perThread : Nat) :
    fixed + (rqProbes {slots} mask lanes (rqLevels x 32)).1 * perLevel +
      (rqProbes {slots} mask lanes (rqLevels x 32)).2 * perThread ≤
    fixed + {slots} * (perLevel + perThread) :=
  rqCycleEnvelope {slots} x mask lanes shape unique fixed perLevel perThread
#print axioms cfgReadyCost
end SS
"
    ));
    for (needed, file) in [
        (facts.groups.contains_key("BlockSlots"), "SSBlocks"),
        (facts.groups.contains_key("EventLinks"), "SSEvents"),
        (
            facts.groups.contains_key("ByteRings") || facts.groups.contains_key("WaitSets"),
            "SSBuffers",
        ),
    ] {
        if needed {
            let extra = model(root, file)?;
            source.push_str(extra.trim_start_matches("import Std\n"));
        }
    }
    if !facts.mpu_stacks.is_empty() {
        let extra = model(root, "SSFrame")?;
        source.push_str(extra.trim_start_matches("import Std\n"));
        source.push_str("\nnamespace SS\n");
        for (i, s) in facts.mpu_stacks.iter().enumerate() {
            source.push_str(&s.certificate(i)?);
        }
        source.push_str("end SS\n");
    }
    let timing = crate::realtime::certificate(p, &analysis::timing(p))?;
    if !timing.text.is_empty() {
        let rt = model(root, "SSRealtime")?;
        source.push_str(rt.trim_start_matches("import Std\n"));
        source.push_str(&timing.text);
    }
    let clock = crate::clock::project(p)?;
    if !clock.text.is_empty() {
        let ct = model(root, "SSClock")?;
        source.push_str(ct.trim_start_matches("import Std\n"));
        source.push_str(&clock.text);
    }
    Ok(source)
}

fn proof_report(
    p: &Project,
    facts: &Facts,
    deps: &BTreeMap<String, Vec<String>>,
) -> Fallible<Value> {
    Ok(
        json!({"status":"MODEL_AND_NUMERIC_CHECKS_PASSED","theorems":deps.len(),
        "transitive_axioms":deps,"facts":facts.groups.iter().map(|(k,v)|(k,v.len())).collect::<BTreeMap<_,_>>(),
        "mpu_stacks":facts.mpu_stacks,"user_stack_usage_status":"UNKNOWN",
        "ready_queue":{"model":"SSReady", "theorem":"SS.cfgReadyCost",
            "thread_slots":facts.thread_slots, "priority_visits_at_most":facts.thread_slots,
            "thread_tests_at_most":facts.thread_slots, "cycles_measured":false,
            "requires":["well-formed post-rotation lanes","no repeated ready thread","bitmap matches nonempty lanes",
                "correct thread eligibility word","platform per-step bounds including memory stalls"]},
        "unresolved_timing":facts.unsupported,"latency":crate::clock::project(p)?.report,"assumptions":["configuration to integers translation","machine behavior and finite bounds","overheads, WCET, IRQ and blocking bounds are declarations"],
        "implementation_refinement_status":"UNKNOWN","binary_semantics_status":"UNKNOWN","hardware_time_status":"UNKNOWN",
        "schedulability_status":"UNKNOWN"}),
    )
}

pub(super) fn run(builder: &mut Builder) -> Fallible<Value> {
    let facts = facts(&builder.p, builder.sim)?;
    let source = evidence_source(&builder.root, &builder.p, &facts)?;
    fs::write(builder.out.join("Evidence.lean"), &source)?;
    let path = builder.out.join("lean.log");
    let output = match builder.run(
        "lean",
        &[
            "-t0".into(),
            "-DwarningAsError=true".into(),
            "-j2".into(),
            "Evidence.lean".into(),
        ],
    ) {
        Ok(log) => log,
        Err(e) => {
            fs::write(path, e.to_string())?;
            return Err(format!("SS422 Lean rejected model or project certificate: {e}").into());
        }
    };
    fs::write(path, &output)?;
    let deps = audit(&source, &output)?;
    let report = proof_report(&builder.p, &facts, &deps)?;
    write_json(&builder.out.join("proof.json"), &report)?;
    Ok(report)
}

pub(super) fn recheck(
    root: &std::path::Path,
    out: &std::path::Path,
    p: &Project,
    sim: bool,
) -> Fallible<usize> {
    let facts = facts(p, sim)?;
    let expected = evidence_source(root, p, &facts)?;
    if fs::read_to_string(out.join("Evidence.lean"))? != expected {
        return Err("SS422 stale configuration certificate".into());
    }
    let result = std::process::Command::new("lean")
        .args(["-t0", "-DwarningAsError=true", "-j2", "Evidence.lean"])
        .current_dir(out)
        .output()?;
    if !result.status.success() {
        return Err("SS422 Lean replay failed".into());
    }
    let deps = audit(&expected, &String::from_utf8(result.stdout)?)?;
    if deps != audit(&expected, &fs::read_to_string(out.join("lean.log"))?)? {
        return Err("SS422 proof dependency list changed".into());
    }
    let reconstructed = proof_report(p, &facts, &deps)?;
    let archived: Value = serde_json::from_slice(&fs::read(out.join("proof.json"))?)?;
    let full: Value = serde_json::from_slice(&fs::read(out.join("report.json"))?)?;
    if reconstructed != archived || full["lean"] != reconstructed {
        return Err("SS422 regenerated proof report differs from archived evidence".into());
    }
    Ok(deps.len())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn rejects_incomplete_or_unapproved_transitive_proof_dependencies() {
        const SOURCE: &str = "theorem invariant : True := by trivial";
        for log in [
            "",
            "'SS.invariant' depends on axioms: [sorryAx]",
            "'SS.invariant' depends on axioms: [propext, My.Axiom]",
            "'SS.other' does not depend on any axioms",
        ] {
            assert!(audit(SOURCE, log).is_err());
        }
        assert!(audit(
            SOURCE,
            "'SS.invariant' depends on axioms: [propext, Quot.sound]"
        )
        .is_ok());
    }
}

pub(crate) mod selection;
use super::Fallible;
use ss_config::{IpcKind, Project};
use std::{fs, path::Path};

pub(super) fn ipc_features(p: &Project) -> impl Iterator<Item = &'static str> + '_ {
    [
        (IpcKind::Semaphore, "ss_semaphore"),
        (IpcKind::Mutex, "ss_mutex"),
        (IpcKind::Queue, "ss_queue"),
        (IpcKind::Event, "ss_event"),
        (IpcKind::Stream, "ss_stream"),
        (IpcKind::Message, "ss_message"),
        (IpcKind::WaitSet, "ss_waitset"),
        (IpcKind::Pool, "ss_pool"),
    ]
    .into_iter()
    .filter_map(|(kind, name)| {
        p.system
            .apps
            .iter()
            .flat_map(|a| &a.ipc)
            .any(|v| v.kind == kind)
            .then_some(name)
    })
    .chain(
        p.system
            .apps
            .iter()
            .flat_map(|a| &a.ipc)
            .any(|o| !o.links.is_empty())
            .then_some("ss_event_links"),
    )
}

/// Resolve object names before compilation. Only the owning app receives
/// constants for its objects. Runtime checks the calling thread independently.
pub fn ipc(p: &Project, out: &Path) -> Fallible<String> {
    let mut locks = String::new();
    let mut semaphores = String::new();
    let mut table = String::new();
    let mut members = Vec::<u8>::new();
    let (mut m, mut s, mut q, mut ev, mut words, mut total) = (0u32, 0u32, 0u32, 0u32, 0u32, 0u32);
    let (mut rings, mut bytes) = (0u32, 0u32);
    let mut blocks = 0u32;
    let mut event_links = String::new();
    let mut nlinks = 0usize;
    let mut regions = String::new();
    let mut bases = String::new();
    for (ai, app) in p.system.apps.iter().enumerate() {
        let dir = out.join(format!("app_{ai}"));
        fs::create_dir_all(&dir)?;
        let mut header =
            String::from("#ifndef __SS_CONFIG_H\n#define __SS_CONFIG_H\n#include <stdint.h>\n");
        let mut rust = String::new();
        let first = total;
        let event_base = ev;
        let mut payload = 0u32;
        for obj in &app.ipc {
            let name = obj.name.to_ascii_uppercase();
            header += &format!("#define SS_IPC_{name} UINT16_C({total})\n");
            rust += &format!("pub const IPC_{name}:u16={total};\n");
            let mut cap = obj.capacity;
            let mut flags = 0;
            let (index, offset) = match obj.kind {
                IpcKind::Semaphore => {
                    semaphores += &format!("ipc::initial_sem(IPC[{total}]),");
                    s += 1;
                    (s - 1, u32::from(obj.initial))
                }
                IpcKind::Mutex => {
                    flags = (obj.ceiling.unwrap_or(32) << 1) | u8::from(obj.recursive);
                    locks += &format!("ipc::initial_lock(IPC[{total}]),");
                    m += 1;
                    (m - 1, 0)
                }
                IpcKind::Queue => {
                    let start = words;
                    words += u32::from(cap);
                    q += 1;
                    (q - 1, start)
                }
                IpcKind::Event => {
                    ev += 1;
                    (ev - 1, 0)
                }
                IpcKind::Stream | IpcKind::Message => {
                    let start = bytes;
                    bytes += u32::from(cap);
                    rings += 1;
                    (rings - 1, start)
                }
                IpcKind::Pool => {
                    let span = obj.block_bytes.ok_or("SS322 missing block_bytes")?;
                    flags = u8::try_from(span / 4 - 1)?;
                    let start = (blocks, payload);
                    blocks += u32::from(cap);
                    payload += u32::from(cap) * u32::from(span);
                    start
                }
                IpcKind::WaitSet => {
                    let start = members.len() as u32;
                    cap = u16::try_from(obj.members.len())?;
                    for member in &obj.members {
                        let local = app
                            .ipc
                            .iter()
                            .position(|v| v.name == *member)
                            .ok_or("SS322 unknown wait set source")?;
                        members.push(u8::try_from(first as usize + local)?);
                    }
                    (0, start)
                }
            };
            table+=&format!("ipc::Def{{owner:{ai},kind:ipc::Kind::{:?},flags:{flags},slot:{index},offset:{offset},capacity:{cap},policy:ss_comm::Overflow::{:?}}},\n",obj.kind,obj.overflow);
            total += 1;
        }
        let index = |local: usize| {
            event_base as usize
                + app.ipc[..local]
                    .iter()
                    .filter(|o| o.kind == IpcKind::Event)
                    .count()
        };
        for hop in app.event_links()? {
            let (src, dst) = (index(hop.source), index(hop.target));
            event_links += &format!(
                "ss_comm::EventLink{{source:{src},target:{dst},mask:{},bits:{},all:{}}},",
                hop.mask,
                hop.bits,
                u16::from(hop.all)
            );
            nlinks += 1;
        }
        if payload != 0 {
            regions += &format!("extern \"C\" {{ static mut __a{ai}_pool:[u8;{payload}]; }}\n");
            bases += &format!("ipc::Base(core::ptr::addr_of_mut!(__a{ai}_pool).cast()),");
        } else {
            bases += "ipc::Base(core::ptr::null_mut()),";
        }
        header += "#endif\n";
        fs::write(dir.join("ss_config.h"), header)?;
        fs::write(dir.join("config.rs"), rust)?;
    }
    if total == 0 {
        return Ok(String::new());
    }
    let sources = members.len();
    if nlinks != 0 {
        regions += &format!("static EVENT_LINKS:ss_comm::EventRoutes<IPC_EVENTS,{nlinks}>=match ss_comm::EventRoutes::new([{event_links}]) {{ Ok(v)=>v, Err(_)=>panic!(\"event order\") }};\n");
    }
    if blocks != 0 {
        let apps = p.system.apps.len();
        regions += &format!(
            "const IPC_BLOCKS:usize={blocks};\nstatic POOL_BASE:[ipc::Base;{apps}]=[{bases}];\n"
        );
    }
    Ok(format!(
        "
{regions}
const IPC_LOCKS:usize={m};
const IPC_SEMS:usize={s};
const IPC_EVENTS:usize={ev};
const IPC_QUEUES:usize={q};
const IPC_WORDS:usize={words};
const IPC_RINGS:usize={rings};
const IPC_BYTES:usize={bytes};
const LOCK_INIT:[ss_comm::Mutex;IPC_LOCKS]=[{locks}];
const SEM_INIT:[ss_comm::Semaphore;IPC_SEMS]=[{semaphores}];
static IPC:[ipc::Def;{total}]=[{table}];
#[cfg(ss_waitset)]
static IPC_MEMBERS:[u8;{sources}]={members:?};
"
    ))
}

pub fn dynamic(
    p: &Project,
    objects: &mut String,
    thread_count: &mut usize,
    stacks: &mut u32,
) -> String {
    if !p.system.apps.iter().any(|a| a.dynamic.is_some()) {
        return String::new();
    }
    let mut body = String::new();
    let mut quotas = String::new();
    let mut entries = String::new();
    let (mut heap, mut alloc, mut threads, mut slots, mut entry) = (0u32, 0u32, 0u32, 0u32, 0u32);
    let static_threads = *thread_count;
    for (app, a) in p.system.apps.iter().enumerate() {
        if let Some(d) = &a.dynamic {
            let count = d.threads;
            let bytes = d.heap_bytes;
            let allocations = d.allocations;
            let ipc = d.objects;
            let start = entry;
            for symbol in &d.entries {
                body += &format!(
                    "extern \"C\" {{ #[link_name=\"{symbol}\"] fn dynamic_{entry}(); }}\n"
                );
                entries += &format!("dynamic_{entry},");
                entry += 1;
            }
            let num = entry - start;
            if count != 0 {
                let size = d.stack_bytes / u32::from(count);
                for _ in 0..count {
                    *thread_count += 1;
                    *objects+=&format!("ThreadDef{{app:{app},priority:31,threshold:31,notify:255,entry:dynamic_{start},stack_bytes:{size}}},\n");
                }
            }
            quotas += &format!(
                "dynamic::Limits{{bank:ss_dynamic::Span{{offset:{heap},bytes:{bytes}}},
                allocations:ss_dynamic::Quota{{first:{alloc},count:{allocations}}},
                objects:ss_dynamic::Quota{{first:{slots},count:{ipc}}},
                threads:ss_dynamic::Quota{{first:{threads},count:{count}}},
                entries:ss_dynamic::Quota{{first:{start},count:{num}}}}},\n"
            );
            heap += bytes;
            alloc += u32::from(allocations);
            threads += u32::from(count);
            slots += u32::from(ipc);
            *stacks += d.stack_bytes;
        } else {
            quotas += "dynamic::Limits::EMPTY,\n";
        }
    }
    let apps = p.system.apps.len();
    format!(
        "{body}
const STATIC_COUNT:usize={static_threads};
const HEAP_BYTES:usize={heap};
const ALLOCATIONS:usize={alloc};
const DYN_THREADS:usize={threads};
const DYN_OBJECTS:usize={slots};
static LIMITS:[dynamic::Limits;{apps}]=[{quotas}];
static DYN_ENTRIES:[Entry;{entry}]=[{entries}];
"
    )
}

/// Only static, unrestricted periodic builds can return directly when a
/// tick did not wake a waiter or expire a slice. Other paths retain PendSV.
pub fn direct_tick(p: &Project) -> bool {
    let k = &p.system.kernel;
    !k.tickless
        && !super::apps::enabled(p)
        && p.hardware.devices.is_empty()
        && p.system.apps.len() == 1
        && p.system.apps[0].dynamic.is_none()
        && p.system.apps[0].ipc.is_empty()
        && p.system.apps[0].threads.len() > 1
        && !k.schedule_trace
        && !k.job_trace
        && !k.cycle_trace
        && p.chip()
            .is_ok_and(|c| matches!(c.driver, "f103" | "f407" | "g474" | "h743"))
}

pub fn timed(p: &Project) -> bool {
    p.system.kernel.frame_ticks > 0
        || p.system.apps.iter().any(|a| {
            a.budget_ticks > 0
                || a.threads
                    .iter()
                    .any(|t| t.budget_ticks > 0 || t.deadline_ticks > 0 || t.period_ticks > 0)
        })
}
pub fn timing(p: &Project) -> String {
    if !timed(p) {
        return String::new();
    }
    let mut budgets = String::new();
    let mut policies = String::new();
    let mut jobs = String::new();
    let mut windows = String::new();
    let sys = &p.system;
    for (i, a) in sys.apps.iter().enumerate() {
        budgets += &format!(
            "Limit{{budget:{},replenish:{}}},",
            a.budget_ticks, a.replenish_ticks
        );
        policies += &format!("Policy::{:?},", a.recovery);
        for t in &a.threads {
            jobs += &format!(
                "Job{{app:{i},limit:Limit{{budget:{},replenish:{}}},period:{},deadline:{}}},\n",
                t.budget_ticks, t.replenish_ticks, t.period_ticks, t.deadline_ticks
            );
        }
    }
    for (i, a) in sys.apps.iter().enumerate() {
        if let Some(d) = &a.dynamic {
            for _ in 0..d.threads {
                jobs += &format!("Job{{app:{i},limit:Limit::OFF,period:0,deadline:0}},\n");
            }
        }
    }
    for w in &sys.windows {
        let app = sys.apps.iter().position(|a| a.name == w.app).unwrap();
        windows += &format!(
            "Window{{app:{app},start:{},length:{}}},\n",
            w.start_ticks, w.length_ticks
        );
    }
    format!(
        "use ss_kernel::time::{{Limit,Job,Policy,Window}};
const FRAME:u32={};
const WINDOW_COUNT:usize={};
static WINDOWS:[Window;WINDOW_COUNT]=[{windows}];
static BUDGETS:[Limit;APP_COUNT]=[{budgets}];
static JOBS:[Job;THREAD_COUNT]=[{jobs}];
static POLICIES:[Policy;APP_COUNT]=[{policies}];\n",
        sys.kernel.frame_ticks,
        sys.windows.len()
    )
}

// A storage-only build still uses the real permission manager, timeouts
// and revoke hooks. Its raw and scalar peripheral calls have no targets.
pub fn media_only(p: &Project) -> bool {
    (p.native_storage() || sd_read(p))
        && p.hardware.devices.iter().all(|d| {
            d.settings.get("init") != Some(&1) || p.stepped_media(&d.name)
        })
}

pub fn sd_read(p: &Project) -> bool {
    !p.native_card()
        && p.hardware.devices.iter().any(|d| {
            matches!(d.name.as_str(), "SDIO" | "SDMMC1" | "SDMMC2")
                && d.settings.get("read_blocks") == Some(&1)
                && d.settings.get("init") == Some(&1)
        })
}

/// Only an application with exclusive control may lose controller state at
/// stop. Match aliases here exactly as when emitting GRANTS. Shared devices
/// and external signals have no implicit reset policy.
pub fn owned_controller(p: &Project, kinds: &[&str]) -> bool {
    if !super::apps::lifecycle(p) || !p.system.kernel.enforce_permissions {
        return false;
    }
    p.hardware.devices.iter().any(|d| {
        let internal = match d.name.as_str() {
            "TIM1" | "TIM2" => d.settings.get("internal_pwm") == Some(&1),
            "CAN1" | "FDCAN1" => {
                !d.ticketed_can() && d.settings.get("external").copied().unwrap_or(0) == 0
            }
            _ => false,
        };
        internal
            && kinds.contains(&d.name.as_str())
            && d.settings.get("init") == Some(&1)
            && p.system
                .apps
                .iter()
                .flat_map(|a| &a.permissions)
                .any(|g| g.exclusive && p.hardware.controller(&g.device) == d.name)
    })
}

pub fn timer_control(p: &Project) -> bool {
    p.has_timer_routes()
        || p.hardware.devices.iter().any(|d| {
            matches!(d.name.as_str(), "TIM1" | "TIM2")
                && d.settings.get("internal_pwm") == Some(&1)
                && d.settings.get("init") == Some(&1)
        })
}

pub fn qspi(p: &Project) -> bool {
    !p.native_nor()
        && p.hardware
            .devices
            .iter()
            .any(|d| d.name == "QUADSPI" && d.settings.get("init") == Some(&1))
}
pub fn can_tx(p: &Project) -> bool {
    p.hardware
        .devices
        .iter()
        .any(ss_config::Device::ticketed_can)
}
pub fn fdcan(p: &Project) -> bool {
    p.hardware
        .devices
        .iter()
        .any(|d| ss_config::can::fd(&d.name) && d.settings.get("init") == Some(&1))
}
pub fn stepped_bus(p: &Project) -> bool {
    p.hardware.devices.iter().any(|d| p.uses_bus(d))
}
pub fn stepped_adc(p: &Project) -> bool {
    p.hardware
        .devices
        .iter()
        .any(|d| d.stepped_adc(p.system.mode))
}
pub fn ip_routes(p: &Project) -> bool {
    p.chip()
        .is_ok_and(|c| p.hardware.devices.iter().any(|d| d.routed(c.driver)))
}
pub fn uart_rx_irq(p: &Project) -> bool {
    p.hardware
        .devices
        .iter()
        .any(ss_config::Device::uart_rx_irq)
}
pub(super) fn requires_board(p: &Project) -> Fallible<bool> {
    Ok(p.has_lptim() || p.hardware.flash_writable() || p.hardware.fmc_enabled() || p.usb_enabled() || p.rtc_enabled() || p.watchdogs() || can_tx(p)
        || p.exti_enabled()
        || ip_routes(p)
        || p.hardware.vendor.is_some()
        || sd_read(p)
        || p.native_storage()
        || stepped_bus(p)
        || stepped_adc(p)
        || uart_rx_irq(p)
        || (p.chip()?.proxy_excludes_devices() && drivers(p)))
}
pub fn drivers(p: &Project) -> bool {
    p.hardware
        .devices
        .iter()
        .any(|d| d.settings.get("init") == Some(&1))
}
pub fn devices(p: &Project, out: &Path) -> Fallible<String> {
    use ss_config::Right;
    let devs = p.resolve_devices()?;
    super::build::write_json(&out.join("devices.json"), &devs)?;
    let mut result = String::new();
    if !drivers(p) && !p.system.kernel.mpu {
        return Ok(result);
    }
    if let Some(bytes)=p.raster_bytes() {
        result+=&format!("const RASTER_BYTES:usize={bytes};\n");
    }
    for (second,name) in [(false,"CARD_BYTES"),(true,"CARD2_BYTES")] {
        if p.named_card(second) {
            result+= &format!("const {name}:usize={};\n",p.card_blocks(second)*512);
        }
    }
    if sd_read(p) || p.native_storage() {
        result += &format!("const SD_TICK_HZ:u32={};\n", p.system.kernel.tick_hz);
    }
    if let Some(plan)=p.flash_partition()?{
        result+=&format!("static FLASH_REGION:[u32;7]={:?};\n",plan.words());
    }
    if let Some(words)=p.hardware.fmc_words()?{
        result+=&format!("static FMC_PLAN:[u32;19]={words:?};\n");
    }
    let mut grants = String::new();
    let mut count = 0;
    for (i, app) in p.system.apps.iter().enumerate() {
        for cap in &app.permissions {
            let id = p
                .hardware
                .devices
                .iter()
                .position(|d| d.name == p.hardware.controller(&cap.device))
                .unwrap();
            let bits = cap.rights.iter().fold(0u8, |b, r| {
                b | match r {
                    Right::Read => 1,
                    Right::Write => 2,
                    Right::Configure => 4,
                    Right::Manage => 8,
                    Right::Reset => 16,
                    Right::Dma => 32,
                }
            });
            grants+=&format!("ss_kernel::protection::Capability{{owner:{i},device:{id},rights:{bits},first:{},last:{},exclusive:{}}},\n",cap.first,cap.last,cap.exclusive);
            count += 1;
        }
    }
    result += &format!("static GRANTS:[ss_kernel::protection::Capability;{count}]=[{grants}];\n");
    if !drivers(p) {
        return Ok(result);
    }
    let plans: Vec<_> = devs.iter().filter_map(|dev| dev.can.as_ref().map(|p|p.words)).collect();
    if let Some(first)=plans.first() {
        let count=plans.len();
        let model=first[1]&255;
        let kept=if plans.iter().any(|p|p[7]!=0) {3} else {0};
        result+=&format!("const CAN_COUNT:usize={count};\nstatic CAN_PLAN:[[u32;16];CAN_COUNT]={plans:?};\nconst CAN_MODEL:u8={model};\nconst CAN_KEEP:usize={kept};\n");
    }
    if stepped_bus(p) {
        let buses: Vec<_> = p
            .hardware
            .devices
            .iter()
            .enumerate()
            .filter_map(|(index, d)| p.uses_bus(d).then_some(index))
            .collect();
        result+=&format!("const BUS_COUNT:usize={};\nconst BUS_IDS:[u16;BUS_COUNT]={buses:?};\nconst BUS_MAX_TICKS:u32={};\n",buses.len(),p.system.kernel.tick_hz);
    }
    if let Some(id) = p
        .hardware
        .devices
        .iter()
        .position(|d| d.stepped_adc(p.system.mode))
    {
        // At least one millisecond even when submitted just before a tick.
        let timeout = p.system.kernel.tick_hz.div_ceil(1000) + 1;
        result += &format!("const ADC_DEVICE:u16={id};\nconst ADC_TIMEOUT_TICKS:u32={timeout};\n");
    }
    let rx: Vec<_> = p
        .hardware
        .devices
        .iter()
        .enumerate()
        .filter_map(|(i, d)| d.uart_rx_irq().then_some(i))
        .collect();
    if !rx.is_empty() {
        result += &format!(
            "const RX_COUNT:usize={};\nstatic RX_IDS:[u16;RX_COUNT]={rx:?};\n",
            rx.len()
        );
    }
    let ring:Vec<_>=p.hardware.devices.iter().enumerate().filter_map(|(i,d)|d.uart_ring().then_some(i)).collect();
    if !ring.is_empty(){
        result+=&format!("const RING_COUNT:usize={};\nstatic RING_IDS:[u16;RING_COUNT]={ring:?};\n",ring.len());
    }
    let wake=p.lp_vectors();
    if !wake.is_empty(){
        result+=&format!("const LP_COUNT:usize={};\nstatic LP_VECTORS:[[u8;3];LP_COUNT]={wake:?};\n",wake.len());
    }
    let events=p.bus_irqs();
    if !events.is_empty(){
        result+=&format!("static BUS_VECTORS:[[u8;4];{}]={events:?};\n",events.len());
    }
    let mut bindings = String::new();
    let mut routes = 0;
    for r in devs.iter().filter_map(|d| d.route.as_ref()).chain(devs.iter().flat_map(|d| &d.selects)) {
        bindings += &format!(
            "ss_stm32::native::Route{{hw:ss_stm32::silicon::{}::{},words:{:?}}},\n",
            r.family, r.name, r.words
        );
        routes += 1;
    }
    if routes != 0 {
        result += &format!("static IP_ROUTES:[ss_stm32::native::Route;{routes}]=[{bindings}];\n");
    }
    if p.has_frames(){
        let plan=p.frame_plan()?;
        result+=&format!("const FRAME_BYTES:usize={};\nconst D3_EXTRA:usize={};\nstatic FRAME_PLAN:[[u32;4];{}]={:?};\n",plan.main_bytes,plan.d3_bytes,plan.windows.len(),plan.windows);
    }
    let dma=p.dma_plan()?;
    if !dma.is_empty(){
        let bdma=p.bdma_slots()?;
        let map=if p.chip()?.g4_category()==2 { "g431" } else { p.chip()?.driver };
        if bdma>0 { result+=&format!("const BDMA_SLOTS:usize={bdma};\n"); }
        result+=&format!("const DMA_MAP:ss_stm32::bus::burst::Map=ss_stm32::bus::burst::{};\nconst BURST_SLOTS:usize={};\nstatic BURST_PLAN:[ss_stm32::bus::burst::Plan;{}]={dma:?};\n",map.to_uppercase(),p.burst_slots()?-bdma,dma.len());
    }
    let edges = p.exti_routes()?;
    if !edges.is_empty() {
        result+=&format!("const EXTI_MAP:ss_stm32::exti::Map=ss_stm32::exti::{};\nstatic EDGE_PLAN:[ss_stm32::exti::Plan;{}]={edges:?};\n",p.chip()?.driver.to_uppercase(),edges.len());
    }
    let mut pins = String::new();
    let mut devices = String::new();
    let mut pin_count = 0;
    for dev in &devs {
        devices += &format!(
            "Device{{kind:Kind::{},enabled:{},parameter:{},mask:{},outputs:{},dma:{}}},\n",
            dev.kind, dev.enabled, dev.parameter, dev.mask, dev.outputs, dev.dma
        );
        if dev.enabled {
            for pad in &dev.pins {
                pins += &format!(
                    "Pin{{bank:{},index:{},mode:{},af:{},open_drain:{},high:{},pull:{},speed:{}}},\n",
                    pad.bank, pad.index, pad.mode, pad.af, pad.open_drain, pad.high,pad.pull,pad.speed
                );
                pin_count += 1;
            }
        }
    }
    let mask=p.chip()?.gpio;
    if p.chip()?.driver=="f103" {
        let remap=p.afio_map()?;
        if remap!=0 {
            result+=&format!("static AFIO_PLAN:[u32;1]=[{remap}];\n");
        }
        result+=&format!("const BONDED_PADS:&[u16]=&{:?};\n",&mask[..5]);
    }
    result+=&format!("use ss_stm32::{{Device,Kind,Pin}};\nconst DEVICE_COUNT:usize={};\nstatic DEVICES:[Device;DEVICE_COUNT]=[{devices}];\nstatic PINS:[Pin;{pin_count}]=[{pins}];\n",devs.len());
    // Cross-check emitted startup pins against the selected package. No
    // runtime catalog or per-call lookup is needed by the v2 GPIO adapters.
    if pin_count>0 {
        result+=&format!("const _:()={{let allowed:[u16;{}]={mask:?};let mut i=0;
        while i<PINS.len(){{let p=PINS[i];assert!(p.index<16&&allowed[p.bank as usize]&(1<<p.index)!=0);i+=1;}}
        }};\n",mask.len());
    }
    Ok(result)
}

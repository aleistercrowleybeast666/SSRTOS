use super::Fallible;
use ss_config::{IpcKind, Project};
use std::{fs, path::Path};

/// Resolve object names before compilation. Only the owning app receives
/// constants for its objects. Runtime checks the calling thread independently.
pub fn ipc(p: &Project, out: &Path) -> Fallible<String> {
    let mut locks = String::new();
    let mut semaphores = String::new();
    let mut table = String::new();
    let (mut m, mut s, mut q, mut ev, mut words, mut total) = (0u32, 0u32, 0u32, 0u32, 0u32, 0u32);
    for (ai, app) in p.system.apps.iter().enumerate() {
        let dir = out.join(format!("app_{ai}"));
        fs::create_dir_all(&dir)?;
        let mut header =
            String::from("#ifndef __SS_CONFIG_H\n#define __SS_CONFIG_H\n#include <stdint.h>\n");
        let mut rust = String::new();
        for obj in &app.ipc {
            let name = obj.name.to_ascii_uppercase();
            header += &format!("#define SS_IPC_{name} UINT16_C({total})\n");
            rust += &format!("pub const IPC_{name}:u16={total};\n");
            let cap = obj.capacity;
            let offset = words;
            let index = match obj.kind {
                IpcKind::Semaphore => {
                    semaphores+=&format!("match ss_comm::Semaphore::new({},{cap}){{Ok(v)=>v,Err(_)=>panic!(\"invalid semaphore\")}},",obj.initial);
                    s += 1;
                    s - 1
                }
                IpcKind::Mutex => {
                    locks += &format!("ss_comm::Mutex::new({},{:?}),", obj.recursive, obj.ceiling);
                    m += 1;
                    m - 1
                }
                IpcKind::Queue => {
                    words += u32::from(cap);
                    q += 1;
                    q - 1
                }
                IpcKind::Event => {
                    ev += 1;
                    ev - 1
                }
            };
            table+=&format!("ipc::Def{{owner:{ai},kind:ipc::Kind::{:?},slot:{index},offset:{offset},capacity:{cap},policy:ss_comm::Overflow::{:?}}},\n",obj.kind,obj.overflow);
            total += 1;
        }
        header += "#endif\n";
        fs::write(dir.join("ss_config.h"), header)?;
        fs::write(dir.join("config.rs"), rust)?;
    }
    if total == 0 {
        return Ok(String::new());
    }
    Ok(format!(
        "
const IPC_LOCKS:usize={m};
const IPC_SEMS:usize={s};
const IPC_EVENTS:usize={ev};
const IPC_QUEUES:usize={q};
const IPC_WORDS:usize={words};
const LOCK_INIT:[ss_comm::Mutex;IPC_LOCKS]=[{locks}];
const SEM_INIT:[ss_comm::Semaphore;IPC_SEMS]=[{semaphores}];
const IPC:[ipc::Def;{total}]=[{table}];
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

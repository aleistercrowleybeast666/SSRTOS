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

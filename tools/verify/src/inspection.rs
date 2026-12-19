//! SSD1 is decoded from little-endian bytes without sharing Rust layout or
//! pointers with the target. Only publish fields permitted to the console.
use super::{check, hash, word, Project, Result};
use serde_json::{json, Value};

const APP_PHASE: [&str; 6] = [
    "Stopped", "Starting", "Running", "Paused", "Stopping", "Faulted",
];
const THREAD_STATE: [&str; 4] = ["Dormant", "Ready", "Waiting", "Suspended"];

pub fn inspection_bytes(p: &Project) -> u32 {
    let apps = &p.system.apps;
    let threads: usize = apps.iter().map(|a| a.threads.len()).sum();
    ((16 + apps.len() * 4 + threads * 16 + 80 + 1) * 4) as u32
}
fn valid_limit(value: u32, limit: u32) -> bool {
    if limit == 0 {
        value == u32::MAX
    } else {
        value <= limit
    }
}
fn remaining(value: u32) -> Option<u32> {
    (value != u32::MAX).then_some(value)
}
pub fn decode_inspection(p: &Project, data: &[u8], sim: bool) -> Result<Value> {
    let sys = &p.system;
    let apps = &sys.apps;
    let k = &sys.kernel;
    check(
        sys.services.debug_snapshot && k.tick_hz != 0 && data.len() == inspection_bytes(p) as usize,
        "SSD1 disabled or unexpected length",
    )?;
    let owner = p.shell_owner().ok_or("SS430 no SSD1 owner")?;
    let digest = hash(data);
    if data.iter().all(|&b| b == 0) {
        check(sim, "no published SSD1 record")?;
        return Ok(json!({"format":"SSD1","available":false,"simulation":true,"sha256":digest}));
    }
    let w: Vec<_> = (0..data.len()).step_by(4).map(|i| word(data, i)).collect();
    let n: usize = apps.iter().map(|a| a.threads.len()).sum();
    let timed = super::tables::timed(p);
    let generation = w[0];
    let actor = w[6] as usize;
    check(
        generation != 0 && generation.is_multiple_of(2) && w.last() == Some(&generation),
        "SSD1 publication incomplete",
    )?;
    check(
        w[1] == 0x3144_5353
            && w[2] as usize == w.len()
            && w[3] as usize == apps.len()
            && w[4] as usize == n
            && w[5] as usize == owner
            && actor < n
            && w[7] == w[8]
            && w[12] == u32::from(timed)
            && w[13] == u32::from(sim)
            && w[14] == p.hardware.cpu_hz / k.tick_hz
            && w[15] < 256,
        "SSD1 header does not match project",
    )?;
    let ticks = u64::from(w[8]) | (u64::from(w[9]) << 32);
    let idle = u64::from(w[10]) | (u64::from(w[11]) << 32);
    check(idle <= ticks, "SSD1 idle count exceeds elapsed time")?;
    let phase = (ticks % u64::from(k.frame_ticks.max(1))) as u32;
    let mut applications = Vec::new();
    let mut threads = Vec::new();
    let mut owners = Vec::new();
    let mut accounted = idle;
    let mut saturated = false;
    let mut pos = 16 + apps.len() * 4;
    for (i, a) in apps.iter().enumerate() {
        let life = &w[16 + i * 4..20 + i * 4];
        let state = APP_PHASE
            .get(life[0] as usize)
            .ok_or("SS430 SSD1 application phase")?;
        check(
            life[3] == u32::from(a.shell_control) && (i != owner || *state == "Running"),
            "SSD1 application control",
        )?;
        let mut total = None;
        for t in &a.threads {
            let j = threads.len();
            owners.push(i);
            let r = &w[pos..pos + 16];
            pos += 16;
            let st = THREAD_STATE
                .get(r[1] as usize)
                .ok_or("SS430 SSD1 thread state")?;
            let current = j == actor;
            check(
                r[0] as usize == i
                    && r[2] < 32
                    && r[3] == t.stack_bytes
                    && r[4] <= t.stack_bytes
                    && r[7] == u32::from(current)
                    && (!current || (owner == i && *st == "Ready"))
                    && r[8] as usize == i
                    && valid_limit(r[9], t.budget_ticks)
                    && valid_limit(r[10], a.budget_ticks)
                    && (t.budget_ticks != 0 || r[11] == 0)
                    && (a.budget_ticks != 0 || r[12] == 0)
                    && (t.deadline_ticks != 0 || r[13] == 0)
                    && r[14] == phase
                    && r[15] == 0,
                "SSD1 thread, stack, budget or owner",
            )?;
            check(
                total.is_none_or(|v| v == (r[10], r[12])),
                "SSD1 app totals disagree",
            )?;
            total = Some((r[10], r[12]));
            saturated |= r[6] == u32::MAX;
            accounted = accounted
                .checked_add(u64::from(r[6]))
                .ok_or("SS430 SSD1 CPU tick overflow")?;
            threads.push(
                json!({"id":j,"app":a.name,"entry":t.entry,"state":st,"current":current,
                "priority":r[2],"stack_bytes":r[3],"observed_bytes":r[4],"switches":r[5],
                "cpu_ticks":r[6],"remaining":remaining(r[9]),"limit":t.budget_ticks,
                "exhaustions":r[11],"missed":r[13]}),
            );
        }
        applications.push(json!({"id":i,"name":a.name,"phase":state,"generation":life[1],
            "faults":life[2],"shell_control":a.shell_control,"limit":a.budget_ticks,
            "remaining":total.and_then(|(left,_)|remaining(left)),"exhaustions":total.map(|(_,e)|e)}));
    }
    check(
        accounted <= ticks && (saturated || accounted == ticks),
        "SSD1 CPU tick total",
    )?;
    let mut faults = Vec::new();
    for age in 0..8 {
        let r = &w[pos..pos + 10];
        pos += 10;
        if w[15] & (1 << age) == 0 {
            check(
                r.iter().all(|&v| v == 0),
                "SSD1 hidden fault has nonzero fields",
            )?;
            continue;
        }
        let app = r[1] as usize;
        let thread = r[2] as usize;
        check(
            app < apps.len()
                && owners.get(thread) == Some(&app)
                && (app == owner || apps[owner].supervises.contains(&apps[app].name))
                && (ticks >= 1 << 32 || u64::from(r[4]) <= ticks),
            "SSD1 fault ownership or timestamp",
        )?;
        faults.push(
            json!({"age":age,"kind":r[0],"app":apps[app].name,"thread":thread,
            "entry":threads[thread]["entry"],"generation":r[3],"tick":r[4],
            "pc":r[5],"sp":r[6],"status":r[7],"address":r[8],"exception_return":r[9]}),
        );
    }
    Ok(
        json!({"format":"SSD1","sha256":digest,"available":true,"generation":generation,
        "simulation":sim,"publisher":actor,"tick":w[7],"ticks":ticks.to_string(),
        "idle_ticks":idle.to_string(),"tick_hz":k.tick_hz,"frame_phase":phase,"saturated":saturated,
        "apps":applications,"threads":threads,"faults":faults}),
    )
}

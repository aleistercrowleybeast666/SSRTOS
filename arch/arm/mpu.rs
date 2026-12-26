use super::*;
use ss_app::Action;
use ss_arm::regions::Attributes;
use ss_core::Region;
use ss_kernel::protection::Fault;

const TYPE: usize = 0xe000_ed90;
const CTRL: usize = 0xe000_ed94;
const RNR: usize = 0xe000_ed98;
const RBAR: usize = 0xe000_ed9c;
// RASR on PMSAv7, RLAR on PMSAv8.
const REGION_CONTROL: usize = 0xe000_eda0;
#[cfg(ss_v8m)]
const MAIR0: usize = 0xe000_edc0;

// Derived exclusively from immutable application regions and thread stacks.
// Keep splitting, alignment checks and arithmetic out of the masked switch.
// The independent ELF reader checks every RBAR/RLAR word for every thread.
#[cfg(ss_v8m)]
#[used]
#[export_name = "ss_table_PMSA8"]
#[link_section = ".ss.table.PMSA8"]
static PMSA8: [[u32; 8]; THREAD_COUNT] = {
    let mut rows = [[0; 8]; THREAD_COUNT];
    let mut i = 0;
    while i < THREAD_COUNT {
        let app = REGIONS[THREADS[i].app as usize];
        rows[i] = match ss_arm::pmsav8::encode(app.code, app.data, STACK_BASE[i] as u32) {
            Ok(row) => row,
            Err(_) => panic!("invalid PMSAv8 region"),
        };
        i += 1;
    }
    rows
};

// PMSAv6 uses the complete minimum-size region for each guard.
#[cfg(ss_v6m)]
#[used]
#[export_name = "ss_table_PMSA6"]
#[link_section = ".ss.table.PMSA6"]
static PMSA6: [[u32; 6]; THREAD_COUNT] = {
    let mut rows = [[0; 6]; THREAD_COUNT];
    let mut i = 0;
    while i < THREAD_COUNT {
        let app = REGIONS[THREADS[i].app as usize];
        rows[i] = match ss_arm::pmsav6::encode(app.code, app.data, STACK_BASE[i] as u32) {
            Ok(row) => row,
            Err(_) => panic!("invalid PMSAv6 region"),
        };
        i += 1;
    }
    rows
};
#[cfg(not(ss_v6m))]
const MMFAR: usize = 0xe000_ed34;
#[cfg(not(ss_v6m))]
const BFAR: usize = 0xe000_ed38;

#[derive(Clone, Copy)]
#[repr(C)]
pub(super) struct RegionPair {
    pub code: Region,
    pub data: Region,
    pub restart: bool,
}
fn region(slot: u32, base: u32, control: u32) {
    write(RNR, slot);
    write(RBAR, base);
    write(REGION_CONTROL, control);
}

fn check_layout(attrs: &mut [Attributes; APP_COUNT]) {
    for (i, part) in REGIONS.iter().enumerate() {
        let Ok(rule) = Attributes::prepare(part.code, part.data, cfg!(any(ss_h743, ss_reset_m7))) else {
            fatal(0x601);
        };
        for prev in &REGIONS[..i] {
            if prev.code.overlaps(part.code)
                || prev.data.overlaps(part.data)
                || prev.code.overlaps(part.data)
                || prev.data.overlaps(part.code)
            {
                fatal(0x602);
            }
        }
        attrs[i] = rule;
    }
    for (id, t) in THREADS.iter().enumerate() {
        let app = t.app as usize;
        let base = STACK_BASE[id] as u32;
        if app >= APP_COUNT
            || attrs[app]
                .reserve_stack(REGIONS[app].data, base, t.stack_bytes as u32, cfg!(any(ss_h743, ss_reset_m7)))
                .is_err()
        {
            fatal(0x603);
        }
    }
    for (i, part) in REGIONS.iter().enumerate() {
        let memory = &MEMORY[i];
        let start = part.data.base as usize;
        let limit = start + attrs[i].wipe_bytes() as usize;
        if !(start <= memory.data as usize
            && memory.data as usize <= memory.end as usize
            && memory.end as usize <= memory.bss as usize
            && memory.bss as usize <= memory.zero_end as usize
            && memory.zero_end as usize <= limit)
        {
            fatal(0x604);
        }
    }
}

pub(super) fn init(attrs: &mut [Attributes; APP_COUNT]) {
    check_layout(attrs);
    #[cfg(ss_v8m)]
    let required = ss_arm::pmsav8::SLOTS;
    #[cfg(not(ss_v8m))]
    let required = 3;
    if (read(TYPE) >> 8) & 255 < required {
        fatal(0x600);
    }
    barriers();
    write(CTRL, 0);
    for i in 0..((read(TYPE) >> 8) & 255) {
        write(RNR, i);
        write(REGION_CONTROL, 0);
    }
    #[cfg(ss_v8m)]
    write(MAIR0, ss_arm::pmsav8::MAIR);
    for (i, part) in REGIONS.iter().enumerate() {
        unsafe {
            core::ptr::write_bytes(part.data.base as *mut u8, 0, part.data.size as usize);
        }
        MEMORY[i].restore();
    }
    barriers();
}
/// Only called on MSP while masked. Default mapping is privileged only.
/// A thread can use its own executable, XN RAM and no direct peripherals.
pub(super) fn activate(next: usize, attrs: &[Attributes; APP_COUNT]) {
    barriers();
    write(CTRL, 0);
    if next != IDLE {
        #[cfg(ss_v6m)]
        {
            let _ = attrs;
            let row = &PMSA6[next];
            region(0, row[0], row[1]);
            region(1, row[2], row[3]);
            region(2, row[4], row[5]);
        }
        #[cfg(not(any(ss_v8m, ss_v6m)))]
        {
            let app = THREADS[next].app as usize;
            let part = &REGIONS[app];
            let rule = &attrs[app];
            region(0, part.code.base, rule.code);
            region(1, part.data.base, rule.data);
            region(2, STACK_BASE[next] as u32, rule.guard);
        }
        #[cfg(ss_v8m)]
        {
            let _ = attrs;
            let row = &PMSA8[next];
            region(0, row[0], row[1]);
            region(1, row[2], row[3]);
            region(2, row[4], row[5]);
            region(3, row[6], row[7]);
        }
        write(CTRL, 5);
    }
    barriers();
    let privilege = u32::from(next != IDLE);
    unsafe {
        #[cfg(ss_v6m)]
        asm!("mrs r1, CONTROL", "movs r2, #1", "bics r1, r2", "orrs r1, r0",
             "msr CONTROL, r1", "isb", in("r0") privilege, out("r1") _, out("r2") _,
             options(nostack));
        #[cfg(not(ss_v6m))]
        asm!("mrs r1, CONTROL","bic r1, r1, #1","orr r1, r1, {bit}",
             "msr CONTROL, r1","isb",bit=in(reg) privilege,out("r1") _,options(nostack));
    }
}

impl Runtime {
    pub(super) fn mpu_call(&mut self, frame: usize, op: u32, a: u32, b: u32) -> Ss<u32> {
        let caller = THREADS[self.actual].app;
        match op {
            60 => {
                let f = self.faults.get(a as usize)?;
                if f.app != caller as u32 && CONTROL[caller as usize] & (1 << f.app) == 0 {
                    return Err(SsResult::Denied);
                }
                self.check_words(frame, b, 10)?;
                for (i, v) in [
                    f.kind,
                    f.app,
                    f.thread,
                    f.generation,
                    f.tick,
                    f.pc,
                    f.sp,
                    f.status,
                    f.address,
                    f.exception_return,
                ]
                .into_iter()
                .enumerate()
                {
                    write(b as usize + 4 * i, v);
                }
            }
            61 => {
                let device = u16::try_from(a).map_err(|_| SsResult::Invalid)?;
                let rights = u8::try_from(b).map_err(|_| SsResult::Invalid)?;
                let first = read(frame + 8);
                let last = read(frame + 12);
                if !GRANTS
                    .iter()
                    .any(|g| g.check(caller as u16, device, rights, first, last).is_ok())
                {
                    return Err(SsResult::Denied);
                }
            }
            _ => return Err(SsResult::Unsupported),
        }
        Ok(0)
    }
    fn quarantine(&mut self, app: usize) {
        let retry = self.apps.life[app].fault(RESTART_LIMIT) && REGIONS[app].restart;
        self.apps.pending = Some((
            app as u8,
            if retry { Action::Restart } else { Action::Stop },
        ));
    }
    pub(super) fn reject_saved_frame(&mut self, id: usize) {
        let app = THREADS[id].app as usize;
        self.faults.push(Fault {
            kind: 0x82,
            app: app as u32,
            thread: id as u32,
            generation: self.apps.life[app].generation(),
            tick: self.core.now(),
            pc: 0,
            sp: self.saved[id].sp as u32,
            status: 0,
            address: 0,
            exception_return: self.saved[id].exception_return,
        });
        self.quarantine(app);
    }
    pub(super) fn isolate(&mut self, sp: usize, exc: u32, kind: u32) -> Restore {
        #[cfg(ss_cycle_budget)]
        self.end_interval(quota::End::Fault);
        #[cfg(ss_job_trace)]
        job_trace::reject();
        let id = self.actual;
        let app = THREADS[id].app as usize;
        // Armv6-M has no configurable fault status or stacking validity
        // flags. Never dereference or attribute a possibly incomplete frame.
        #[cfg(ss_v6m)]
        let (status, address, pc) = (0, 0, 0);
        #[cfg(not(ss_v6m))]
        let status = read(CFSR);
        #[cfg(not(ss_v6m))]
        let address = if status & 0x80 != 0 {
            read(MMFAR)
        } else if status & 0x8000 != 0 {
            read(BFAR)
        } else {
            0
        };
        #[cfg(not(ss_v6m))]
        let complete = status & 0x3838 == 0 && sp & 3 == 0 && self.saved[id].contains(sp, 32);
        #[cfg(not(ss_v6m))]
        let pc = if complete { read(sp + 24) } else { 0 };
        self.faults.push(Fault {
            kind,
            app: app as u32,
            thread: id as u32,
            generation: self.apps.life[app].generation(),
            tick: self.core.now(),
            pc,
            sp: sp as u32,
            status,
            address,
            exception_return: exc,
        });
        #[cfg(not(ss_v6m))]
        write(CFSR, status);
        barriers();
        // A rejected PendSV stack has no newly saved thread frame. Preserve
        // the accounting counters but never restart a job from stale state.
        #[cfg(ss_time)]
        {
            self.time.exhausted = None;
        }
        if self.finish_control().is_err() {
            fatal(0x510);
        }
        self.quarantine(app);
        self.choose()
    }
}

#[no_mangle]
extern "C" fn ss_arch_fault(sp: usize, exc: u32, kind: u32) -> Restore {
    // No second mutable borrow from faults which interrupted the kernel.
    // Only a basic frame from Thread mode on PSP is attributable to an
    // M0+ app. NMI and faults from handlers or the startup stack are fatal.
    #[cfg(ss_v6m)]
    if exc != 0xffff_fffd || !matches!(kind, 0 | 3) {
        fatal(0x300 + kind);
    }
    #[cfg(not(ss_v6m))]
    if !matches!(exc, 0xffff_fffd | 0xffff_ffed) || !matches!(kind, 0 | 4..=6) {
        fatal(0x300 + kind);
    }
    let rt = unsafe { &mut *RUNTIME.0.get() };
    if rt.actual == IDLE {
        fatal(0x320);
    }
    rt.isolate(sp, exc, kind)
}

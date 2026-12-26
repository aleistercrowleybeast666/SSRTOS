//! Trusted single-core Cortex-M adapter. All entry points except reset and fatal
//! faults are serialized by PRIMASK in entry.S. No references cross an exit.
#![no_std]
#![deny(unsafe_op_in_unsafe_fn)]
use core::{
    arch::asm,
    cell::UnsafeCell,
    ptr::{read_volatile, write_volatile},
};
use ss_core::{Ss, SsResult, Tick};
use ss_kernel::{CoreState, Notification, Wake, NONE, NOTIFY_KEY};

#[cfg(ss_apps)]
mod apps;
#[cfg(ss_schedule_trace)]
mod dispatch_trace;
#[cfg(ss_driver)]
mod driver;
#[cfg(ss_dynamic)]
mod dynamic;
#[cfg(ss_debug_snapshot)]
mod inspection;
#[cfg(any(
    ss_clock_plan,
    ss_vendor_gates,
    ss_driver,
    ss_cycle_budget,
    ss_cache,
    ss_cycles,
    ss_job_trace,
    all(ss_schedule_trace, not(ss_simulation))
))]
mod io;
#[cfg(ss_ipc)]
mod ipc;
#[cfg(ss_job_trace)]
mod job_trace;
#[cfg(ss_mpu)]
mod mpu;
#[cfg(ss_cycles)]
mod profile;
#[cfg(ss_cycle_budget)]
mod quota;
#[cfg(ss_budget_trace)]
mod quota_trace;
#[cfg(ss_service)]
mod services;
#[cfg(ss_time)]
mod timing;
type Entry = unsafe extern "C" fn();
#[repr(C)]
struct ThreadDef {
    app: u8,
    priority: u8,
    threshold: u8,
    notify: u8,
    entry: Entry,
    stack_bytes: usize,
}
include!(env!("SS_BINDINGS"));

extern "C" {
    fn ss_arch_idle();
    #[cfg(ss_mpu)]
    fn ss_arch_fill_blocks(dest: *mut u32, blocks: usize, value: u32);
    fn ss_kernel_thread_exit();
    static mut __stacks_start: u32;
    #[cfg(ss_compact_stack)]
    static __msp_floor: u32;
}

/// # Safety
/// The caller owns this entire SRAM range and excludes concurrent accesses.
/// No device address or arbitrary application pointer is accepted.
#[cfg(ss_mpu)]
unsafe fn fill_private_ram(dest: usize, bytes: usize, value: u32) {
    if dest & 3 != 0 || bytes & 31 != 0 || dest.checked_add(bytes).is_none() {
        fatal(0x605);
    }
    unsafe { ss_arch_fill_blocks(dest as *mut u32, bytes / 32, value) }
}

// The MPU adapter returns an AAPCS32 pair (sp, exception_return) in r0:r1.
// Non-MPU targets keep their compact single-register return ABI.
#[cfg(ss_mpu)]
type Restore = u64;
#[cfg(not(ss_mpu))]
type Restore = usize;

#[cfg(any(ss_mpu, ss_time))]
const RESTART_LIMIT: u8 = 2;
const IDLE: usize = THREAD_COUNT;
const CONTEXTS: usize = THREAD_COUNT + 1;
const IDLE_BYTES: usize = 256;
const GUARD: u32 = 0xeffe_cace;
const BOOT_FRAME: usize = 17;
// The seventh veneer is thread_exit. Thumb-1 needs twelve bytes per
// stub to put the operation in r12. The low bit marks a Thumb return.
// Use the same checked offset on initial entry, restart and replenishment.
#[cfg(ss_mpu)]
const APP_EXIT_THUMB: u32 = (6 * if cfg!(any(ss_v6m, ss_v8base)) { 12 } else { 8 }) | 1;
const PENDSVSET: u32 = 1 << 28;
const ICSR: usize = 0xe000_ed04;
#[cfg(all(not(any(ss_v6m, ss_v8base)), any(ss_mpu, not(ss_simulation))))]
const CFSR: usize = 0xe000_ed28;
const SYSTICK: usize = 0xe000_e010;

#[repr(align(8))]
struct Stacks([u8; STACK_BYTES + IDLE_BYTES]);

/// Owned only by the serialized exception path. NMI and kernel faults fail stop.
struct SingleCore<T>(UnsafeCell<T>);
unsafe impl<T> Sync for SingleCore<T> {}

#[link_section = ".stacks"]
#[used]
static STACKS: SingleCore<Stacks> =
    SingleCore(UnsafeCell::new(Stacks([0; STACK_BYTES + IDLE_BYTES])));

#[derive(Clone, Copy)]
struct Context {
    sp: usize,
    #[cfg(ss_mpu)]
    exception_return: u32,
    low: usize,
    high: usize,
    pending: usize,
    #[cfg(ss_shell)]
    peak: usize,
    #[cfg(any(
        ss_queue, ss_apps, ss_driver, ss_dynamic, ss_stream, ss_message, ss_waitset, ss_pool
    ))]
    user_sp: usize,
}
impl Context {
    const EMPTY: Self = Self {
        sp: 0,
        #[cfg(ss_mpu)]
        exception_return: ss_arm::frame::BASIC,
        low: 0,
        high: 0,
        pending: 0,
        #[cfg(ss_shell)]
        peak: 0,
        #[cfg(any(
            ss_queue, ss_apps, ss_driver, ss_dynamic, ss_stream, ss_message, ss_waitset, ss_pool
        ))]
        user_sp: 0,
    };
    fn contains(&self, addr: usize, len: usize) -> bool {
        addr >= self.low + 4 && addr <= self.high && len <= self.high - addr
    }
    fn init(&mut self, low: usize, size: usize, entry: Entry) {
        self.low = low;
        self.high = low + size;
        self.sp = self.high - BOOT_FRAME * 4;
        #[cfg(ss_mpu)]
        {
            self.exception_return = ss_arm::frame::BASIC;
        }
        self.pending = 0;
        #[cfg(ss_shell)]
        {
            self.peak = BOOT_FRAME * 4;
        }
        // Generated stacks are disjoint and 8-byte aligned, at least 256 B.
        // The saved 17-word frame is word aligned. Static boot can paint
        // each word once without linking two bulk memory helpers. Retain
        // bulk initialization on paths that can rebuild a live context.
        #[cfg(not(any(ss_mpu, ss_dynamic, ss_lifecycle)))]
        {
            let mut dest = low + 4;
            while dest < self.sp {
                write(dest, 0xa5a5_a5a5);
                dest += 4;
            }
            while dest < self.high {
                write(dest, 0);
                dest += 4;
            }
        }
        unsafe {
            let frame = self.sp as *mut u32;
            #[cfg(any(ss_mpu, ss_dynamic, ss_lifecycle))]
            {
                // Static bounds are checked at MPU boot. Idle uses a separate
                // aligned 256-byte stack. No live context resides in this range.
                #[cfg(ss_mpu)]
                fill_private_ram(low, size, 0xa5a5_a5a5);
                #[cfg(not(ss_mpu))]
                core::ptr::write_bytes(low as *mut u8, 0xa5, size);
                core::ptr::write_bytes(frame, 0, BOOT_FRAME);
            }
            write_volatile(low as *mut u32, GUARD);
            frame.add(8).write(0xffff_fffd);
            frame
                .add(14)
                .write(ss_kernel_thread_exit as *const () as u32);
            frame.add(15).write(entry as *const () as u32 & !1);
            frame.add(16).write(1 << 24);
        }
    }
    #[cfg(ss_mpu)]
    fn check(&self, psp: usize, exc: u32) -> bool {
        let Some(layout) = ss_arm::frame::Layout::decode(exc) else {
            return false;
        };
        // Layout::contains already reserves 32 bytes. Armv6-M's dedicated
        // guard reserves 256 in total for each unprivileged stack. The
        // separate privileged idle stack never receives an MPU guard.
        #[cfg(ss_v6m)]
        let floor = if self.high.checked_sub(self.low) == Some(IDLE_BYTES) {
            self.low
        } else {
            let Some(floor) = self.low.checked_add(ss_arm::pmsav6::GUARD_BYTES as usize - 32) else {
                return false;
            };
            floor
        };
        #[cfg(not(ss_v6m))]
        let floor = self.low;
        if !layout.contains(floor, self.high, psp) || read(self.low) != GUARD {
            return false;
        }
        let padding = ((read(psp + 28) >> 9) & 1) as usize * 4;
        self.high - psp >= layout.hardware + padding
    }
    #[cfg(ss_mpu)]
    fn restorable(&self, id: usize) -> bool {
        let Some(layout) = ss_arm::frame::Layout::decode(self.exception_return) else {
            return false;
        };
        let Some(psp) = self.sp.checked_add(layout.software) else {
            return false;
        };
        self.check(psp, self.exception_return)
            && read(self.sp + 32) == self.exception_return
            && (self.pending == 0 || self.pending == psp)
            && (id == IDLE
                || layout.valid_thread(
                    self.high,
                    psp,
                    read(psp + 28),
                    read(psp + 24),
                    REGIONS[THREADS[id].app as usize].code,
                ))
    }
    #[cfg(not(ss_mpu))]
    fn check(&self, psp: usize, exc: u32) -> bool {
        let fp = exc & 16 == 0;
        let before = if fp { 100 } else { 36 };
        let after = if fp { 104 } else { 32 };
        psp & 7 == 0
            && psp
                .checked_sub(before)
                .is_some_and(|p| self.contains(p, before + after))
            && unsafe { read_volatile(self.low as *const u32) } == GUARD
    }
}

struct Runtime {
    core: CoreState<THREAD_COUNT>,
    saved: [Context; CONTEXTS],
    actual: usize,
    notes: [Notification; NOTIFY_COUNT],
    #[cfg(ss_ipc)]
    ipc: ipc::Objects,
    #[cfg(ss_dynamic)]
    dynamic: dynamic::Resources,
    #[cfg(ss_apps)]
    apps: apps::Applications,
    #[cfg(ss_mpu)]
    attrs: [ss_arm::regions::Attributes; APP_COUNT],
    #[cfg(ss_mpu)]
    faults: ss_kernel::protection::FaultLog<8>,
    #[cfg(ss_time)]
    time: timing::Timing,
    #[cfg(ss_cycle_budget)]
    quota: quota::Quota,
    #[cfg(ss_tickless)]
    armed: u32,
    #[cfg(ss_driver)]
    driver: driver::Devices,
    #[cfg(ss_service)]
    services: services::Services,
}
static RUNTIME: SingleCore<Runtime> = SingleCore(UnsafeCell::new(Runtime {
    core: CoreState::new(0, QUANTUM),
    saved: [Context::EMPTY; CONTEXTS],
    actual: IDLE,
    notes: [Notification::new(); NOTIFY_COUNT],
    #[cfg(ss_ipc)]
    ipc: ipc::Objects::new(),
    #[cfg(ss_dynamic)]
    dynamic: dynamic::Resources::new(),
    #[cfg(ss_apps)]
    apps: apps::Applications::new(),
    #[cfg(ss_mpu)]
    attrs: [ss_arm::regions::Attributes::EMPTY; APP_COUNT],
    #[cfg(ss_mpu)]
    faults: ss_kernel::protection::FaultLog::new(),
    #[cfg(ss_time)]
    time: timing::Timing::new(),
    #[cfg(ss_cycle_budget)]
    quota: quota::Quota::new(),
    #[cfg(ss_tickless)]
    armed: 1,
    #[cfg(ss_driver)]
    driver: driver::Devices::new(),
    #[cfg(ss_service)]
    services: services::Services::new(),
}));

fn write(address: usize, value: u32) {
    unsafe { write_volatile(address as *mut u32, value) }
}
fn read(address: usize) -> u32 {
    unsafe { read_volatile(address as *const u32) }
}
#[cfg(ss_compact_stack)]
#[inline]
fn check_exception_stack() {
    // Diagnostic sentinel only. A sampled word cannot enforce an MPU limit.
    if read(core::ptr::addr_of!(__msp_floor) as usize) != 0xa55a_3cc3 {
        fatal(0x106);
    }
}

fn schedule() {
    write(ICSR, PENDSVSET);
}
fn barriers() {
    unsafe { asm!("dsb", "isb", options(nostack, preserves_flags)) }
}

impl Runtime {
    fn candidate(&mut self) -> usize {
        #[cfg(ss_time)]
        if self.overrun().is_err() {
            fatal(0x520);
        }
        #[cfg(ss_mutex)]
        if self.ipc.refresh(&mut self.core).is_err() {
            fatal(0x501);
        }
        #[cfg(ss_lifecycle)]
        if self.finish_control().is_err() {
            fatal(0x510);
        }
        #[cfg(ss_apps)]
        let allowed = self.apps.eligible();
        #[cfg(not(ss_apps))]
        let allowed = u32::MAX;
        #[cfg(ss_time)]
        let allowed = allowed & self.time.schedule.eligible();
        self.core.select_allowed(allowed).map_or(IDLE, usize::from)
    }
    fn choose(&mut self) -> Restore {
        #[cfg(not(ss_mpu))]
        let next = self.candidate();
        #[cfg(ss_mpu)]
        let next = {
            let mut invalid = 0;
            loop {
                let id = self.candidate();
                if self.saved[id].restorable(id) {
                    break id;
                }
                // No recursion on the exception stack. Each rejected application
                // is stopped or reinitialized before another candidate is read.
                if id == IDLE || invalid >= APP_COUNT * (RESTART_LIMIT as usize + 1) {
                    fatal(0x103);
                }
                self.reject_saved_frame(id);
                invalid += 1;
            }
        };
        #[cfg(ss_shell)]
        self.services.switched(self.actual, next, self.core.now());
        self.actual = next;
        #[cfg(ss_tickless)]
        if next == IDLE {
            let step = self.core.next_event().min(0x01000000 / TICK_CYCLES).max(1);
            #[cfg(ss_time)]
            let step = step.min(self.time.schedule.next_event(None));
            if step > 1 {
                self.armed = step;
                write(SYSTICK + 4, TICK_CYCLES * step - 1);
                write(SYSTICK + 8, 0);
            }
        }
        #[cfg(ss_cycles)]
        let from = profile::stamp();
        #[cfg(ss_mpu)]
        mpu::activate(next, &self.attrs);
        #[cfg(ss_cycles)]
        if next != IDLE {
            profile::mpu(from);
        }
        let c = &mut self.saved[next];
        #[cfg(any(ss_v8m, ss_v81m, ss_v8base))]
        {
            // Single-domain profiles switch PSP in privileged Handler mode.
            // Guard the low 32 bytes in addition to the common software check.
            let limit = c.low + 32;
            let active: usize;
            unsafe {
                asm!("msr psplim, {0}", "isb", "mrs {1}, psplim", in(reg) limit, out(reg) active,
                     options(nostack, preserves_flags));
            }
            if active != limit {
                fatal(0x107);
            }
        }
        if c.pending != 0 {
            let status = match self.core.thread(next as u8).map(|t| t.wake()) {
                Ok(Wake::TimedOut) => SsResult::Timeout,
                Ok(Wake::Cancelled) => SsResult::Cancelled,
                Ok(Wake::OwnerDied) => SsResult::OwnerDied,
                _ => SsResult::Ok,
            };
            // Saved return slot, never supplied by the caller.
            write(c.pending, status as u32);
            c.pending = 0;
        }
        #[cfg(ss_mpu)]
        {
            let restore = (u64::from(c.exception_return) << 32) | c.sp as u64;
            #[cfg(ss_cycle_budget)]
            self.begin_interval(next);
            restore
        }
        #[cfg(not(ss_mpu))]
        {
            c.sp
        }
    }
    #[cfg(any(
        ss_queue, ss_apps, ss_driver, ss_dynamic, ss_stream, ss_message, ss_waitset, ss_pool
    ))]
    fn output_word(&self, id: usize, frame: usize, addr: usize) -> Ss {
        if addr & 3 == 0
            && addr >= frame + 32
            && addr >= self.saved[id].user_sp
            && self.saved[id].contains(addr, 4)
        {
            Ok(())
        } else {
            Err(SsResult::Denied)
        }
    }
    fn note(&self, id: usize) -> Ss<usize> {
        let slot = THREADS.get(id).ok_or(SsResult::Invalid)?.notify;
        if slot == NONE {
            return Err(SsResult::Unsupported);
        }
        Ok(slot as usize)
    }
    fn syscall(&mut self, frame: usize, op: u32, a: u32, b: u32) -> Ss<u32> {
        let id = self.actual;
        if id == IDLE {
            return Err(SsResult::Context);
        }
        match op {
            1 => return Ok(self.core.now()),
            2 => {
                self.core.sleep(a)?;
                schedule();
            }
            3 => {
                self.core.yield_current();
                schedule();
            }
            4 => {
                let slot = self.note(a as usize)?;
                if THREADS[id].app != THREADS[a as usize].app {
                    return Err(SsResult::Denied);
                }
                self.notes[slot].send(&mut self.core, a as u8, b)?;
                schedule();
            }
            5 => {
                let slot = self.note(id)?;
                if !self.notes[slot].pending() {
                    self.core.wait(id as u8, NOTIFY_KEY, a)?;
                    self.saved[id].pending = frame;
                    schedule();
                }
            }
            6 => {
                return Ok(self
                    .note(id)
                    .ok()
                    .and_then(|slot| self.notes[slot].take().ok())
                    .unwrap_or(0))
            }
            7 => {
                #[cfg(any(ss_dma, ss_sd_read, ss_media, ss_bus, ss_uart_rx, ss_adc_step, ss_lptim, ss_iflash, ss_usb, ss_rtc, ss_can_tx))]
                self.cancel_transfers(THREADS[id].app, Some(id as u8))?;
                #[cfg(ss_mutex)]
                self.ipc.abandon(&mut self.core, id as u8)?;
                #[cfg(ss_pool)]
                self.ipc.revoke_blocks(THREADS[id].app, id as u8)?;
                #[cfg(ss_dynamic)]
                self.dynamic.on_exit(id, THREADS[id].app)?;
                #[cfg(ss_time)]
                self.time.schedule.deactivate(id)?;
                self.core.remove(id as u8)?;
                schedule();
            }
            8 => return Ok(id as u32),
            #[cfg(ss_debug_snapshot)]
            121 => return self.publish_inspection(),
            #[cfg(ss_service)]
            100..=119 => return self.service_call(frame, op, a, b),
            #[cfg(ss_driver)]
            80..=99 => return self.driver_call(frame, op, a, b),
            #[cfg(ss_can_tx)]
            156..=161 => return self.driver_call(frame, op, a, b),
            #[cfg(ss_exti)]
            162 => return self.driver_call(frame, op, a, b),
            #[cfg(ss_capture)]
            163 => return self.driver_call(frame, op, a, b),
            #[cfg(ss_uart_burst)]
            164 => return self.driver_call(frame, op, a, b),
            #[cfg(ss_adc_scan)]
            165 => return self.driver_call(frame, op, a, b),
            #[cfg(ss_bus_recover)]
            166 => return self.driver_call(frame, op, a, b),
            #[cfg(ss_hw_watchdog)]
            167..=168 => return self.driver_call(frame, op, a, b),
            #[cfg(ss_rtc)]
            169..=171 => return self.driver_call(frame, op, a, b),
            #[cfg(ss_dac_pair)]
            172 => return self.driver_call(frame, op, a, b),
            #[cfg(ss_lin)]
            173..=174 => return self.driver_call(frame, op, a, b),
            #[cfg(ss_line)]
            175 => return self.driver_call(frame, op, a, b),
            #[cfg(ss_usb)]
            176..=178 => return self.driver_call(frame, op, a, b),
            #[cfg(ss_fmc)]
            179 => return self.driver_call(frame, op, a, b),
            #[cfg(ss_iflash)]
            180..=184 => return self.driver_call(frame, op, a, b),
            #[cfg(ss_lptim)]
            185..=188 => return self.driver_call(frame, op, a, b),
            #[cfg(ss_uart_events)]
            189 => return self.driver_call(frame, op, a, b),
            #[cfg(ss_dma2d)]
            190 => return self.driver_call(frame, op, a, b),
            #[cfg(ss_frame)]
            191..=193 => return self.driver_call(frame, op, a, b),
            #[cfg(ss_bus)]
            150..=153 => return self.driver_call(frame, op, a, b),
            #[cfg(ss_uart_rx)]
            154 => return self.driver_call(frame, op, a, b),
            #[cfg(ss_timer_control)]
            122..=125 => return self.driver_call(frame, op, a, b),
            #[cfg(any(ss_sd_read, ss_media))]
            126 | 155 => return self.driver_call(frame, op, a, b),
            #[cfg(ss_qspi)]
            120 => return self.driver_call(frame, op, a, b),
            #[cfg(ss_time)]
            64..=65 => return self.time_call(frame, op, a),
            #[cfg(ss_cycle_budget)]
            66 => return self.meter_call(frame, a),
            #[cfg(all(ss_time, not(ss_cycle_budget)))]
            66 => return Err(SsResult::Unsupported),
            #[cfg(ss_mpu)]
            60..=61 => return self.mpu_call(frame, op, a, b),
            #[cfg(ss_simulation)]
            250 => ss_arch_test_finish(a),
            #[cfg(ss_ports)]
            40..=44 => return self.port_call(frame, op, a, b),
            #[cfg(ss_records)]
            140 | 141 => return self.record_call(frame, op, a, b as usize),
            #[cfg(ss_lifecycle)]
            48..=53 => return self.control_call(frame, op, a, b),
            #[cfg(ss_dynamic)]
            32..=38 => return self.dynamic_call(frame, op, a, b),
            #[cfg(ss_pool)]
            70..=74 => return self.ipc_call(frame, op, a as usize, b),
            #[cfg(ss_ipc)]
            16..=30 => return self.ipc_call(frame, op, a as usize, b),
            _ => return Err(SsResult::Unsupported),
        }
        Ok(0)
    }
}

#[no_mangle]
extern "C" fn ss_arch_init() {
    #[cfg(any(ss_clock_plan,ss_vendor_gates))]
    if let Err(code) = ss_stm32::clock::start(&mut io::Io, &CLOCK_STEPS, &CLOCK_CHECKS) {
        fatal(code);
    }
    #[cfg(ss_cycles)]
    profile::init();
    #[cfg(ss_schedule_trace)]
    dispatch_trace::init();
    #[cfg(ss_job_trace)]
    job_trace::init();
    #[cfg(ss_bdma)]
    if io::init_bdma().is_err() {
        fatal(0x851);
    }
    #[cfg(ss_cache)]
    if ss_arm::cache::start(&mut io::Io, cfg!(ss_icache), cfg!(ss_dcache)).is_err() {
        fatal(0x850);
    }
    // SVC above the tick handler. PendSV has lowest urgency.
    // STM32 M0+ exposes only four urgency levels. Keep the ordering
    // SVC < compare < SysTick < PendSV at 0x00/0x40/0x80/0xc0.
    #[cfg(all(ss_v6m, ss_mpu))]
    write(0xe000_ed1c, 0);
    #[cfg(not(all(ss_v6m, ss_mpu)))]
    write(0xe000_ed1c, 0x4000_0000);
    write(0xe000_ed20, 0x80ff_0000);
    // Baseline profiles use fixed stack alignment and no configurable faults.
    #[cfg(not(any(ss_v6m, ss_v8base)))]
    {
        write(0xe000_ed14, read(0xe000_ed14) | (1 << 9));
        write(0xe000_ed24, read(0xe000_ed24) | 0x0007_0000);
    }
    let rt = unsafe { &mut *RUNTIME.0.get() };
    #[cfg(ss_mpu)]
    mpu::init(&mut rt.attrs);
    #[cfg(ss_driver)]
    if driver::init().is_err() {
        fatal(0x801);
    }
    #[cfg(ss_cycle_budget)]
    quota::init();
    #[cfg(ss_uart_ring)]
    if rt.driver.start_ring(None).is_err(){fatal(0x80b)}
    #[cfg(ss_rx_irq)]
    if rt.driver.start_rx().is_err() {
        fatal(0x804);
    }
    let stack_start = unsafe { core::ptr::addr_of_mut!((*STACKS.0.get()).0) as usize };
    #[cfg(not(ss_mpu))]
    let mut base = stack_start;
    for (i, t) in THREADS.iter().enumerate() {
        #[cfg(ss_mpu)]
        let base = STACK_BASE[i];
        rt.saved[i].init(base, t.stack_bytes, t.entry);
        #[cfg(ss_mpu)]
        write(
            rt.saved[i].sp + 14 * 4,
            REGIONS[t.app as usize].code.base + APP_EXIT_THUMB,
        );
        #[cfg(not(ss_mpu))]
        {
            base += t.stack_bytes;
        }
        #[cfg(ss_dynamic)]
        if i >= STATIC_COUNT {
            continue;
        }
        #[cfg(ss_time)]
        if rt.time.schedule.activate(i).is_err() {
            fatal(0x521);
        }
        if rt
            .core
            .start(i as u8, t.app, t.priority, t.threshold)
            .is_err()
        {
            fatal(0x101);
        }
    }
    rt.saved[IDLE].init(stack_start + STACK_BYTES, IDLE_BYTES, ss_arch_idle);
    #[cfg(ss_hw_watchdog)]
    if driver::watchdog::arm().is_err(){fatal(0x809)}
    barriers();
}

#[no_mangle]
extern "C" fn ss_arch_first() -> Restore {
    let rt = unsafe { &mut *RUNTIME.0.get() };
    write(SYSTICK + 4, TICK_CYCLES - 1);
    write(SYSTICK + 8, 0);
    let sp = rt.choose();
    #[cfg(ss_compact_stack)]
    check_exception_stack();
    #[cfg(ss_cycle_budget)]
    rt.quota.epoch();
    write(SYSTICK, 7);
    #[cfg(ss_job_trace)]
    job_trace::dispatched(rt.actual, rt.core.now());
    sp
}
#[no_mangle]
extern "C" fn ss_arch_check_stack(psp: usize, exc: u32) -> u32 {
    let rt = unsafe { &*RUNTIME.0.get() };
    rt.saved[rt.actual].check(psp, exc) as u32
}
#[no_mangle]
extern "C" fn ss_arch_switch(sp: usize, #[cfg(ss_mpu)] exc: u32) -> Restore {
    let rt = unsafe { &mut *RUNTIME.0.get() };
    #[cfg(ss_cycles)]
    let before = (profile::stamp(), rt.actual);
    rt.saved[rt.actual].sp = sp;
    #[cfg(ss_mpu)]
    {
        rt.saved[rt.actual].exception_return = exc;
    }
    #[cfg(ss_shell)]
    {
        let c = &mut rt.saved[rt.actual];
        c.peak = c.peak.max(c.high.saturating_sub(sp));
    }
    #[cfg(ss_cycle_budget)]
    rt.end_interval(quota::End::Switch);
    let next = rt.choose();
    #[cfg(ss_cycles)]
    profile::switched(before.0, before.1, rt.actual);
    #[cfg(ss_schedule_trace)]
    dispatch_trace::dispatched(rt.actual);
    #[cfg(ss_job_trace)]
    job_trace::dispatched(rt.actual, rt.core.now());
    next
}
#[no_mangle]
extern "C" fn ss_arch_svc(psp: usize, exc: u32) -> Restore {
    #[cfg(ss_cycle_budget)]
    let entry = quota::stamp();
    let rt = unsafe { &mut *RUNTIME.0.get() };
    if !rt.saved[rt.actual].check(psp, exc) {
        #[cfg(ss_mpu)]
        if rt.actual != IDLE {
            return rt.isolate(psp, exc, 0);
        }
        fatal(0x102);
    }
    #[cfg(any(
        ss_queue, ss_apps, ss_driver, ss_dynamic, ss_stream, ss_message, ss_waitset, ss_pool
    ))]
    {
        let alignment = (read(psp + 28) >> 9 & 1) as usize * 4;
        rt.saved[rt.actual].user_sp = psp + if exc & 16 == 0 { 104 } else { 32 } + alignment;
    }
    #[cfg(ss_shell)]
    {
        let c = &mut rt.saved[rt.actual];
        c.peak = c.peak.max(c.high.saturating_sub(psp));
    }
    let op = read(psp + 16);
    let arg = read(psp);
    #[cfg(ss_cycles)]
    let before = profile::stamp();
    #[cfg(ss_job_trace)]
    let sample = job_trace::begin();
    let r = rt.syscall(psp, op, arg, read(psp + 4));
    #[cfg(ss_job_trace)]
    job_trace::end(sample, rt.actual, rt.core.now(), op, r.is_ok());
    #[cfg(ss_cycles)]
    if r.is_ok() {
        profile::syscall(before, rt.actual, op, arg);
    }
    write(psp, r.unwrap_or_else(|e| e as u32));
    #[cfg(ss_cycle_budget)]
    rt.quota.svc(rt.actual, entry);
    0
}
#[no_mangle]
extern "C" fn ss_arch_tick(#[cfg(ss_direct_tick)] psp: usize, #[cfg(ss_direct_tick)] exc: u32) {
    #[cfg(ss_cycles)]
    let before = profile::tick_entry();
    #[cfg(ss_compact_stack)]
    check_exception_stack();
    #[cfg(ss_schedule_trace)]
    let sample = dispatch_trace::entry();
    let rt = unsafe { &mut *RUNTIME.0.get() };
    #[cfg(ss_cycle_budget)]
    let due = {
        rt.end_interval(quota::End::Tick);
        rt.periods_due()
    };
    #[cfg(ss_tickless)]
    let dt = {
        let step = rt.armed;
        if step > 1 {
            rt.armed = 1;
            write(SYSTICK + 4, TICK_CYCLES - 1);
            write(SYSTICK + 8, 0);
        }
        step
    };
    #[cfg(not(ss_tickless))]
    let dt = 1;
    #[cfg(ss_cycle_budget)]
    for _ in 0..due {
        #[cfg(ss_ports)]
        rt.apps.advance(dt);
        #[cfg(ss_service)]
        rt.service_tick(dt);
        rt.replenish();
        if rt.core.advance(dt).is_err() {
            fatal(0x103);
        }
        #[cfg(ss_dma)]
        rt.dma_tick();
        #[cfg(any(ss_sd_read, ss_media))]
        rt.storage_tick();
        #[cfg(ss_bus)]
        rt.bus_tick();
        #[cfg(ss_adc_step)]
        rt.adc_tick();
        #[cfg(ss_can_tx)]
        rt.can_tick();
        #[cfg(ss_lptim)]
        if rt.lptim_tick().is_err(){fatal(0x317);}
        #[cfg(ss_iflash)]
        rt.iflash_tick();
        #[cfg(ss_rtc)]
        rt.rtc_tick();
        #[cfg(ss_hw_watchdog)]
        driver::watchdog::supervise();
    }
    #[cfg(not(ss_cycle_budget))]
    {
        #[cfg(ss_ports)]
        rt.apps.advance(dt);
        #[cfg(ss_service)]
        rt.service_tick(dt);
        #[cfg(ss_time)]
        if rt
            .charge(
                dt,
                #[cfg(ss_schedule_trace)]
                sample,
            )
            .is_err()
        {
            fatal(0x522);
        }
        #[cfg(ss_direct_tick)]
        {
            let Ok(dispatch) = rt.core.advance_with_events(dt) else {
                fatal(0x103);
            };
            // Never clear a pending PendSV. Validate the entire context reserve
            // even on a plain exception return, just as a PendSV would do.
            if !dispatch && exc & 12 == 12 && rt.saved[rt.actual].check(psp, exc) {
                return;
            }
        }
        #[cfg(not(ss_direct_tick))]
        if rt.core.advance(dt).is_err() {
            fatal(0x103);
        }
        #[cfg(ss_dma)]
        rt.dma_tick();
        #[cfg(any(ss_sd_read, ss_media))]
        rt.storage_tick();
        #[cfg(ss_bus)]
        rt.bus_tick();
        #[cfg(ss_adc_step)]
        rt.adc_tick();
        #[cfg(ss_can_tx)]
        rt.can_tick();
        #[cfg(ss_lptim)]
        if rt.lptim_tick().is_err(){fatal(0x317);}
        #[cfg(ss_iflash)]
        rt.iflash_tick();
        #[cfg(ss_rtc)]
        rt.rtc_tick();
        #[cfg(ss_hw_watchdog)]
        driver::watchdog::supervise();
    }
    #[cfg(all(ss_cycles, ss_time))]
    if rt.time.exhausted.is_some() {
        profile::exhausted(rt.actual, before);
    }
    schedule();
    #[cfg(ss_cycles)]
    profile::tick_return(before);
}
#[cfg(not(any(ss_dma, ss_rx_irq,ss_exti,ss_bus_irq,ss_lptim)))]
#[no_mangle]
extern "C" fn ss_platform_irq(irq: u32) -> ! {
    fatal(0x200 + irq)
}
#[cfg(not(ss_mpu))]
#[no_mangle]
extern "C" fn ss_arch_fault(_psp: usize, _exc: u32, kind: u32) -> ! {
    fatal(0x300 + kind)
}
#[cfg(ss_simulation)]
#[no_mangle]
#[inline(never)]
extern "C" fn ss_arch_test_finish(code: u32) -> ! {
    // Local GDB observes r0 on entry. This endpoint has no host file,
    // command or memory transfer protocol. A missing observer halts here.
    unsafe {
        asm!("cpsid i", options(nomem, nostack));
    }
    loop {
        unsafe {
            asm!("wfi",in("r0") code,options(nomem, nostack));
        }
    }
}
#[panic_handler]
fn panic(_info: &core::panic::PanicInfo) -> ! {
    fatal(0x400)
}

#[inline(never)]
fn fatal(code: u32) -> ! {
    unsafe {
        asm!("cpsid i", options(nomem, nostack));
    }
    #[cfg(ss_simulation)]
    ss_arch_test_finish(code | 0x8000_0000);
    #[cfg(all(not(ss_simulation), not(any(ss_v6m, ss_v8base))))]
    let status = read(CFSR);
    #[cfg(all(not(ss_simulation), any(ss_v6m, ss_v8base)))]
    let status = 0u32;
    #[cfg(not(ss_simulation))]
    loop {
        unsafe {
            asm!("wfi",in("r0") code,in("r1") status,options(nomem,nostack));
        }
    }
}

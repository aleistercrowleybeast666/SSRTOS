//! Exclusive ownership of a dispatch interval. Only entry.S may enter these
//! paths. PRIMASK stays set until the state and any new deadline agree.
use super::*;
use ss_kernel::time::{
    meter::{elapsed, Meter},
    wall::Wall,
};
use ss_stm32::budget::{self, Clock};

#[cfg(ss_f407)]
const CLOCK: Clock = Clock::F407;
#[cfg(ss_g474)]
const CLOCK: Clock = Clock::G474;
#[cfg(ss_h743)]
const CLOCK: Clock = Clock::H743;
#[cfg(any(ss_v6m, ss_v7m, ss_v7em, ss_v8m))]
const CLOCK: Clock = super::RESET_COMPARE;

// A reset-only port has no native device table to check the peripheral
// binding against. Keep the actual selected timer/gate/IRQ in its ELF.
#[cfg(any(ss_v6m, ss_v7m, ss_v7em, ss_v8m))]
#[used]
#[export_name = "ss_table_COMPARE"]
#[link_section = ".ss.table.COMPARE"]
static COMPARE: [u32; 8] = CLOCK.binding();

#[derive(Clone, Copy)]
struct Statistics {
    irqs: u32,
    svc_peak: u32,
}

#[repr(u32)]
#[derive(Clone, Copy)]
pub(super) enum End {
    Switch = 1,
    Tick,
    Compare,
    Fault,
}

struct Interval {
    id: usize,
    start: u32,
    #[cfg(ss_budget_trace)]
    grant: u32,
}

pub(super) struct Quota {
    meter: Meter<THREAD_COUNT, APP_COUNT>,
    active: Option<Interval>,
    stats: [Statistics; APP_COUNT],
    wall: Wall,
}

impl Quota {
    pub(super) const fn new() -> Self {
        Self {
            meter: Meter::new(BUDGET_COUNTS),
            active: None,
            stats: [Statistics {
                irqs: 0,
                svc_peak: 0,
            }; APP_COUNT],
            wall: Wall::new(0),
        }
    }

    pub(super) fn epoch(&mut self) {
        self.wall = Wall::new(stamp());
    }

    pub(super) fn interrupt(&mut self, id: usize) {
        if id != IDLE {
            let app = &mut self.stats[THREADS[id].app as usize];
            app.irqs = app.irqs.saturating_add(1);
        }
    }

    pub(super) fn svc(&mut self, id: usize, start: u32) {
        if id != IDLE {
            let dt = stamp().wrapping_sub(start);
            let app = &mut self.stats[THREADS[id].app as usize];
            app.svc_peak = app.svc_peak.max(dt);
        }
    }
}

pub(super) fn init() {
    #[cfg(ss_clock_plan)]
    let ready = CLOCK.init_configured(&mut io::Io, &CLOCK_CHECKS);
    #[cfg(not(ss_clock_plan))]
    let ready = CLOCK.init(&mut io::Io);
    if ready.is_err() {
        fatal(0x530);
    }
    #[cfg(ss_budget_trace)]
    quota_trace::init();
}

pub(super) fn stamp() -> u32 {
    budget::now(&mut io::Io)
}

impl Runtime {
    /// Read the timestamp only after selecting a valid frame and programming
    /// its MPU. The restore tail and interrupt time until settlement are billed.
    pub(super) fn begin_interval(&mut self, id: usize) {
        if self.quota.active.is_some() {
            fatal(0x531);
        }
        if id != IDLE {
            let Ok(grant) = self.quota.meter.grant(&self.time.schedule, id) else {
                fatal(0x532);
            };
            if grant == 0 {
                fatal(0x533);
            }
            let start = budget::arm(&mut io::Io, grant);
            self.quota.active = Some(Interval {
                id,
                start,
                #[cfg(ss_budget_trace)]
                grant,
            });
        }
    }

    /// A tick, compare IRQ, fault or PendSV may win the race. Only the first
    /// owns the debit. All paths select again before any thread can return.
    pub(super) fn end_interval(&mut self, _reason: End) {
        let end = stamp();
        let Some(interval) = self.quota.active.take() else {
            return;
        };
        let (id, start) = (interval.id, interval.start);
        budget::disarm(&mut io::Io);
        if self.actual != id || self.time.exhausted.is_some() {
            fatal(0x534);
        }
        let Ok(dt) = elapsed(start, end) else {
            fatal(0x535)
        };
        let Ok(events) = self.quota.meter.charge(&mut self.time.schedule, id, dt) else {
            fatal(0x536);
        };
        #[cfg(ss_budget_trace)]
        self.record_interval(interval, end, _reason, events);
        if events.thread_exhausted || events.app_exhausted {
            self.time.exhausted = Some((id, events.app_exhausted));
        }
    }

    #[cfg(ss_budget_trace)]
    fn record_interval(
        &self,
        interval: Interval,
        end: u32,
        reason: End,
        e: ss_kernel::time::Events,
    ) {
        let id = interval.id;
        let app = THREADS[id].app;
        let flags = (id as u32)
            | (u32::from(app) << 8)
            | ((reason as u32) << 16)
            | (u32::from(e.thread_exhausted) << 24)
            | (u32::from(e.app_exhausted) << 25);
        let (Ok(job), Ok(total)) = (
            self.quota.meter.thread(id),
            self.quota.meter.app(app as usize),
        ) else {
            fatal(0x539)
        };
        quota_trace::record(
            [
                self.core.now(),
                flags,
                interval.start,
                end,
                interval.grant,
                job.partial,
                total.partial,
                total.counts as u32,
            ],
            &self.quota.wall,
        );
    }

    pub(super) fn periods_due(&mut self) -> u32 {
        #[cfg(ss_clock_plan)]
        let changed = !ss_stm32::clock::matches(&mut io::Io, &CLOCK_CHECKS);
        #[cfg(not(ss_clock_plan))]
        let changed = CLOCK.check(&mut io::Io).is_err();
        if changed {
            fatal(0x537);
        }
        let Ok(due) = self.quota.wall.due(stamp(), BUDGET_COUNTS) else {
            fatal(0x538);
        };
        due
    }

    pub(super) fn replenish(&mut self) {
        self.quota.meter.tick(&mut self.time.schedule);
    }

    pub(super) fn meter_call(&self, frame: usize, a: u32) -> Ss<u32> {
        let id = self.actual;
        let app = THREADS[id].app as usize;
        let thread = self.quota.meter.thread(id)?;
        let total = self.quota.meter.app(app)?;
        let stats = self.quota.stats[app];
        // No address, arbitrary ID or privileged hardware register is exported.
        let snapshot = [
            BUDGET_COUNTS,
            thread.counts as u32,
            (thread.counts >> 32) as u32,
            total.counts as u32,
            (total.counts >> 32) as u32,
            thread.partial,
            total.partial,
            thread.intervals,
            total.intervals,
            thread.peak_excess,
            total.peak_excess,
            stats.irqs,
            stats.svc_peak,
        ];
        self.check_words(frame, a, snapshot.len() as u32)?;
        for (i, word) in snapshot.into_iter().enumerate() {
            write(a as usize + i * 4, word);
        }
        Ok(0)
    }
}

#[no_mangle]
extern "C" fn ss_arch_budget() {
    #[cfg(ss_cycles)]
    let before = profile::stamp();
    let rt = unsafe { &mut *RUNTIME.0.get() };
    if rt.quota.active.is_none() {
        budget::disarm(&mut io::Io);
        return;
    }
    rt.end_interval(End::Compare);
    rt.quota.interrupt(rt.actual);
    #[cfg(ss_cycles)]
    if rt.time.exhausted.is_some() {
        profile::exhausted(rt.actual, before);
    }
    schedule();
}

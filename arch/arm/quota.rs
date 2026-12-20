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

#[derive(Clone, Copy)]
struct Statistics {
    irqs: u32,
    svc_peak: u32,
}

pub(super) struct Quota {
    meter: Meter<THREAD_COUNT, APP_COUNT>,
    active: Option<(usize, u32)>,
    stats: [Statistics; APP_COUNT],
    wall: Wall,
}

impl Quota {
    pub(super) const fn new() -> Self {
        Self {
            meter: Meter::new(TICK_CYCLES),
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
    if CLOCK.init(&mut io::Io).is_err() {
        fatal(0x530);
    }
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
            self.quota.active = Some((id, start));
        }
    }

    /// A tick, compare IRQ, fault or PendSV may win the race. Only the first
    /// owns the debit. All paths select again before any thread can return.
    pub(super) fn end_interval(&mut self) {
        let end = stamp();
        let Some((id, start)) = self.quota.active.take() else {
            return;
        };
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
        if events.thread_exhausted || events.app_exhausted {
            self.time.exhausted = Some((id, events.app_exhausted));
        }
    }

    pub(super) fn periods_due(&mut self) -> u32 {
        if CLOCK.check(&mut io::Io).is_err() {
            fatal(0x537);
        }
        let Ok(due) = self.quota.wall.due(stamp(), TICK_CYCLES) else {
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
            TICK_CYCLES,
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
    rt.end_interval();
    rt.quota.interrupt(rt.actual);
    #[cfg(ss_cycles)]
    if rt.time.exhausted.is_some() {
        profile::exhausted(rt.actual, before);
    }
    schedule();
}

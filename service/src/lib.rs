//! Fixed-capacity, callback-free system services. Application handlers run in
//! the owning thread. Time arguments use the supervisor's monotonic tick count.
#![no_std]
#![forbid(unsafe_code)]

mod command;
mod work;
pub use command::*;
pub use work::*;

use ss_core::{Ss, SsResult, Tick};

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Event {
    pub tick: Tick,
    pub source: u32,
    pub level: u32,
    pub code: u32,
    pub value: u32,
}

pub struct Journal<const N: usize> {
    events: [Event; N],
    next: usize,
    count: usize,
    pub overwritten: u32,
    pub level: u32,
}
impl<const N: usize> Journal<N> {
    pub const fn new(level: u32) -> Self {
        Self {
            events: [Event {
                tick: 0,
                source: 0,
                level: 0,
                code: 0,
                value: 0,
            }; N],
            next: 0,
            count: 0,
            overwritten: 0,
            level,
        }
    }
    pub fn push(&mut self, event: Event) -> Ss {
        if !(1..=5).contains(&event.level) {
            return Err(SsResult::Invalid);
        }
        if event.level > self.level {
            return Ok(());
        }
        if N == 0 {
            return Err(SsResult::Unsupported);
        }
        self.events[self.next] = event;
        self.next = (self.next + 1) % N;
        if self.count == N {
            self.overwritten = self.overwritten.saturating_add(1);
        } else {
            self.count += 1;
        }
        Ok(())
    }
    pub fn retained(&self) -> usize {
        self.count
    }
    pub fn get(&self, age: usize) -> Ss<Event> {
        if age >= self.count {
            return Err(SsResult::Empty);
        }
        Ok(self.events[(self.next + N - 1 - age) % N])
    }
}

#[derive(Clone, Copy, Debug)]
pub struct Parameter {
    pub owner: u8,
    pub minimum: u32,
    pub maximum: u32,
    value: u32,
}
impl Parameter {
    pub const fn new(owner: u8, minimum: u32, maximum: u32, value: u32) -> Self {
        Self {
            owner,
            minimum,
            maximum,
            value,
        }
    }
    pub fn get(&self, owner: u8) -> Ss<u32> {
        if self.owner != owner {
            return Err(SsResult::Denied);
        }
        Ok(self.value)
    }
    pub fn set(&mut self, owner: u8, value: u32) -> Ss {
        self.get(owner)?;
        if !(self.minimum..=self.maximum).contains(&value) {
            return Err(SsResult::Invalid);
        }
        self.value = value;
        Ok(())
    }
}

/// Software supervision. Once missed, an alarm stays latched until the
/// supervisor reinitializes the application. A late feed cannot hide a miss.
pub struct Watchdog<const N: usize> {
    monitored: u32,
    period: u32,
    remaining: [u32; N],
    pub alarm: u32,
}
impl<const N: usize> Watchdog<N> {
    pub const fn new(monitored: u32, period: u32) -> Self {
        Self {
            monitored,
            period,
            remaining: [period; N],
            alarm: 0,
        }
    }
    pub fn advance(&mut self, active: u32, dt: u32) -> u32 {
        let mut raised = 0;
        for (id, remaining) in self.remaining.iter_mut().take(32).enumerate() {
            let mask = 1u32 << id;
            if mask & active & self.monitored & !self.alarm != 0 {
                *remaining = remaining.saturating_sub(dt);
                if *remaining == 0 {
                    raised |= mask;
                }
            }
        }
        self.alarm |= raised;
        raised
    }
    /// Only monitored applications have a countdown. Reading never feeds it.
    pub fn remaining(&self, app: usize) -> Ss<Option<u32>> {
        if app >= N || app >= 32 {
            return Err(SsResult::Invalid);
        }
        Ok((self.monitored & (1 << app) != 0).then_some(self.remaining[app]))
    }
    pub fn feed(&mut self, app: usize) -> Ss {
        if app >= N || app >= 32 || self.monitored & (1 << app) == 0 {
            return Err(SsResult::Denied);
        }
        if self.alarm & (1 << app) != 0 {
            return Err(SsResult::Expired);
        }
        self.remaining[app] = self.period;
        Ok(())
    }
    pub fn reset(&mut self, app: usize) {
        if app < N && app < 32 {
            self.remaining[app] = self.period;
            self.alarm &= !(1 << app);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn supervision_and_log_views_do_not_hide_old_events() {
        let mut w = Watchdog::<2>::new(2, 10);
        assert_eq!(w.remaining(0), Ok(None));
        assert_eq!(w.remaining(2), Err(SsResult::Invalid));
        assert_eq!(w.remaining(32), Err(SsResult::Invalid));
        assert_eq!(w.advance(2, 6), 0);
        assert_eq!(w.remaining(1), Ok(Some(4)));
        assert_eq!(w.advance(1, 8), 0);
        assert_eq!(w.remaining(1), Ok(Some(4)));
        assert_eq!(w.advance(2, 4), 2);
        assert_eq!(w.remaining(1), Ok(Some(0)));
        assert_eq!(w.feed(1), Err(SsResult::Expired));
        w.reset(1);
        assert_eq!(w.remaining(1), Ok(Some(10)));

        let mut logs = Journal::<2>::new(2);
        for code in 1..=3 {
            logs.push(Event {
                code,
                level: 1,
                ..Event::default()
            })
            .unwrap();
            assert_eq!(logs.retained(), code.min(2) as usize);
        }
        assert_eq!(logs.overwritten, 1);
        assert_eq!(logs.get(1).unwrap().code, 2);
    }
    #[test]
    fn journal_loss_and_filter_are_distinct() {
        let mut log = Journal::<2>::new(2);
        for code in 1..=3 {
            log.push(Event {
                level: 2,
                code,
                ..Event::default()
            })
            .unwrap();
        }
        log.push(Event {
            level: 3,
            code: 99,
            ..Event::default()
        })
        .unwrap();
        assert_eq!(log.get(0).unwrap().code, 3);
        assert_eq!(log.get(1).unwrap().code, 2);
        assert_eq!(log.get(2), Err(SsResult::Empty));
        assert_eq!(log.overwritten, 1);
        assert_eq!(log.push(Event::default()), Err(SsResult::Invalid));
        assert_eq!(Journal::<0>::new(1).get(0), Err(SsResult::Empty));
    }
    #[test]
    fn suspension_freezes_watchdog_and_late_feed_is_visible() {
        let mut w = Watchdog::<3>::new(3, 10);
        assert_eq!(w.advance(1, 9), 0);
        assert_eq!(w.feed(2), Err(SsResult::Denied));
        assert_eq!(w.advance(3, 1), 1);
        assert_eq!(w.feed(0), Err(SsResult::Expired));
        assert_eq!(w.advance(3, 8), 0);
        w.feed(1).unwrap();
        w.reset(0);
        assert_eq!(w.alarm, 0);
        assert_eq!(w.advance(3, 100), 3);
        assert_eq!(w.advance(3, 100), 0);
    }
    #[test]
    fn bounded_parameters_do_not_leak() {
        let mut p = Parameter::new(2, 2, 5, 3);
        assert_eq!(p.get(3), Err(SsResult::Denied));
        assert_eq!(p.set(3, 2), Err(SsResult::Denied));
        assert_eq!(p.set(2, 6), Err(SsResult::Invalid));
        assert_eq!(p.get(2), Ok(3));
        p.set(2, 5).unwrap();
        assert_eq!(p.get(2), Ok(5));
    }
}

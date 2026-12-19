use ss_core::{reached, Ss, SsResult, Tick, MAX_INTERVAL};

/// Periodic expiry is anchored to the original release. No catch-up loop.
#[derive(Clone, Copy, Debug, Default)]
pub struct Timer {
    due: Tick,
    period: Tick,
    armed: bool,
}
impl Timer {
    pub fn arm(&mut self, now: Tick, delay: Tick, period: Tick) -> Ss {
        if delay > MAX_INTERVAL || period > MAX_INTERVAL {
            return Err(SsResult::Invalid);
        }
        self.due = now.wrapping_add(delay);
        self.period = period;
        self.armed = true;
        Ok(())
    }
    pub fn cancel(&mut self) {
        self.armed = false;
    }
    pub fn remaining(&self, now: Tick) -> Option<Tick> {
        self.armed.then(|| {
            if reached(now, self.due) {
                0
            } else {
                self.due.wrapping_sub(now)
            }
        })
    }
    pub fn poll(&mut self, now: Tick) -> u32 {
        if !self.armed || !reached(now, self.due) {
            return 0;
        }
        if self.period == 0 {
            self.armed = false;
            return 1;
        }
        let count = now.wrapping_sub(self.due) / self.period + 1;
        self.due = self.due.wrapping_add(count.wrapping_mul(self.period));
        count
    }
}

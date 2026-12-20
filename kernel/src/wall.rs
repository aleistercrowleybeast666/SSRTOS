//! Recover complete wall periods from an interrupt that may be coalesced.
//! A bounded loop in the port advances every intervening scheduler boundary.
//! Drop no ticks silently: outside this envelope the port must report failure.
use super::meter::elapsed;
use ss_core::{Ss, SsResult};

pub const MAX_CATCH_UP: u32 = 4;

pub struct Wall {
    reference: u32,
    early: bool,
    pub coalesced: u32,
    pub maximum_delay: u32,
}

impl Wall {
    pub const fn new(reference: u32) -> Self {
        Self {
            reference,
            early: false,
            coalesced: 0,
            maximum_delay: 0,
        }
    }

    /// The reference must be sampled before enabling the periodic interrupt.
    /// An IRQ already accounted for by a late predecessor can arrive once.
    pub fn due(&mut self, now: u32, period: u32) -> Ss<u32> {
        let delta = elapsed(self.reference, now)?;
        let ticks = delta.checked_div(period).ok_or(SsResult::Invalid)?;
        if ticks > MAX_CATCH_UP {
            return Err(SsResult::Overflow);
        }
        if ticks == 0 && self.early {
            return Err(SsResult::State);
        }
        self.early = ticks == 0;
        self.reference = self.reference.wrapping_add(ticks * period);
        self.coalesced = self.coalesced.saturating_add(ticks.saturating_sub(1));
        self.maximum_delay = self.maximum_delay.max(delta.saturating_sub(period));
        Ok(ticks)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn recovers_crossings_without_accumulating_interrupt_jitter() {
        let mut wall = Wall::new(u32::MAX - 99);
        assert_eq!(wall.due(8, 100), Ok(1));
        assert_eq!(wall.due(315, 100), Ok(3));
        assert_eq!(wall.due(321, 100), Ok(0));
        assert_eq!(wall.due(400, 100), Ok(1));
        assert_eq!(wall.coalesced, 2);
        assert_eq!(wall.maximum_delay, 215);
    }

    #[test]
    fn reports_stalled_counter_or_excessive_lag() {
        let mut wall = Wall::new(42);
        assert_eq!(wall.due(42, 0), Err(SsResult::Invalid));
        assert_eq!(wall.due(42, 10), Ok(0));
        assert_eq!(wall.due(42, 10), Err(SsResult::State));
        assert_eq!(wall.due(92, 10), Err(SsResult::Overflow));
        assert_eq!(wall.due(82, 10), Ok(MAX_CATCH_UP));
    }
}

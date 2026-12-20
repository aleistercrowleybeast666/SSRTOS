//! Private, fixed-size interval trace for opt-in measurements. This data is
//! never a scheduling input. It freezes after CAPACITY completed intervals.
pub const CAPACITY: usize = 512;
pub const HEADER_WORDS: usize = 24;
const MAGIC: u32 = 0x5353_4254; // SSBT
const METRICS: usize = 6;

#[repr(C)]
pub struct Log {
    header: [u32; HEADER_WORDS],
    rows: [[u32; 8]; CAPACITY],
}

impl Log {
    pub const ZERO: Self = Self {
        header: [0; HEADER_WORDS],
        rows: [[0; 8]; CAPACITY],
    };

    pub fn start(&mut self, unit: u32) {
        self.header[0] = MAGIC;
        self.header[1] = 1;
        self.header[2] = CAPACITY as u32;
        self.header[3] = unit;
    }

    pub fn collecting(&self) -> bool {
        self.header[4] < CAPACITY as u32
    }

    pub fn enter(&mut self, metric: u32, now: u32) {
        if self.collecting() && metric < METRICS as u32 {
            self.header[8] = metric + 1;
            self.header[9] = now;
        }
    }

    pub fn leave(&mut self, now: u32) {
        if !self.collecting() || self.header[8] == 0 {
            return;
        }
        let index = self.header[8] as usize * 2 + 8;
        let dt = now.wrapping_sub(self.header[9]);
        self.header[index] = self.header[index].saturating_add(1);
        self.header[index + 1] = self.header[index + 1].max(dt);
        self.header[8] = 0;
    }

    pub fn record(&mut self, row: [u32; 8], coalesced: u32, max_delay: u32) {
        let n = self.header[4] as usize;
        if let Some(slot) = self.rows.get_mut(n) {
            *slot = row;
            self.header[5] = coalesced;
            self.header[6] = max_delay;
            self.header[7] = row[3];
            if n == CAPACITY - 1 {
                // The final handler is still in flight and is not used as
                // a complete critical-section measurement.
                self.header[8] = 0;
                self.header[9] = 0;
                self.header[22] = !MAGIC;
                self.header[23] = CAPACITY as u32;
            }
            core::sync::atomic::compiler_fence(core::sync::atomic::Ordering::Release);
            self.header[4] += 1;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn frozen_prefix_and_wrapping_mask_measurement() {
        assert_eq!(
            core::mem::size_of::<Log>(),
            (HEADER_WORDS + 8 * CAPACITY) * 4
        );
        let mut log = Log::ZERO;
        log.start(32_000);
        log.enter(5, u32::MAX - 4);
        log.leave(4);
        log.enter(5, 10);
        log.leave(11);
        log.leave(90);
        assert_eq!(log.header[20..22], [2, 9]);
        for i in 0..CAPACITY {
            assert!(log.collecting());
            log.record([i as u32; 8], 2, 150);
        }
        let header = log.header;
        log.enter(1, 0);
        log.record([0; 8], 4, 4000);
        log.leave(8000);
        assert!(!log.collecting());
        assert_eq!(header, log.header);
        assert_eq!(log.header[22..], [!MAGIC, CAPACITY as u32]);
        assert_eq!(log.rows[CAPACITY - 1], [CAPACITY as u32 - 1; 8]);
    }
}

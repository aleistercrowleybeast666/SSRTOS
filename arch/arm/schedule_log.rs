//! Single-writer, bounded schedule trace. Rows belong to the tick that just
//! ended. Only the first following dispatch completes that row. An additional
//! tick while the row is still pending invalidates the capture.
use core::sync::atomic::{compiler_fence, Ordering};

pub const CAPACITY: usize = 1024;
pub const SIMULATED: u32 = 4;
pub const IDLE: u8 = 255;

#[repr(C)]
#[derive(Clone, Copy, Debug, Default, Eq, PartialEq)]
pub struct Row {
    pub tick: u32,
    pub interrupted: u8,
    pub charged: u8,
    pub next: u8,
    pub exhausted: u8,
    pub deadlines: u32,
    pub releases: u32,
    pub entry_cycles: u32,
    pub dispatch_cycles: u32,
    pub systick_value: u32,
}

const READY: u32 = 0;
const PENDING: u32 = 1;
const OVERLAP: u32 = 2;

/// Debugger ABI SSP1. Metadata, committed row count, writer state and
/// fixed-width little-endian records. Once full, the capture is immutable.
#[repr(C)]
pub struct Log {
    meta: [u32; 6],
    count: u32,
    state: u32,
    rows: [Row; CAPACITY],
}

impl Log {
    pub const ZERO: Self = Self {
        meta: [0; 6],
        count: 0,
        state: READY,
        rows: [Row {
            tick: 0,
            interrupted: 0,
            charged: 0,
            next: 0,
            exhausted: 0,
            deadlines: 0,
            releases: 0,
            entry_cycles: 0,
            dispatch_cycles: 0,
            systick_value: 0,
        }; CAPACITY],
    };

    pub fn start(&mut self, status: u32, hz: u32, tick_cycles: u32, threads: usize) {
        self.meta = [
            u32::from_le_bytes(*b"SSP1"),
            1,
            status,
            hz,
            tick_cycles,
            threads as u32,
        ];
    }

    pub fn counting(&self) -> bool {
        self.meta[2] == super::cycles::Status::Counting as u32
    }

    pub fn active(&self) -> bool {
        self.count < CAPACITY as u32 && self.state != OVERLAP
    }

    pub fn begin(&mut self, row: Row) {
        if !self.active() {
            return;
        }
        if self.state != READY {
            self.state = OVERLAP;
            return;
        }
        self.state = PENDING;
        self.rows[self.count as usize] = row;
    }

    pub fn dispatched(&mut self, next: u8, cycles: u32) {
        if self.state != PENDING {
            return;
        }
        let row = &mut self.rows[self.count as usize];
        row.next = next;
        row.dispatch_cycles = cycles;
        compiler_fence(Ordering::Release);
        self.count += 1;
        self.state = READY;
    }
}

const _: () = assert!(core::mem::size_of::<Log>() == 28704);

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn no_dispatch_without_a_tick_and_no_overwrite() {
        let mut log = Log::ZERO;
        log.start(SIMULATED, 16_000_000, 32000, 3);
        assert!(!log.counting());
        log.dispatched(5, 1);
        assert_eq!(log.count, 0);
        for t in 1..=CAPACITY as u32 {
            log.begin(Row {
                tick: t,
                charged: IDLE,
                entry_cycles: u32::MAX,
                ..Row::default()
            });
            assert_eq!(log.count, t - 1);
            log.dispatched(2, 14);
            log.dispatched(7, 15);
            assert_eq!(log.count, t);
        }
        assert!(!log.active());
        log.begin(Row::default());
        log.dispatched(1, 0);
        for (i, row) in log.rows.iter().enumerate() {
            assert_eq!(row.tick as usize, i + 1);
            assert_eq!(row.charged, IDLE);
            assert_eq!(row.next, 2);
            assert_eq!(row.dispatch_cycles.wrapping_sub(row.entry_cycles), 15);
        }
        assert_eq!(log.state, READY);
        assert_eq!(log.count as usize, CAPACITY);
    }

    #[test]
    fn a_second_tick_before_dispatch_marks_loss_and_preserves_the_last_complete_prefix() {
        let mut log = Log::ZERO;
        log.start(1, 64_000_000, 128000, 32);
        assert!(log.counting());
        log.begin(Row::default());
        log.dispatched(31, 9);
        log.begin(Row::default());
        log.begin(Row::default());
        log.dispatched(0, 3);
        log.begin(Row::default());
        assert_eq!(log.state, OVERLAP);
        assert_eq!(log.count, 1);
        assert!(!log.active());
        assert_eq!(log.rows[0].next, 31);
    }
}

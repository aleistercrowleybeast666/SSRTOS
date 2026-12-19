//! TIMG timer 0 shared by the C3 and S3 boards. Before starting, the
//! port enables its clock and routes the corresponding level interrupt.
use super::{fence, load, store};
const TIMER: u32 = (1 << 31) | (1 << 30) | (1 << 29) | (40 << 13) | (1 << 10) | (1 << 9);
const STEP: u32 = 1_000_000 / crate::HZ;
pub struct Clock;
impl Clock {
    pub fn start(cpu: usize) -> Self {
        let base = super::initialize(cpu);
        store(base, TIMER & !((1 << 31) | (1 << 10)));
        store(base + 0x18, 0);
        store(base + 0x1c, 0);
        store(base + 0x20, 1);
        store(base + 0x10, STEP);
        store(base + 0x14, 0);
        store(base + 0x7c, 1);
        store(base + 0x70, 1);
        store(base, TIMER);
        fence();
        Self
    }
    pub fn advance(&mut self, cpu: usize) -> bool {
        let base = super::timer(cpu);
        if load(base + 0x78) & 1 == 0 {
            return false;
        }
        store(base + 0x7c, 1);
        store(base, TIMER);
        fence();
        true
    }
}

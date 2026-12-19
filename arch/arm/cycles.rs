//! Optional, bounded diagnostic samples. The platform selects a known Cortex-M4/M7
//! profile. No application can program the counter or supply a memory address.
use crate::Registers;
use core::sync::atomic::{compiler_fence, Ordering};

const DEMCR: u32 = 0xe000_edfc;
const TRACE_ENABLE: u32 = 1 << 24;
const DWT_CTRL: u32 = 0xe000_1000;
pub const CYCCNT: u32 = DWT_CTRL + 4;
const NO_COUNTER: u32 = 1 << 25;
const ENABLE: u32 = 1;

#[repr(u32)]
#[derive(Copy, Clone, Eq, PartialEq, Debug)]
pub enum Status {
    Counting = 1,
    Missing = 2,
    Stopped = 3,
}

/// Do not reset a running counter or change a comparator. Restore the
/// original enable bits on failure, including for an unimplemented DWT.
pub fn start(io: &mut impl Registers) -> Status {
    let demcr = io.read(DEMCR);
    io.write(DEMCR, demcr | TRACE_ENABLE);
    io.fence();
    let control = io.read(DWT_CTRL);
    if control & NO_COUNTER != 0 || io.read(DEMCR) & TRACE_ENABLE == 0 {
        io.write(DEMCR, demcr);
        io.fence();
        return Status::Missing;
    }
    io.write(DWT_CTRL, control | ENABLE);
    io.fence();
    let base = io.read(CYCCNT);
    io.fence();
    if io.read(CYCCNT) != base && io.read(DWT_CTRL) & ENABLE != 0 {
        Status::Counting
    } else {
        io.write(DWT_CTRL, control);
        io.write(DEMCR, demcr);
        io.fence();
        Status::Stopped
    }
}

const CAPACITY: usize = 32;
#[repr(usize)]
#[derive(Copy, Clone)]
pub enum Metric {
    ThreadId,
    Notify,
    Semaphore,
    Mutex,
    Queue,
    State,
    Bus,
    Switch,
    Mpu,
    Wake,
    Restart,
    BudgetStop,
    TickDelay,
    TickBody,
}
const METRICS: usize = Metric::TickBody as usize + 1;

#[repr(C)]
#[derive(Copy, Clone)]
struct Series {
    count: u32,
    values: [u32; CAPACITY],
}
impl Series {
    const NEW: Self = Self {
        count: 0,
        values: [0; CAPACITY],
    };
}

/// Debugger ABI v1. A slot is written once. Its count is committed last.
/// A coherent capture requires a halted target, see tests/hardware/runner.py.
#[repr(C)]
pub struct Log {
    header: [u32; 6],
    series: [Series; METRICS],
}
impl Log {
    pub const ZERO: Self = Self {
        header: [0; 6],
        series: [Series::NEW; METRICS],
    };
    pub fn init(&mut self, status: Status, hz: u32) {
        self.header = [
            u32::from_le_bytes(*b"SSC1"),
            1,
            status as u32,
            hz,
            METRICS as u32,
            CAPACITY as u32,
        ];
    }
    pub fn record(&mut self, metric: Metric, first: u32, last: u32) {
        if self.header[2] != Status::Counting as u32 {
            return;
        }
        let row = &mut self.series[metric as usize];
        if let Some(slot) = row.values.get_mut(row.count as usize) {
            *slot = last.wrapping_sub(first);
            compiler_fence(Ordering::Release);
            row.count += 1;
        }
    }
}
const _: () = assert!(core::mem::size_of::<Log>() == 1872);

#[cfg(test)]
mod tests {
    use super::*;
    struct Model {
        demcr: u32,
        control: u32,
        value: u32,
        stuck: bool,
        enabled: bool,
    }

    impl Registers for Model {
        fn read(&mut self, address: u32) -> u32 {
            match address {
                DEMCR => self.demcr,
                DWT_CTRL => self.control,
                CYCCNT => {
                    if !self.stuck && self.control & ENABLE != 0 {
                        self.value = self.value.wrapping_add(1);
                    }
                    self.value
                }
                _ => panic!("unexpected read"),
            }
        }
        fn write(&mut self, address: u32, value: u32) {
            match address {
                DEMCR if self.enabled => self.demcr = value,
                DEMCR => {}
                DWT_CTRL => self.control = value,
                _ => panic!("unexpected write"),
            }
        }
        fn fence(&mut self) {}
        fn read_byte(&mut self, _: u32) -> u8 {
            unreachable!()
        }
        fn write_byte(&mut self, _: u32, _: u8) {
            unreachable!()
        }
    }

    fn model() -> Model {
        Model {
            demcr: 0x400,
            control: 0x4000_0000,
            value: 27,
            stuck: false,
            enabled: true,
        }
    }

    #[test]
    fn missing_disabled_or_stalled_does_not_leave_trace_enabled() {
        for (control, stuck, enabled, expected) in [
            (NO_COUNTER, false, true, Status::Missing),
            (0, false, false, Status::Missing),
            (0, true, true, Status::Stopped),
        ] {
            let mut io = Model {
                control,
                stuck,
                enabled,
                ..model()
            };
            assert_eq!(start(&mut io), expected);
            assert_eq!((io.demcr, io.control), (0x400, control));
        }
    }

    #[test]
    fn enable_counter_without_reset_and_record_bounded_wrapping_samples() {
        let mut io = model();
        let mut log = Log::ZERO;
        log.init(Status::Missing, 16_000_000);
        log.record(Metric::Wake, 1, 7);
        assert_eq!(log.series[Metric::Wake as usize].count, 0);
        let status = start(&mut io);
        assert_eq!(status, Status::Counting);
        assert_eq!(io.control, 0x4000_0001);
        assert_eq!(io.demcr, TRACE_ENABLE | 0x400);
        assert_eq!(io.value, 29);
        log.init(status, 16_000_000);
        log.record(Metric::Wake, u32::MAX - 7, 5);
        for i in 1..100 {
            log.record(Metric::Wake, 0, i);
        }
        let row = &log.series[Metric::Wake as usize];
        assert_eq!(row.count, 32);
        assert_eq!((row.values[0], row.values[31]), (13, 31));
        assert_eq!(log.series[Metric::Mpu as usize].count, 0);
    }
}

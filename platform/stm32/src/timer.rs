//! Paused, pinless PWM mode. Always count up using the platform's 1 MHz
//! prescaler. No interrupt, DMA, complementary output or main output enable.
use super::{ip, Registers};
use ss_core::{Ss, SsResult};
use ss_driver::TimerCommand;

const CR1: u32 = 0;
const DIER: u32 = 0x0c;
const SR: u32 = 0x10;
const EGR: u32 = 0x14;
const CCMR1: u32 = 0x18;
const CCER: u32 = 0x20;
const ARR: u32 = 0x2c;
const CCR1: u32 = 0x34;
const BDTR: u32 = 0x44;
const ARPE: u32 = 1 << 7;
const CEN: u32 = 1;
const UPDATE_SAMPLES: usize = if cfg!(feature = "guarded-control") {
    32
} else {
    2048
};
const MOE: u32 = 1 << 15;
const PWM1_PRELOAD: u32 = (6 << 4) | (1 << 3);

fn closed(io: &mut impl Registers, base: u32, advanced: bool) -> Ss {
    if io.read(base + CCER) != 0
        || io.read(base + DIER) != 0
        || (advanced && io.read(base + BDTR) & MOE != 0)
        || io.read(base + CCMR1) != PWM1_PRELOAD
    {
        return Err(SsResult::State);
    }
    Ok(())
}

/// A write to UG transfers PSC, ARR and CCR1. Wait for the transfer to
/// complete before clearing UIF so a software update cannot masquerade as
/// a measured wrap. The timer stays stopped on all error paths.
fn latch(io: &mut impl Registers, base: u32) -> Ss {
    io.write(base + SR, 0);
    io.write(base + EGR, 1);
    ip::wait_samples::<UPDATE_SAMPLES>(io, base + SR, 1, 1)?;
    io.write(base + SR, 0);
    io.fence();
    if io.read(base + SR) & 3 != 0 {
        return Err(SsResult::State);
    }
    Ok(())
}

fn set_period(io: &mut impl Registers, base: u32, period: u32) -> Ss {
    io.write(base + CR1, ARPE);
    io.write(base + ARR, period - 1);
    io.write(base + CCR1, 0);
    latch(io, base)
}

pub(super) fn initialize(io: &mut impl Registers, base: u32, limit: u32, advanced: bool) -> Ss {
    if !(2..=65535).contains(&limit) {
        return Err(SsResult::Invalid);
    }
    io.write(base + CR1, 0);
    io.write(base + DIER, 0);
    io.write(base + CCER, 0);
    if advanced {
        io.write(base + BDTR, 0);
    }
    io.write(base + CCMR1, PWM1_PRELOAD);
    closed(io, base, advanced)?;
    set_period(io, base, limit)
}

fn period(io: &mut impl Registers, base: u32, limit: u32) -> Ss<u32> {
    io.read(base + ARR)
        .checked_add(1)
        .filter(|p| (2..=limit).contains(p))
        .ok_or(SsResult::State)
}

pub(super) fn write_pulse(
    io: &mut impl Registers,
    base: u32,
    limit: u32,
    advanced: bool,
    pulse: u32,
) -> Ss<u32> {
    closed(io, base, advanced)?;
    if io.read(base + CR1) & CEN != 0 {
        return Err(SsResult::Busy);
    }
    if pulse > period(io, base, limit)? {
        return Err(SsResult::Invalid);
    }
    io.write(base + CCR1, pulse);
    latch(io, base)?;
    Ok(0)
}

pub(super) fn command(
    io: &mut impl Registers,
    base: u32,
    limit: u32,
    advanced: bool,
    op: TimerCommand,
) -> Ss<u32> {
    if !(2..=65535).contains(&limit) {
        return Err(SsResult::Invalid);
    }
    closed(io, base, advanced)?;
    let running = io.read(base + CR1) & CEN != 0;
    match op {
        TimerCommand::Configure(p) => {
            if !(2..=limit).contains(&p) {
                return Err(SsResult::Invalid);
            }
            if running {
                return Err(SsResult::Busy);
            }
            set_period(io, base, p)?;
        }
        TimerCommand::Reset => set_period(io, base, limit)?,
        TimerCommand::Run(start) if running != start => {
            if start {
                if io.read(base + CCR1) > period(io, base, limit)? {
                    return Err(SsResult::State);
                }
                latch(io, base)?;
            }
            io.write(base + CR1, ARPE | u32::from(start));
            io.fence();
        }
        TimerCommand::Run(_) => (),
        TimerCommand::Query(field) => {
            return match field {
                0 => period(io, base, limit),
                1 => Ok(io.read(base + CCR1)),
                2 => Ok(u32::from(running)),
                3 => Ok((io.read(base + SR) >> 1) & 1),
                4 => Ok(io.read(base + SR) & 1),
                _ => Err(SsResult::Invalid),
            }
        }
    }
    Ok(0)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::model::Model;

    const TIM: u32 = 0x4000_0000;
    fn updates(io: &mut Model, count: usize) {
        let reads = io.sequence.entry(TIM + SR).or_default();
        for _ in 0..count {
            reads.extend([0, 0, 1, 0]);
        }
    }

    #[test]
    fn bounded_internal_compare_no_pad_enable() {
        use TimerCommand::*;
        for advanced in [false, true] {
            let mut io = Model::default();
            let cmd = |io: &mut Model, op| command(io, TIM, 60000, advanced, op);
            updates(&mut io, 4);
            initialize(&mut io, TIM, 60000, advanced).unwrap();
            assert_eq!(cmd(&mut io, Query(0)), Ok(60000));
            assert_eq!(cmd(&mut io, Query(2)), Ok(0));
            let count = io.writes;
            for p in [0, 1, 60001, u32::MAX] {
                assert_eq!(cmd(&mut io, Configure(p)), Err(SsResult::Invalid));
            }
            assert_eq!(cmd(&mut io, Query(5)), Err(SsResult::Invalid));
            assert_eq!(io.writes, count);
            cmd(&mut io, Configure(1000)).unwrap();
            assert_eq!(cmd(&mut io, Query(0)), Ok(1000));
            let write = |io: &mut Model, pulse| write_pulse(io, TIM, 60000, advanced, pulse);
            assert_eq!(write(&mut io, 1001), Err(SsResult::Invalid));
            write(&mut io, 375).unwrap();
            assert_eq!(cmd(&mut io, Query(1)), Ok(375));
            cmd(&mut io, Run(true)).unwrap();
            let count = io.writes;
            cmd(&mut io, Run(true)).unwrap();
            assert_eq!(cmd(&mut io, Configure(2000)), Err(SsResult::Busy));
            assert_eq!(write(&mut io, 0), Err(SsResult::Busy));
            assert_eq!(io.writes, count);
            assert_eq!(cmd(&mut io, Query(2)), Ok(1));
            assert_eq!(cmd(&mut io, Query(3)), Ok(0));
            assert_eq!(cmd(&mut io, Query(4)), Ok(0));
            io.map.insert(TIM + SR, 3);
            assert_eq!(cmd(&mut io, Query(3)), Ok(1));
            assert_eq!(cmd(&mut io, Query(4)), Ok(1));
            cmd(&mut io, Run(false)).unwrap();
            assert_eq!(cmd(&mut io, Query(2)), Ok(0));
            updates(&mut io, 1);
            cmd(&mut io, Reset).unwrap();
            assert_eq!(cmd(&mut io, Query(0)), Ok(60000));
            assert_eq!(cmd(&mut io, Query(1)), Ok(0));
            assert_eq!(cmd(&mut io, Query(4)), Ok(0));
            for (addr, value) in &io.trace {
                if matches!(*addr - TIM, DIER | CCER | BDTR) {
                    assert_eq!(*value, 0);
                }
                assert!(advanced || *addr != TIM + BDTR);
            }
        }
    }

    #[test]
    fn last_allowed_update_is_accepted_but_late_update_stays_stopped() {
        for pending in [UPDATE_SAMPLES - 1, UPDATE_SAMPLES] {
            let mut io = Model::default();
            let queue = io.sequence.entry(TIM + SR).or_default();
            queue.extend(core::iter::repeat_n(0, pending));
            queue.push_back(1);
            let result = latch(&mut io, TIM);
            if pending == UPDATE_SAMPLES {
                assert_eq!(result, Err(SsResult::Timeout));
                assert_eq!(io.reads, UPDATE_SAMPLES);
                assert_eq!(io.sequence[&(TIM + SR)].len(), 1);
            } else {
                assert_eq!(result, Ok(()));
            }
            assert!(!io
                .trace
                .iter()
                .any(|&(addr, value)| addr == TIM && value & CEN != 0));
        }
    }

    #[test]
    fn bad_state_and_latch_failure_never_start() {
        let mut io = Model::default();
        assert_eq!(initialize(&mut io, TIM, 1, true), Err(SsResult::Invalid));
        assert_eq!(
            initialize(&mut io, TIM, 65536, true),
            Err(SsResult::Invalid)
        );
        assert_eq!(io.writes, 0);
        assert_eq!(initialize(&mut io, TIM, 2, true), Err(SsResult::Timeout));
        let start = |io: &mut Model| command(io, TIM, 2, true, TimerCommand::Run(true));
        assert_eq!(start(&mut io), Err(SsResult::Timeout));
        io.sequence.entry(TIM + SR).or_default().extend([1, 3]);
        assert_eq!(start(&mut io), Err(SsResult::State));
        assert_eq!(io.map[&(TIM + CR1)] & CEN, 0);
        for (offset, damage) in [
            (CCER, 1),
            (DIER, 2),
            (BDTR, MOE),
            (CCMR1, 0),
            (ARR, u32::MAX),
            (ARR, 2),
            (CCR1, 3),
        ] {
            let old = io.map.insert(TIM + offset, damage).unwrap();
            let n = io.writes;
            assert_eq!(start(&mut io), Err(SsResult::State));
            assert_eq!(io.writes, n);
            io.map.insert(TIM + offset, old);
        }
    }
}

//! ARMv7E-M Cortex-M7 L1 operations. Execute in privileged mode under a
//! single owner. Require a cold reset, no dirty cache inherited from a loader.
use crate::Registers;
use ss_core::{Ss, SsResult};

const CCR: u32 = 0xe000_ed14;
const CSSELR: u32 = 0xe000_ed84;
const CCSIDR: u32 = 0xe000_ed80;
const ICIALLU: u32 = 0xe000_ef50;
const DCISW: u32 = 0xe000_ef60;
const DCIMVAC: u32 = 0xe000_ef5c;
const DCCMVAC: u32 = 0xe000_ef68;
const DCCIMVAC: u32 = 0xe000_ef70;
const I_ENABLE: u32 = 1 << 17;
const D_ENABLE: u32 = 1 << 16;
pub const LINE: u32 = 32;

/// Invalidate every set and way before enabling a four-way M7 data cache.
/// Never invalidate an already active cache that could contain dirty data.
pub fn start(io: &mut impl Registers, instruction: bool, data: bool) -> Ss {
    let old = io.read(CCR);
    if old & (I_ENABLE | D_ENABLE) != 0 {
        return Err(SsResult::State);
    }
    let mut ctrl = old;
    if data {
        io.write(CSSELR, 0);
        io.fence();
        let info = io.read(CCSIDR);
        let ways = 1 + ((info >> 3) & 0x3ff);
        let sets = 1 + ((info >> 13) & 0x7fff);
        if info & 7 != 1 || ways != 4 || !sets.is_power_of_two() || !(16..=512).contains(&sets) {
            return Err(SsResult::Unsupported);
        }
        for way in 0..ways {
            for set in 0..sets {
                io.write(DCISW, (way << 30) | (set << 5));
            }
        }
        ctrl |= D_ENABLE;
    }
    if instruction {
        io.fence();
        io.write(ICIALLU, 0);
        ctrl |= I_ENABLE;
    }
    io.fence();
    io.write(CCR, ctrl);
    io.fence();
    if io.read(CCR) & (I_ENABLE | D_ENABLE) != ctrl & (I_ENABLE | D_ENABLE) {
        return Err(SsResult::Fault);
    }
    Ok(())
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Direction {
    ToDevice,
    FromDevice,
}

/// Span is the entire dedicated allocation, not merely the payload. The
/// platform validates bus reachability and the caller grants exclusive
/// ownership through completion. Cache line sharing is never rounded out.
#[must_use = "Complete after the channel has stopped, before any CPU re-use"]
pub struct Transfer {
    start: u32,
    span: u32,
    invalidate_after: bool,
}
fn maintain(io: &mut impl Registers, register: u32, base: u32, span: u32) {
    io.fence();
    for offset in (0..span).step_by(LINE as usize) {
        io.write(register, base + offset);
    }
    io.fence();
}
/// Retake up to three dedicated, clean lines after the peripheral is idle.
/// The caller must ensure private, aligned ownership, no concurrent DMA,
/// and clean each CPU update back to memory before releasing the lines.
pub fn refresh_clean_lines(io:&mut impl Registers, start:u32, span:u32)->Ss {
    if !start.is_multiple_of(LINE) || span==0 || !span.is_multiple_of(LINE)
        || span>3*LINE || start.checked_add(span).is_none(){
        return Err(SsResult::Invalid);
    }
    if io.read(CCR)&D_ENABLE!=0 {
        maintain(io, DCIMVAC, start,span);
    }else{
        io.fence();
    }
    Ok(())
}

impl Transfer {
    pub fn begin(io: &mut impl Registers, start: u32, span: u32, direction: Direction) -> Ss<Self> {
        if !start.is_multiple_of(LINE)
            || !span.is_multiple_of(LINE)
            || span == 0
            || span > 65536
            || start.checked_add(span).is_none()
        {
            return Err(SsResult::Invalid);
        }
        let receive = direction == Direction::FromDevice;
        let enabled = io.read(CCR) & D_ENABLE != 0;
        if enabled {
            maintain(io, if receive { DCCIMVAC } else { DCCMVAC }, start, span);
        } else {
            io.fence();
        }
        Ok(Self {
            start,
            span,
            invalidate_after: receive && enabled,
        })
    }
    /// Invalidate one receive line, retaining the lease. Caller checks
    /// the opposite half is active before and after copying or confirms
    /// the receive lane has stopped before reading a partial line.
    /// CPU writes are forbidden for the entire duration of circular reception.
    pub fn refresh_rx_half(&self, io: &mut impl Registers, second: bool) -> Ss {
        if self.span != 2 * LINE {
            return Err(SsResult::Invalid);
        }
        if self.invalidate_after {
            maintain(io, DCIMVAC, self.start + u32::from(second) * LINE, LINE);
        } else {
            io.fence();
        }
        Ok(())
    }
    pub fn complete(self, io: &mut impl Registers) {
        if self.invalidate_after {
            maintain(io, DCIMVAC, self.start, self.span);
        } else {
            io.fence();
        }
    }
}

#[cfg(test)]
mod tests {
    extern crate std;
    use super::*;
    use std::vec::Vec;
    #[derive(Default)]
    struct Mock {
        info: u32,
        ctrl: u32,
        trace: Vec<(u32, u32)>,
    }
    impl Registers for Mock {
        fn read(&mut self, a: u32) -> u32 {
            match a {
                CCR => self.ctrl,
                CCSIDR => self.info,
                _ => panic!("bad register"),
            }
        }
        fn write(&mut self, a: u32, v: u32) {
            if a == CCR {
                self.ctrl = v
            }
            self.trace.push((a, v))
        }
        fn read_byte(&mut self, _: u32) -> u8 {
            panic!("byte read")
        }
        fn write_byte(&mut self, _: u32, _: u8) {
            panic!("byte write")
        }
        fn fence(&mut self) {
            self.trace.push((0, 0))
        }
    }
    #[test]
    fn cold_start_geometry_and_state() {
        let mut io = Mock {
            info: (127 << 13) | (3 << 3) | 1,
            ctrl: 1 << 9,
            ..Mock::default()
        };
        start(&mut io, true, true).unwrap();
        let lines = io
            .trace
            .iter()
            .filter(|(a, _)| *a == DCISW)
            .collect::<Vec<_>>();
        assert_eq!(lines.len(), 512);
        assert_eq!(lines[511].1, (3 << 30) | (127 << 5));
        assert_eq!(io.ctrl, (1 << 9) | D_ENABLE | I_ENABLE);
        assert_eq!(start(&mut io, true, true), Err(SsResult::State));
        assert_eq!(
            start(&mut Mock::default(), false, true),
            Err(SsResult::Unsupported)
        );
        assert!(start(&mut Mock::default(), true, false).is_ok());
    }
    #[test]
    fn transmit_flush_receive_ownership_and_cache_off() {
        let mut io = Mock {
            ctrl: D_ENABLE,
            ..Mock::default()
        };
        let a = 0x24001000;
        let tx = Transfer::begin(&mut io, a, 64, Direction::ToDevice).unwrap();
        assert_eq!(
            &io.trace[..],
            &[(0, 0), (DCCMVAC, a), (DCCMVAC, a + 32), (0, 0)]
        );
        tx.complete(&mut io);
        io.trace.clear();
        let rx = Transfer::begin(&mut io, a, 32, Direction::FromDevice).unwrap();
        rx.complete(&mut io);
        assert_eq!(
            &io.trace[..],
            &[(0, 0), (DCCIMVAC, a), (0, 0), (0, 0), (DCIMVAC, a), (0, 0)]
        );
        io.trace.clear();
        io.ctrl = 0;
        Transfer::begin(&mut io, a, 64, Direction::FromDevice)
            .unwrap()
            .complete(&mut io);
        assert_eq!(&io.trace[..], &[(0, 0), (0, 0)]);
        for (addr, n) in [(a + 1, 32), (a, 0), (a, 33), (a, 65568), (0xffff_ffe0, 32)] {
            assert!(Transfer::begin(&mut io, addr, n, Direction::ToDevice).is_err());
        }
    }
}

//! One physical SDR SDRAM at a time, FMC default address mapping, no remap.
//! Planning is inert. Only an enabled FMC route links the target initializer.
//! See docs/PORTING.md for field interpretation and remaining PCB work.
use ss_core::{Ss, SsResult};

#[cfg(any(test, feature = "ip-fmc"))]
pub mod fmc;

#[derive(Clone, Copy, Debug)]
pub struct Geometry {
    pub bank: u8,
    pub width: u8,
    pub rows: u8,
    pub columns: u8,
    pub internal_banks: u8,
    pub cas: u8,
    pub divider: u8,
}
#[derive(Clone, Copy, Debug)]
pub struct Requirements {
    pub max_clock_hz: u32,
    pub refresh_window_us: u32,
    pub refresh_cycles: u16,
    pub startup_us: u32,
    pub tmrd_clocks: u8,
    pub txsr_ns: u32,
    pub tras_ns: u32,
    pub trc_ns: u32,
    pub trfc_ns: u32,
    pub twr_ns: u32,
    pub trp_ns: u32,
    pub trcd_ns: u32,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Plan {
    pub base: u32,
    pub bytes: u32,
    pub clock_floor_hz: u32,
    pub refresh_count: u32,
    pub cycles: [u32; 7],
    // Masked writes. Values zero in bits outside the corresponding mask.
    pub control: [(u32, u32); 2],
    pub timing: [(u32, u32); 2],
    pub commands: [u32; 4],
    pub startup_us: u32,
}
/// The board owns the clock tree, pins, FMCEN and command completion. Abort
/// on the first failure. No clocks, power or addresses are inferred here.
pub trait Controller {
    fn set_control(&mut self, bank: usize, mask: u32, value: u32) -> Ss;
    fn set_timing(&mut self, bank: usize, mask: u32, value: u32) -> Ss;
    fn enable(&mut self) -> Ss;
    fn command(&mut self, command: u32) -> Ss;
    fn wait_us(&mut self, delay: u32) -> Ss;
    fn refresh(&mut self, count: u32) -> Ss;
}

impl Geometry {
    pub fn plan(self, source_hz: u32, t: Requirements) -> Ss<Plan> {
        self.plan_range(source_hz, source_hz, t)
    }

    /// Shortest cycles govern setup, hold and write recovery. The longest
    /// cycles govern the maximum refresh interval under the same clock contract.
    pub fn plan_range(self, floor_hz: u32, source_hz: u32, t: Requirements) -> Ss<Plan> {
        if floor_hz == 0
            || floor_hz > source_hz
            || !(1..=2).contains(&self.bank)
            || !(11..=13).contains(&self.rows)
            || !(8..=11).contains(&self.columns)
            || !matches!(self.width, 8 | 16 | 32)
            || !matches!(self.internal_banks, 2 | 4)
            || !(1..=3).contains(&self.cas)
            || !matches!(self.divider, 2 | 3)
            || !matches!(t.refresh_cycles, 2048 | 4096 | 8192)
            || u32::from(t.refresh_cycles) < 1u32 << self.rows
            || !(2..=16).contains(&t.tmrd_clocks)
            || source_hz == 0
            || source_hz.div_ceil(u32::from(self.divider)) > t.max_clock_hz
            || !(100..=1_000_000).contains(&t.startup_us)
        {
            return Err(SsResult::Invalid);
        }
        let bytes = (1u32 << (self.rows + self.columns))
            * u32::from(self.internal_banks)
            * u32::from(self.width / 8);
        let src = u64::from(source_hz);
        let div = u64::from(self.divider);
        // Minima must round up, refresh maxima must round down. Keep the
        // fractional clock until after rounding, especially for /3.
        let ticks = |ns: u32| -> Ss<u32> {
            let n = (u64::from(ns) * src).div_ceil(div * 1_000_000_000);
            if !(1..=16).contains(&n) {
                return Err(SsResult::Invalid);
            }
            Ok(n as u32)
        };
        let interval = u64::from(t.refresh_window_us) * u64::from(floor_hz)
            / (div * u64::from(t.refresh_cycles) * 1_000_000);
        let refresh = interval.checked_sub(20).ok_or(SsResult::Invalid)?;
        let ras = ticks(t.tras_ns)?;
        let rp = ticks(t.trp_ns)?;
        let rcd = ticks(t.trcd_ns)?;
        let rc = ticks(t.trc_ns)?.max(ticks(t.trfc_ns)?).max(ras + rp);
        let wr = ticks(t.twr_ns)?
            .max(ras.saturating_sub(rcd))
            .max(rc.saturating_sub(rcd + rp));
        let cycles = [
            u32::from(t.tmrd_clocks),
            ticks(t.txsr_ns)?.max(rc),
            ras,
            rc,
            wr,
            rp,
            rcd,
        ];
        if rc > 16
            || !(41..=8191).contains(&refresh)
            || refresh == u64::from(wr + rp + rc + rcd + 4)
        {
            return Err(SsResult::Invalid);
        }
        let mut timing = 0;
        for (index, n) in cycles.iter().enumerate() {
            timing |= (n - 1) << (4 * index);
        }
        // Burst length 1, sequential, programmed CAS, single write burst.
        let mode = (u32::from(self.cas) << 4) | (1 << 9);
        let control = u32::from(self.columns - 8)
            | u32::from(self.rows - 11) << 2
            | (u32::from(self.width).trailing_zeros() - 3) << 4
            | u32::from(self.internal_banks == 4) << 6
            | u32::from(self.cas) << 7
            | u32::from(self.divider) << 10;
        let target = if self.bank == 1 { 1 << 4 } else { 1 << 3 };
        // SDCLK, RBURST, RPIPE and TRC, TRP live in bank 1 for both banks.
        let split = |bits: u32, all: u32, common: u32| {
            if self.bank == 1 {
                [(all, bits), (0, 0)]
            } else {
                [(common, bits & common), (all & !common, bits & !common)]
            }
        };
        Ok(Plan {
            base: if self.bank == 1 {
                0xc000_0000
            } else {
                0xd000_0000
            },
            bytes,
            clock_floor_hz: floor_hz / u32::from(self.divider),
            refresh_count: refresh as u32,
            cycles,
            control: split(control, 0x7fff, 0x7c00),
            timing: split(timing, 0x0fff_ffff, 0x00f0_f000),
            commands: [
                target | 1,
                target | 2,
                target | 3 | (7 << 5),
                target | 4 | (mode << 9),
            ],
            startup_us: t.startup_us,
        })
    }

    pub fn initialize(self, source_hz: u32, t: Requirements, io: &mut impl Controller) -> Ss<Plan> {
        let plan = self.plan(source_hz, t)?;
        plan.start(io)?;
        Ok(plan)
    }
}

impl Plan {
    /// All fields needed at startup, in the same order checked in the ELF.
    pub fn words(&self, cycles_per_us: u32, command_wait: u32, selector: u32) -> [u32; 19] {
        let [(cm1, c1), (cm2, c2)] = self.control;
        let [(tm1, t1), (tm2, t2)] = self.timing;
        [
            self.base,
            self.bytes,
            self.refresh_count,
            cycles_per_us,
            command_wait,
            selector,
            self.startup_us,
            cm1,
            c1,
            cm2,
            c2,
            tm1,
            t1,
            tm2,
            t2,
            self.commands[0],
            self.commands[1],
            self.commands[2],
            self.commands[3],
        ]
    }

    pub fn start(&self, io: &mut impl Controller) -> Ss {
        apply(
            io,
            self.control,
            self.timing,
            self.commands,
            self.startup_us,
            self.refresh_count,
        )
    }
}

fn apply(
    io: &mut impl Controller,
    control: [(u32, u32); 2],
    timing: [(u32, u32); 2],
    commands: [u32; 4],
    delay: u32,
    refresh: u32,
) -> Ss {
    for (bank, (mask, value)) in control.into_iter().enumerate() {
        if mask != 0 {
            io.set_control(bank + 1, mask, value)?;
        }
    }
    for (bank, (mask, value)) in timing.into_iter().enumerate() {
        if mask != 0 {
            io.set_timing(bank + 1, mask, value)?;
        }
    }
    io.enable()?;
    io.command(commands[0])?;
    io.wait_us(delay)?;
    for &command in &commands[1..] {
        io.command(command)?;
    }
    io.refresh(refresh)
}

#[cfg(test)]
mod tests {
    use super::*;
    pub(super) const G: Geometry = Geometry {
        bank: 1,
        width: 16,
        rows: 12,
        columns: 8,
        internal_banks: 4,
        cas: 2,
        divider: 2,
    };
    pub(super) const T: Requirements = Requirements {
        max_clock_hz: 32_000_000,
        refresh_window_us: 64_000,
        refresh_cycles: 4096,
        startup_us: 200,
        tmrd_clocks: 2,
        txsr_ns: 71,
        tras_ns: 45,
        trc_ns: 64,
        trfc_ns: 66,
        twr_ns: 14,
        trp_ns: 20,
        trcd_ns: 20,
    };
    const CLOCK: u32 = 64_000_000;
    #[test]
    fn default_mapping_and_two_banks() {
        let p = G.plan(CLOCK, T).unwrap();
        assert_eq!(
            (p.base, p.bytes, p.refresh_count),
            (0xc0000000, 8 * 1024 * 1024, 480)
        );
        assert_eq!(p.cycles, [2, 3, 2, 3, 1, 1, 1]);
        assert_eq!(p.control[0], (0x7fff, 0x954));
        assert_eq!(p.timing[0], (0xfffffff, 0x2121));
        assert_eq!(p.commands, [0x11, 0x12, 0xf3, 0x44014]);
        let p = Geometry {
            bank: 2,
            divider: 3,
            ..G
        }
        .plan(CLOCK, T)
        .unwrap();
        assert_eq!(
            (p.base, p.clock_floor_hz, p.refresh_count),
            (0xd0000000, 21_333_333, 313)
        );
        assert_eq!(p.control, [(0x7c00, 0xc00), (0x3ff, 0x154)]);
        assert_eq!(p.timing, [(0x00f0_f000, 0x1000), (0x0f0f_0fff, 0x11)]);
        assert_eq!(p.commands, [9, 10, 0xeb, 0x4400c]);
    }
    #[test]
    fn timing_and_refresh_boundaries() {
        assert!(G.plan(CLOCK + 1, T).is_err());
        for bad in [
            Requirements {
                refresh_window_us: 8,
                ..T
            },
            Requirements {
                refresh_window_us: u32::MAX,
                ..T
            },
            Requirements {
                refresh_cycles: 2048,
                ..T
            },
            Requirements { trc_ns: 501, ..T },
            Requirements { trfc_ns: 0, ..T },
            Requirements { tras_ns: 500, ..T },
            Requirements {
                startup_us: 99,
                ..T
            },
            Requirements {
                tmrd_clocks: 1,
                ..T
            },
        ] {
            assert!(G.plan(CLOCK, bad).is_err());
        }
        for g in [
            Geometry { divider: 0, ..G },
            Geometry { rows: 32, ..G },
            Geometry { width: 7, ..G },
        ] {
            assert!(g.plan(CLOCK, T).is_err());
        }
        let t = Requirements {
            trc_ns: 450,
            trcd_ns: 200,
            trp_ns: 200,
            twr_ns: 200,
            ..T
        };
        let p = G.plan(CLOCK, t).unwrap();
        assert_eq!(p.cycles, [2, 15, 2, 15, 7, 7, 7]);
        // Choose 8 clocks for tWR. The forbidden (8+7+15+7+4) equals 41.
        let t = Requirements {
            twr_ns: 250,
            refresh_window_us: 61 * 128,
            ..t
        };
        assert!(G.plan(CLOCK, t).is_err());
        let p = G
            .plan(
                CLOCK,
                Requirements {
                    refresh_window_us: 62 * 128,
                    ..t
                },
            )
            .unwrap();
        assert_eq!(p.refresh_count, 42);
        let p = G.plan(CLOCK, Requirements { trc_ns: 250, ..T }).unwrap();
        assert_eq!(p.cycles[4], 6); // controller constraint exceeds chip minimum
    }
    #[derive(Default)]
    struct Fake {
        step: usize,
        fail: usize,
        commands: [u32; 4],
    }
    impl Fake {
        fn next(&mut self, n: usize) -> Ss {
            assert_eq!(self.step, n);
            self.step += 1;
            if self.step == self.fail {
                Err(SsResult::Timeout)
            } else {
                Ok(())
            }
        }
    }
    impl Controller for Fake {
        fn set_control(&mut self, b: usize, _: u32, _: u32) -> Ss {
            assert_eq!(b, 1);
            self.next(0)
        }
        fn set_timing(&mut self, b: usize, _: u32, _: u32) -> Ss {
            assert_eq!(b, 1);
            self.next(1)
        }
        fn enable(&mut self) -> Ss {
            self.next(2)
        }
        fn command(&mut self, c: u32) -> Ss {
            let n = (c & 7) as usize;
            self.commands[n - 1] = c;
            self.next(if n == 1 { 3 } else { n + 3 })
        }
        fn wait_us(&mut self, us: u32) -> Ss {
            assert_eq!(us, 200);
            self.next(4)
        }
        fn refresh(&mut self, v: u32) -> Ss {
            assert_eq!(v, 480);
            self.next(8)
        }
    }
    #[test]
    fn failure_stops_the_sequence_at_every_step() {
        let mut f = Fake::default();
        let p = G.initialize(CLOCK, T, &mut f).unwrap();
        assert_eq!(f.commands, p.commands);
        assert_eq!(f.step, 9);
        for fail in 1..=9 {
            let mut f = Fake {
                fail,
                ..Default::default()
            };
            assert_eq!(G.initialize(CLOCK, T, &mut f), Err(SsResult::Timeout));
            assert_eq!(f.step, fail);
        }
        let mut untouched = Fake::default();
        assert!(G.initialize(0, T, &mut untouched).is_err());
        assert_eq!(untouched.step, 0);
    }
}

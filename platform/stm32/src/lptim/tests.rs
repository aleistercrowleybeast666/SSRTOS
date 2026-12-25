//! Synthetic RCC/NVIC and LPTIM request/release tests. Not elapsed time.
extern crate std;
use super::*;
use crate::silicon::{g071, g474, h743};
use std::{collections::BTreeMap, vec::Vec};
const A: Owner = (2, 5);
const B: Owner = (3, 1);
fn route(id: u8) -> Route {
    let hw = match id {
        1 => g474::LPTIM1,
        2 => h743::LPTIM1,
        3 => h743::LPTIM2,
        4 => h743::LPTIM3,
        5 => h743::LPTIM4,
        6 => h743::LPTIM5,
        7 => g071::LPTIM1,
        _ => g071::LPTIM2,
    };
    let gate = match id {
        1 => 0x40021078,
        2 => 0x58024510,
        3..=6 => 0x5802451c,
        _ => 0x4002104c,
    };
    Route {
        hw,
        words: [32768, 8, gate, 5, 32, 1],
    }
}
#[derive(Default)]
struct Mock {
    regs: BTreeMap<u32, u32>,
    log: Vec<(u32, u32)>,
    failed: Option<u32>,
    moving: Option<u32>,
    ticks: u32,
}
impl Mock {
    fn set(&mut self, a: u32, v: u32) {
        self.regs.insert(a, v);
    }
    fn event(&mut self, r: &Route, bits: u32) {
        self.set(r.hw.base, bits)
    }
    fn cell(&self, a: u32) -> u32 {
        self.regs.get(&a).copied().unwrap_or(0)
    }
    fn parked(&self, r: &Route) {
        let m = 1 << r.hw.bit;
        assert_eq!(self.cell(r.hw.enable) & m, 0);
        assert_eq!(self.cell(r.words[2]) & m, 0);
        let irq = r.hw.irq as u32;
        assert_eq!(
            self.cell(0xe000e100 + 4 * (irq / 32)) & (1 << (irq % 32)),
            0
        );
        assert_eq!(self.cell(r.hw.base + CR), 0);
        assert_eq!(self.cell(r.hw.base + IER), 0);
    }
}
impl Registers for Mock {
    fn read(&mut self, a: u32) -> u32 {
        if self.moving == Some(a) {
            self.ticks += 1;
            return self.ticks;
        }
        self.cell(a)
    }
    fn write(&mut self, a: u32, v: u32) {
        self.log.push((a, v));
        if self.failed == Some(a) {
            return;
        }
        if (0xe000e100..0xe000e180).contains(&a) {
            self.set(a, self.cell(a) | v);
            return;
        }
        if (0xe000e180..0xe000e200).contains(&a) {
            self.set(a - 128, self.cell(a - 128) & !v);
            return;
        }
        for i in 1..=8 {
            let hw = route(i).hw;
            let b = hw.base;
            if a == hw.reset && v & (1 << hw.bit) != 0 {
                for off in [ISR, IER, CFGR, CR, ARR, CNT] {
                    self.set(b + off, 0)
                }
            }
            if a == b + CR {
                assert_ne!(v & 1, 0, "disabled CR instead of dedicated reset");
            }
            if a == b + ICR {
                assert_eq!(v & !self.cell(b + IER), 0, "cleared a disabled source");
                self.set(b, self.cell(b) & !v);
            }
        }
        self.set(a, v)
    }
    fn read_byte(&mut self, _: u32) -> u8 {
        panic!()
    }
    fn write_byte(&mut self, _: u32, _: u8) {
        panic!()
    }
    fn fence(&mut self) {}
}

#[test]
fn eight_routes_and_isolated_sleep_gates() {
    let mut io = Mock::default();
    for id in 1..=8 {
        let r = route(id);
        let mut a = Alarm::new();
        let b = r.hw.base;
        let other = 1 << 5;
        io.set(r.words[2], other);
        io.set(r.hw.enable, other);
        r.init(&mut io).unwrap();
        io.parked(&r);
        a.start(&mut io, &r, A, 0, [0, NOTIFY, 50]).unwrap();
        assert_eq!(io.cell(r.words[2]), other | (1 << r.hw.bit));
        assert_eq!(io.cell(b + ARR), 31);
        assert_eq!(io.cell(b + CFGR), 3 << 9);
        assert_eq!(io.cell(b + CR), 1);
        assert_eq!(a.sample(&mut io, &r, B), Err(SsResult::Denied));
        assert_eq!(a.start(&mut io, &r, B, 1, [0, 0, 10]), Err(SsResult::Busy));
        assert_eq!(a.interrupt(&mut io, &r, 2), None);
        io.event(&r, LOADED | 1);
        assert_eq!(a.interrupt(&mut io, &r, 3), None);
        assert_eq!(io.cell(b), 1);
        assert_eq!(io.cell(b + CR), 3);
        assert_eq!(a.take(A), Err(SsResult::WouldBlock));
        io.event(&r, MATCH);
        assert_eq!(a.interrupt(&mut io, &r, 4), Some(A.1));
        io.parked(&r);
        assert_eq!(a.take(B), Err(SsResult::Stale));
        assert_eq!(a.take(A), Ok(1));
        assert_eq!(a.take(A), Err(SsResult::Stale));
        assert_eq!(io.cell(r.words[2]), other);
        assert_eq!(io.cell(r.hw.enable), other);
    }
}
#[test]
fn periodic_accumulation_cancel_and_stale_irq() {
    let mut io = Mock::default();
    let mut a = Alarm::new();
    let r = route(3);
    a.start(&mut io, &r, A, 10, [65536, PERIODIC, 10]).unwrap();
    assert_eq!(io.cell(r.hw.base + ARR), 65535);
    io.event(&r, LOADED);
    assert_eq!(a.interrupt(&mut io, &r, 11), None);
    assert_eq!(io.cell(r.hw.base + CR), 5);
    for _ in 0..5 {
        io.event(&r, MATCH);
        assert_eq!(a.interrupt(&mut io, &r, 12), None);
    }
    a.revoke(&mut io, &r, B.0, None).unwrap();
    assert_eq!(a.take(A), Ok(5));
    a.events = u32::MAX;
    io.event(&r, MATCH);
    assert_eq!(a.interrupt(&mut io, &r, 13), None);
    assert_eq!(a.take(A), Ok(u32::MAX));
    io.event(&r, MATCH);
    a.revoke(&mut io, &r, A.0, None).unwrap();
    io.parked(&r);
    assert_eq!(a.interrupt(&mut io, &r, 14), None);
    a.start(&mut io, &r, B, 14, [10, 0, 2]).unwrap();
    assert_eq!(a.interrupt(&mut io, &r, 14), None);
    assert_eq!(a.take(B), Err(SsResult::WouldBlock));
}
#[test]
fn timeout_wrap_beats_simultaneous_event() {
    let r = route(1);
    let mut io = Mock::default();
    for flag in [LOADED, MATCH] {
        let mut a = Alarm::new();
        a.start(&mut io, &r, A, u32::MAX - 1, [2, NOTIFY, 4])
            .unwrap();
        if flag == MATCH {
            io.event(&r, LOADED);
            a.interrupt(&mut io, &r, u32::MAX);
        }
        assert_eq!(a.expire(&mut io, &r, 1), None);
        io.event(&r, flag);
        assert_eq!(a.interrupt(&mut io, &r, 2), Some(A.1));
        assert_eq!(a.expire(&mut io, &r, 2), None);
        assert_eq!(a.take(A), Err(SsResult::Timeout));
        io.parked(&r);
    }
}
#[test]
fn bounds_and_active_counter_sampling() {
    let mut r = route(1);
    let mut a = Alarm::new();
    let mut io = Mock::default();
    for args in [
        [1, 0, 3],
        [65537, 0, 3],
        [4, 1, 2],
        [30, 4, 3],
        [10, 0, 0],
        [5, 0, 1 << 31],
    ] {
        assert_eq!(a.start(&mut io, &r, A, 9, args), Err(SsResult::Invalid))
    }
    r.words[5] = 0;
    assert_eq!(
        a.start(&mut io, &r, A, 9, [5, 2, 3]),
        Err(SsResult::Unsupported)
    );
    assert!(io.log.is_empty());
    a.start(&mut io, &r, A, 9, [5, 1, 7]).unwrap();
    io.event(&r, LOADED);
    a.interrupt(&mut io, &r, 10);
    io.moving = Some(r.hw.base + CNT);
    assert_eq!(a.sample(&mut io, &r, A), Err(SsResult::WouldBlock));
    assert_eq!(io.ticks, 4);
    io.moving = None;
    io.set(r.hw.base + CNT, 2);
    assert_eq!(
        a.sample(&mut io, &r, A).unwrap(),
        [32768, 8, 5, 32, RUNNING, 5, 2, 0]
    );
    a.revoke(&mut io, &r, A.0, Some(A.1)).unwrap();
    assert_eq!(
        a.start(&mut io, &r, A, 9, [5, 0, 7]),
        Err(SsResult::WouldBlock)
    );
}
#[test]
fn bad_nvic_mask_still_quiesces_the_source() {
    let r = route(2);
    let mut io = Mock::default();
    let mut a = Alarm::new();
    a.start(&mut io, &r, A, 3, [5, 0, 50]).unwrap();
    io.failed = Some(0xe000_e180 + 4 * (r.hw.irq as u32 / 32));
    io.event(&r, LOADED);
    assert_eq!(a.revoke(&mut io, &r, A.0, None), Err(SsResult::Io));
    assert_eq!(io.cell(r.hw.base + IER), 0);
    assert_eq!(a.start(&mut io, &r, A, 4, [6, 0, 50]), Err(SsResult::Fault));
}
#[test]
fn isolated_reset_failure_and_shared_bus() {
    let (p, q) = (route(4), route(5));
    let (mut a, mut b) = (Alarm::new(), Alarm::new());
    let mut io = Mock::default();
    a.start(&mut io, &p, A, 1, [0, 0, 5]).unwrap();
    b.start(&mut io, &q, B, 1, [0, 0, 5]).unwrap();
    io.failed = Some(p.hw.reset);
    assert_eq!(a.revoke(&mut io, &p, A.0, None), Err(SsResult::Io));
    assert_eq!(a.start(&mut io, &p, B, 2, [0, 0, 5]), Err(SsResult::Fault));
    io.failed = None;
    io.event(&q, LOADED);
    b.interrupt(&mut io, &q, 2);
    io.event(&q, MATCH);
    b.interrupt(&mut io, &q, 3);
    assert_eq!(b.take(B), Ok(1));
    assert_eq!(io.cell(p.hw.enable) & (1 << p.hw.bit), 1 << p.hw.bit);
    assert_eq!(io.cell(p.hw.base + CR), 1);
    io.parked(&q);
}

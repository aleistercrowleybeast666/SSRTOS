use super::*;
use crate::{native::SPI_TARGET, silicon::*};
use ss_driver::bus::EventPort;
const SELECT: u32 = 1 << 4;
fn target(hw: Instance, irq: bool) -> Route {
    let pad = if hw == f103::SPI1 {
        f103::GPIOA + 8
    } else if hw == f407::SPI1 {
        f407::GPIOA + 16
    } else if hw == g474::SPI1 {
        g474::GPIOA + 16
    } else if hw == h743::SPI1 {
        h743::GPIOA + 16
    } else {
        c031::GPIOA + 16
    };
    let (a, c) = match hw.ip {
        Ip::Spi3 => (7 << 16 | 7, 0),
        Ip::Spi2 => (0, 7 << 8 | 1 << 12),
        _ => (0, 0),
    };
    Route {
        hw,
        words: [
            16_000_000,
            a,
            c,
            0,
            pad,
            8 | SPI_TARGET | 4 << 8 | u32::from(irq) << 31,
        ],
    }
}
fn bounds(hw: Instance) -> (u32, u32, u32) {
    let b = hw.base;
    if hw.ip == Ip::Spi3 {
        (b + 20, b + 32, b + 48)
    } else {
        (b + 8, b + 12, b + 12)
    }
}
#[test]
fn spi_target_accepts_exact_length_on_release_without_clocking_or_driving_nss() {
    for hw in [
        f103::SPI1,
        f407::SPI1,
        g474::SPI1,
        h743::SPI1,
        c031::SPI1,
        c071::SPI1,
        g071::SPI1,
    ] {
        for irq in [false, true] {
            let p = target(hw, irq);
            let (sr, tx, rx) = bounds(hw);
            let v3 = hw.ip == Ip::Spi3;
            let mut c = routed(core::slice::from_ref(&p));
            nvic(&mut c.io);
            c.io.map.insert(sr, SPI_TXE);
            assert_eq!(c.start(op(0, 2), &[17, 23]), Err(SsResult::Busy));
            assert!(!c.armed());
            c.io.map.insert(p.words[4], SELECT);
            c.start(op(0, 2), &[17, 23]).unwrap();
            assert_eq!(c.io.map[&tx], 17);
            assert_eq!(c.step(), Ok(None));
            c.io.map.insert(p.words[4], 0);
            for value in [41, 59] {
                c.io.map.insert(rx, value);
                c.io.map.insert(sr, SPI_RXNE | SPI_TXE);
                if irq {
                    c.event(u32::from(hw.irq));
                } else {
                    assert_eq!(c.step(), Ok(None));
                }
                if value == 41 {
                    assert_eq!(c.io.map[&tx], 23);
                }
            }
            c.io.map.insert(sr, if v3 { 8 } else { SPI_BUSY });
            assert_eq!(c.step(), Ok(None));
            c.io.map.insert(p.words[4], SELECT);
            if v3 {
                c.io.map.insert(sr, 0);
                assert_eq!(c.step(), Ok(None));
                c.io.map.insert(sr, 8);
            }
            assert_eq!(c.step(), Ok(Some(&[41, 59][..])));
            assert!(!c.armed());
            assert_eq!(c.io.map[&hw.base] & if v3 { 1 } else { 64 }, 0);
            assert!(!c.io.trace.iter().any(|&(r, v)| r == p.words[4]
                || r == p.words[4] + 8
                || r == hw.base && v & if v3 { 1 << 9 } else { 4 } != 0));
        }
    }
}
#[test]
fn spi_target_cuts_and_errors_do_not_leak_a_response() {
    for hw in [f103::SPI1, f407::SPI1, g474::SPI1, h743::SPI1] {
        let p = target(hw, false);
        let (sr, tx, rx) = bounds(hw);
        for fault in 0..8 {
            let mut c = routed(core::slice::from_ref(&p));
            c.io.map.insert(p.words[4], SELECT);
            c.io.map.insert(sr, if fault == 0 { 0 } else { 2 });
            if fault == 1 {
                c.io.sequence.insert(p.words[4], [SELECT, 0].into());
            }
            let started = c.start(op(0, 2), &[17, 23]);
            match fault {
                0 => assert_eq!(started, Err(SsResult::Timeout)),
                1 => assert_eq!(started, Err(SsResult::Busy)),
                _ => started.unwrap(),
            }
            assert!(c.armed());
            if fault >= 3 {
                c.io.map.insert(p.words[4], 0);
                c.io.map.insert(sr, if fault == 3 { 64 } else { 3 });
                c.io.map.insert(rx, 88);
                if fault == 3 {
                    assert_eq!(c.step(), Err(SsResult::Io));
                } else {
                    assert_eq!(c.step(), Ok(None));
                    if fault == 5 {
                        c.io.map.insert(p.words[4], SELECT);
                        c.io.map.insert(sr, 2);
                        assert_eq!(c.step(), Err(SsResult::Io));
                    } else if fault >= 6 {
                        assert_eq!(c.step(), Ok(None));
                        if fault == 7 {
                            assert_eq!(c.step(), Err(SsResult::Io));
                        }
                    }
                }
            }
            c.io.map.insert(sr, 2);
            c.abort().unwrap();
            assert!(!c.armed());
            c.io.map.insert(p.words[4], 0);
            assert_eq!(c.start(op(0, 1), &[100]), Err(SsResult::Busy));
            c.io.map.insert(p.words[4], SELECT);
            c.start(op(0, 1), &[100]).unwrap();
            assert_eq!(c.io.map[&tx], 100);
            c.io.map.insert(sr, 1);
            c.io.map.insert(rx, 7);
            assert_eq!(c.step(), Ok(None));
            c.io.map.insert(sr, if hw.ip == Ip::Spi3 { 8 } else { 2 });
            assert_eq!(c.step(), Ok(Some(&[7][..])));
        }
    }
}

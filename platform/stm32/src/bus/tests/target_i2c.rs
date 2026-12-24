use super::*;
use crate::{native::I2C_TARGET, silicon::*};
use ss_driver::bus::EventPort;
const OWN: u32 = 0x42;

fn target(hw: Instance, irq: bool) -> Route {
    let words = if hw.ip == Ip::I2C2 {
        [
            16_000_000,
            0x0050_3d5a,
            100000,
            100,
            I2C_TARGET | OWN,
            u32::from(irq) << 31,
        ]
    } else {
        [
            16_000_000,
            16,
            80,
            17,
            I2C_TARGET | OWN,
            u32::from(irq) << 31,
        ]
    };
    Route { hw, words }
}
fn request(rx: usize) -> Transfer {
    Transfer {
        device: 0,
        endpoint: OWN,
        ..op(1, rx)
    }
}
fn events(c: &mut Controller<'_, Model>, p: &Route, sr: u32) -> Ss<Option<Vec<u8>>> {
    let reg = p.hw.base + if p.hw.ip == Ip::I2C1 { 20 } else { 24 };
    c.io.map.insert(reg, sr);
    if p.events() {
        c.event(u32::from(p.hw.irq));
    }
    c.step().map(|v| v.map(|x| x.to_vec()))
}
fn select(c: &mut Controller<'_, Model>, p: &Route, read: bool) -> Ss<Option<Vec<u8>>> {
    let sr = if p.hw.ip == Ip::I2C1 {
        c.io.map.insert(p.hw.base + 24, BUSY | u32::from(read) << 2);
        2
    } else {
        (OWN << 17) | (u32::from(read) << 16) | 8
    };
    events(c, p, sr)
}
fn no_master(c: &Controller<'_, Model>, p: &Route) {
    let b = p.hw.base;
    let (cr, start_stop) = if p.hw.ip == Ip::I2C1 {
        (b, START | STOP)
    } else {
        (b + 4, 3 << 13)
    };
    assert!(!c
        .io
        .trace
        .iter()
        .any(|&(a, v)| a == cr && v & start_stop != 0));
    assert_eq!(c.io.map[&b] & 1, 0);
    assert_eq!(c.io.map[&(b + 8)] & 0x80ff, 0);
}
#[test]
fn single_slave_and_repeated_start_preserve_reply_and_wait_for_last_handshake() {
    for hw in [
        f103::I2C1,
        f407::I2C2,
        g474::I2C3,
        h743::I2C4,
        c031::I2C1,
        c071::I2C1,
        g071::I2C1,
    ] {
        for irq in [false, true] {
            let p = target(hw, irq);
            let b = hw.base;
            let v2 = hw.ip == Ip::I2C2;
            let mut c = routed(core::slice::from_ref(&p));
            if !v2 {
                c.io.rc_w0.insert(b + 20, ERROR);
            }
            nvic(&mut c.io);
            no_master(&c, &p);
            for (rx, tx) in [(2, 0), (0, 2), (2, 2), (62, 2)] {
                c.start(request(rx), &[0xac, 0x55][..tx]).unwrap();
                assert_eq!(
                    c.io.map[&(b + 8)],
                    (if v2 { 1 << 15 } else { 1 << 14 }) | OWN << 1
                );
                let bytes: Vec<u8> = (0..rx as u8).collect();
                if rx != 0 {
                    assert_eq!(select(&mut c, &p, false), Ok(None));
                    for (i, &value) in bytes.iter().enumerate() {
                        c.io.map
                            .insert(b + if v2 { 36 } else { 16 }, u32::from(value));
                        let also_stop = if tx == 0 && i + 1 == rx {
                            if v2 {
                                32
                            } else {
                                16
                            }
                        } else {
                            0
                        };
                        assert_eq!(
                            events(&mut c, &p, if v2 { 4 } else { RXNE } | also_stop),
                            Ok(None)
                        );
                    }
                }
                let done = if tx != 0 {
                    assert_eq!(select(&mut c, &p, true), Ok(None));
                    let dr = b + if v2 { 40 } else { 16 };
                    assert_eq!(events(&mut c, &p, if v2 { 2 } else { TXE }), Ok(None));
                    assert_eq!(c.io.map[&dr], 0xac);
                    if !v2 && irq {
                        assert_eq!(c.io.map[&(b + 4)] & 0x700, 0x300)
                    }
                    assert_eq!(events(&mut c, &p, if v2 { 2 } else { TXE | BTF }), Ok(None));
                    assert_eq!(c.io.map[&dr], 0x55);
                    if v2 {
                        events(&mut c, &p, 16 | 32)
                    } else {
                        assert_eq!(events(&mut c, &p, 1 << 10), Ok(None));
                        c.io.map.insert(b + 24, 0);
                        events(&mut c, &p, 0)
                    }
                } else {
                    events(&mut c, &p, if v2 { 32 } else { 16 })
                };
                assert_eq!(done, Ok(Some(bytes)));
                assert!(!c.armed());
                no_master(&c, &p)
            }
        }
    }
}
#[test]
fn malformed_slave_transactions_park_before_poll_and_never_publish_partial_bytes() {
    for hw in [f407::I2C1, h743::I2C1] {
        for irq in [false, true] {
            let p = target(hw, irq);
            let b = hw.base;
            let v2 = hw.ip == Ip::I2C2;
            let mut c = routed(core::slice::from_ref(&p));
            if !v2 {
                c.io.rc_w0.insert(b + 20, ERROR);
            }
            nvic(&mut c.io);
            for kind in 0..8 {
                let rx = if kind == 3 || kind == 4 { 0 } else { 1 };
                let tx = if kind == 3 { 2 } else { 1 };
                c.start(request(rx), &[7, 9][..tx]).unwrap();
                let invalid = match kind {
                    0 => select(&mut c, &p, true),
                    1 | 2 | 5 => {
                        select(&mut c, &p, false).unwrap();
                        if kind == 2 {
                            events(&mut c, &p, if v2 { 4 } else { 64 }).unwrap();
                            events(&mut c, &p, if v2 { 4 } else { 64 })
                        } else if kind == 5 {
                            select(&mut c, &p, true)
                        } else {
                            events(&mut c, &p, if v2 { 32 } else { 16 })
                        }
                    }
                    3 | 4 => {
                        select(&mut c, &p, true).unwrap();
                        events(&mut c, &p, if v2 { 2 } else { TXE }).unwrap();
                        if kind == 3 {
                            events(&mut c, &p, if v2 { 16 } else { 1 << 10 })
                        } else {
                            events(&mut c, &p, if v2 { 2 } else { BTF })
                        }
                    }
                    6 if v2 => events(&mut c, &p, ((OWN + 1) << 17) | 8),
                    6 => {
                        c.io.map.insert(b + 24, BUSY | 16);
                        events(&mut c, &p, ADDR)
                    }
                    _ => events(&mut c, &p, 1 << 8),
                };
                assert_eq!(invalid, Err(SsResult::Io), "{kind}");
                no_master(&c, &p);
                c.abort().unwrap();
                assert!(!c.armed());
            }
        }
    }
}
#[test]
fn cancel_never_generates_stop_or_lends_an_unconfirmed_slave_to_the_next_owner() {
    for hw in [f407::I2C1, g474::I2C1] {
        let p = target(hw, true);
        let mut c = routed(core::slice::from_ref(&p));
        nvic(&mut c.io);
        assert_eq!(
            c.start(
                Transfer {
                    endpoint: OWN + 1,
                    ..request(1)
                },
                &[]
            ),
            Err(SsResult::Denied)
        );
        assert_eq!(c.start(request(CAPACITY), &[3]), Err(SsResult::Invalid));
        assert!(!c.armed());
        c.start(request(2), &[]).unwrap();
        select(&mut c, &p, false).unwrap();
        c.io.sequence.insert(hw.reset, [0, 0].into());
        assert_eq!(c.abort(), Err(SsResult::State));
        assert!(c.armed());
        assert_eq!(c.start(request(2), &[]), Err(SsResult::Busy));
        c.abort().unwrap();
        no_master(&c, &p);
        c.start(request(2), &[]).unwrap();
        c.abort().unwrap();
        assert!(!c.armed());
    }
}

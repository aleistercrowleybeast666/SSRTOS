extern crate std;
use super::*;
use crate::model::{Model, D};
use std::vec::Vec;

static DEVICES: [Device; 4] = [
    Device {
        kind: Kind::Spi1,
        parameter: 3,
        outputs: 0,
        ..D
    },
    Device {
        kind: Kind::I2c1,
        parameter: 0,
        outputs: 0,
        ..D
    },
    Device {
        kind: Kind::I2c2,
        parameter: 0,
        outputs: 0,
        ..D
    },
    Device {
        kind: Kind::Spi1,
        parameter: 0,
        mask: 0,
        outputs: 0,
        ..D
    },
];

fn op(device: u16, count: usize) -> Transfer {
    Transfer {
        bus: if device == 0 { Bus::Spi } else { Bus::I2c },
        owner: 0,
        thread: 0,
        device,
        endpoint: if device == 0 { 0 } else { 0x52 },
        receive: count,
        timeout: 20,
    }
}

type TestPort = Controller<'static, Model>;

fn ready(host: Host) -> TestPort {
    let mut c = Controller::new(host, Model::default(), &DEVICES);
    c.io.map.insert(host.gpio().1, CS);
    c.io.bsrr.insert(host.gpio().0, host.gpio().1);
    c.io.map.insert(SPI, 0x35f);
    c.io.map.insert(SPI + 8, SPI_TXE);
    c.io.map.insert(I2C1, 1);
    c.io.map.insert(I2C2, 1);
    c
}

fn advance(c: &mut TestPort, status: u32) {
    let addr = if c.base == SPI {
        SPI + 8
    } else {
        c.base + 0x14
    };
    c.io.map.insert(addr, status);
    let reads = c.io.reads;
    assert!(c.step().unwrap().is_none());
    // One status sample plus, at most, the paired ACK/ADDR/STOP operations.
    assert!(c.io.reads - reads <= 5);
}

#[test]
fn one_select_and_one_release_for_an_entire_spi_transaction() {
    for host in [Host::F103, Host::F407] {
        let mut c = ready(host);
        let (bsrr, _) = host.gpio();
        let bytes: Vec<_> = (0..64).map(|n| n ^ 0x55).collect();
        c.start(op(0, 64), &bytes).unwrap();
        assert_eq!(c.start(op(0, 64), &bytes), Err(SsResult::Busy));
        assert_eq!(c.io.trace, [(bsrr, CS << 16)]);
        for (i, &sent) in bytes.iter().enumerate() {
            advance(&mut c, 0);
            advance(&mut c, SPI_TXE);
            assert_eq!(c.io.trace.last(), Some(&(SPI + 12, sent as u32)));
            c.io.map.insert(SPI + 12, i as u32);
            advance(&mut c, SPI_RXNE);
        }
        advance(&mut c, SPI_BUSY | SPI_TXE);
        assert_eq!(c.io.trace.len(), 65);
        c.io.map.insert(SPI + 8, SPI_TXE);
        assert_eq!(c.step().unwrap().unwrap(), &(0..64).collect::<Vec<u8>>());
        assert_eq!(c.io.trace.len(), 66);
        assert_eq!(c.io.trace.last(), Some(&(bsrr, CS)));
        assert_eq!(c.step(), Err(SsResult::State));
    }
}

#[test]
fn stuck_or_prematurely_released_cs_cannot_clock_out_more_bytes_or_publish() {
    for host in [Host::F103, Host::F407] {
        let (bsrr, odr) = host.gpio();
        let mut c = ready(host);
        c.io.bsrr.remove(&bsrr);
        c.start(op(0, 2), &[5, 6]).unwrap();
        assert_eq!(c.step(), Err(SsResult::Io));
        assert!(!c.io.trace.iter().any(|&(address, _)| address == SPI + 12));
        c.abort().unwrap();
        for bytes in [1, 2] {
            let mut c = ready(host);
            c.start(op(0, bytes), &[5, 6][..bytes]).unwrap();
            advance(&mut c, SPI_TXE);
            advance(&mut c, SPI_RXNE);
            c.io.map.insert(odr, CS);
            c.io.map.insert(SPI + 8, SPI_TXE);
            assert_eq!(c.step(), Err(SsResult::Io));
            assert_eq!(
                c.io.trace.iter().filter(|&&(a, _)| a == SPI + 12).count(),
                1
            );
            c.abort().unwrap();
        }
    }
}

fn address(c: &mut TestPort, read: bool) {
    let r = c.base;
    *c.io.map.get_mut(&r).unwrap() &= !START;
    advance(c, SB);
    assert_eq!(c.io.trace.last(), Some(&(r + 0x10, 0xa4 | u32::from(read))));
    advance(c, ADDR);
}

fn perform_i2c(host: Host, device: u16, tx: usize, rx: usize) {
    let mut c = ready(host);
    let input: Vec<_> = (0..tx).map(|v| v as u8).collect();
    c.start(op(device, rx), &input).unwrap();
    let r = if device == 1 { I2C1 } else { I2C2 };
    assert_eq!(c.base, r);
    if tx > 0 {
        address(&mut c, false);
        for &b in &input {
            advance(&mut c, TXE);
            assert_eq!(c.io.trace.last(), Some(&(r + 0x10, u32::from(b))));
        }
        advance(&mut c, BTF);
    }
    let reply: Vec<_> = (0..rx).map(|v| 0x80 + v as u8).collect();
    if rx > 0 {
        address(&mut c, true);
        let ctrl = c.io.map[&r];
        assert_eq!(ctrl & POS != 0, rx == 2);
        assert_eq!(ctrl & ACK != 0, rx > 2);
        assert_eq!(ctrl & STOP != 0, rx == 1);
        c.io.sequence
            .insert(r + 0x10, reply.iter().map(|v| u32::from(*v)).collect());
        if rx == 1 {
            advance(&mut c, 0);
            advance(&mut c, RXNE);
        } else {
            for remaining in (2..=rx).rev() {
                advance(&mut c, RXNE);
                assert_eq!(c.received, rx - remaining);
                advance(&mut c, BTF);
                assert_eq!(c.io.map[&r] & ACK != 0, remaining > 3);
            }
        }
    }
    assert_eq!(c.io.map[&r] & STOP, STOP);
    c.io.map.insert(r + 0x18, MASTER | BUSY);
    advance(&mut c, 0);
    c.io.map.insert(r + 0x18, 0);
    advance(&mut c, 0);
    *c.io.map.get_mut(&r).unwrap() &= !STOP;
    assert_eq!(c.step().unwrap().unwrap(), reply);
    assert_eq!(c.io.map[&r], 1);
    assert_eq!(
        c.io.trace
            .iter()
            .filter(|&&(reg, value)| reg == r && value & START != 0)
            .count(),
        1 + usize::from(rx > 0 && tx > 0)
    );
    assert_eq!(
        c.io.trace
            .iter()
            .filter(|&&(reg, value)| reg == r && value & STOP != 0)
            .count(),
        1
    );
}

#[test]
fn single_double_last_three_and_long_i2c_reads_with_or_without_repeated_start() {
    for host in [Host::F103, Host::F407] {
        for device in [1, 2] {
            for tx in [0, 1, 2, 64] {
                for rx in [0, 1, 2, 3, 4, 5, 64] {
                    if tx + rx != 0 {
                        perform_i2c(host, device, tx, rx);
                    }
                }
            }
        }
    }
}

#[test]
fn controller_and_length_checks_never_touch_a_wrong_bus() {
    let mut c = ready(Host::F407);
    let op = op(0, 1);
    for wrong in [
        Transfer { device: 1, ..op },
        Transfer { device: 3, ..op },
        Transfer { device: 4, ..op },
        Transfer { endpoint: 1, ..op },
        Transfer { receive: 0, ..op },
        Transfer { receive: 65, ..op },
    ] {
        assert!(c.start(wrong, &[42]).is_err());
    }
    assert_eq!(c.io.reads + c.io.writes, 0);
    c.io.map.insert(SPI + 8, SPI_BUSY);
    assert_eq!(c.start(op, &[42]), Err(SsResult::Busy));
    assert_eq!(c.io.writes, 0);
}

#[test]
fn cancel_resets_only_the_selected_controller_and_preserves_other_reset_bits() {
    for host in [Host::F103, Host::F407] {
        for (dev, bit) in [(0, 12), (1, 21), (2, 22)] {
            let mut c = ready(host);
            c.start(op(dev, 1), &[2]).unwrap();
            let r = host.reset(dev == 0);
            c.io.map.insert(r, 0x80);
            if dev == 0 {
                c.io.map.insert(SPI + 8, SPI_ERROR);
                assert_eq!(c.step(), Err(SsResult::Io));
                c.io.map.insert(SPI + 8, SPI_TXE);
            } else {
                let sr = c.base + 0x14;
                c.io.map.insert(sr, 1 << 10);
                assert_eq!(c.step(), Err(SsResult::Io));
                c.io.map.insert(sr, 0);
                c.io.sequence
                    .insert(c.base + 0x18, [MASTER | BUSY, 0].into());
            }
            let before = c.io.reads;
            c.abort().unwrap();
            assert!(c.io.reads - before <= 10);
            assert!(c.io.trace.contains(&(r, 0x80 | (1 << bit))));
            assert_eq!(c.io.map[&r], 0x80);
            c.start(op(dev, 1), &[2]).unwrap();
        }
    }
}

#[test]
fn clock_stretch_or_missing_handshake_consumes_no_wait_loop() {
    for dev in [0, 1] {
        let mut c = ready(Host::F407);
        c.start(op(dev, 1), &[42]).unwrap();
        for _ in 0..128 {
            let before = c.io.reads;
            advance(&mut c, 0);
            assert_eq!(c.io.reads - before, 1);
        }
        c.abort().unwrap();
    }
}

#[test]
fn missing_reset_or_deselect_confirmation_retains_active_state() {
    let mut c = ready(Host::F407);
    c.start(op(0, 1), &[42]).unwrap();
    c.io.sequence.insert(c.host.gpio().1, [0].into());
    assert_eq!(c.abort(), Err(SsResult::Io));
    assert_eq!(c.start(op(0, 1), &[42]), Err(SsResult::Busy));
    c.io.map.insert(c.host.gpio().1, CS);
    c.io.sequence.insert(c.host.reset(true), [0, 0].into());
    assert_eq!(c.abort(), Err(SsResult::Fault));
    assert_eq!(c.start(op(0, 1), &[42]), Err(SsResult::Busy));
    c.abort().unwrap();
}

#[test]
fn pin_free_spi_never_accesses_cs_including_cancel_and_legacy_attempts() {
    use crate::f407::F407;
    use crate::model::req;
    use ss_driver::{Backend, Operation};

    let devices = [Device {
        kind: Kind::Spi1,
        mask: 3,
        parameter: 0,
        outputs: 0,
        ..D
    }];
    let mut board = F407 {
        io: Model::default(),
        devices: &devices,
    };
    board.init(devices[0]).unwrap();
    assert_eq!(
        board.transfer(req(Operation::SpiWord, 0, 0)),
        Err(SsResult::Unsupported)
    );
    let mut c = Controller::new(Host::F407, board.io, &devices);
    let (bsrr, odr) = Host::F407.gpio();
    c.io.map.insert(SPI + 8, SPI_TXE);
    c.io.sequence.insert(odr, [0, 0].into());
    c.start(op(0, 1), &[0x31]).unwrap();
    c.step().unwrap();
    c.io.map.insert(SPI + 8, SPI_RXNE);
    c.step().unwrap();
    c.io.map.insert(SPI + 8, SPI_TXE);
    assert_eq!(c.step().unwrap(), Some(&[0x31][..]));
    c.start(op(0, 1), &[0x32]).unwrap();
    c.abort().unwrap();
    assert_eq!(c.io.sequence[&odr].len(), 2);
    assert!(!c
        .io
        .trace
        .iter()
        .any(|(reg, _)| *reg == bsrr || *reg == odr));
    // Fail closed on an accidental disconnected route on the other family.
    let mut other = Controller::new(Host::F103, Model::default(), &devices);
    assert_eq!(other.start(op(0, 1), &[5]), Err(SsResult::Unsupported));
    assert!(other.io.trace.is_empty());
}

static ROUTED: [Device; 2] = [
    Device {
        kind: Kind::Route(0),
        parameter: 0,
        ..D
    },
    Device {
        kind: Kind::Route(1),
        parameter: 0,
        ..D
    },
];

fn routed<'a>(routes: &'a [Route]) -> Controller<'a, Model> {
    let mut c = Controller::new(Host::Routed, Model::default(), &ROUTED).with_routes(routes);
    for p in routes {
        if matches!(p.hw.ip, Ip::Spi1 | Ip::Spi2 | Ip::Spi3) && p.words[3] != 0 {
            c.io.bsrr.insert(p.words[3], p.words[3] - 4);
            c.io.map.insert(p.words[3] - 4, p.words[4]);
        }
        if p.hw.ip == Ip::I2C2 {
            c.io.w1c.insert(p.hw.base + 28, p.hw.base + 24);
        }
        p.init(&mut c.io).unwrap();
    }
    c.io.trace.clear();
    c
}

#[test]
fn routed_spi_widths_do_not_pack_extra_clock_edges_or_touch_pa4() {
    use crate::silicon::*;
    for (hw, bits) in [
        (f103::SPI2, 16),
        (f407::SPI3, 8),
        (g474::SPI2, 12),
        (g474::SPI1, 4),
        (h743::SPI3, 32),
        (h743::SPI5, 16),
    ] {
        let b = hw.base;
        let wide = hw.ip == Ip::Spi3;
        let width = if bits > 16 {
            4
        } else if bits > 8 {
            2
        } else {
            1
        };
        let gpio = if wide {
            h743::GPIOA
        } else if hw.ip == Ip::Spi2 {
            g474::GPIOA
        } else if hw == f103::SPI2 {
            f103::GPIOA
        } else {
            f407::GPIOA
        };
        let select = gpio + 0x400 + if hw == f103::SPI2 { 16 } else { 24 };
        let a = if wide {
            7 << 16 | (bits - 1)
        } else {
            0x304 | (u32::from(hw.ip == Ip::Spi1 && bits == 16) << 11)
        };
        let conf = if wide {
            (1 << 22) | (1 << 26)
        } else if hw.ip == Ip::Spi2 {
            (bits - 1) << 8 | u32::from(bits <= 8) << 12
        } else {
            0
        };
        let routes = [Route {
            hw,
            words: [16_000_000, a, conf, select, 1 << 9, bits | (16 << 8)],
        }];
        let mut c = routed(&routes);
        if bits == 4 || bits == 12 {
            assert_eq!(
                c.start(op(0, width), &[255, 255][..width]),
                Err(SsResult::Invalid)
            );
            assert!(c.io.trace.is_empty());
        }
        if width > 1 {
            assert_eq!(c.start(op(0, 1), &[1]), Err(SsResult::Invalid));
        }
        c.start(op(0, width * 2), &[3; 8][..width * 2]).unwrap();
        assert_eq!(c.io.map[&(select - 4)], 0);
        let sr = b + if wide { 16 } else { 8 };
        for value in [5, 6] {
            c.io.map.insert(sr, 2);
            assert!(c.step().unwrap().is_none());
            let data = c.io.map[&(b + if wide { 32 } else { 12 })];
            assert_eq!(data, [3, 0x303, 0, 0x03030303][width - 1]);
            c.io.map.insert(sr, 1);
            c.io.map.insert(b + if wide { 48 } else { 12 }, value);
            assert!(c.step().unwrap().is_none());
        }
        if wide {
            c.io.map.insert(sr, 0x1008);
            for _ in 0..2 {
                assert!(c.step().unwrap().is_none());
                assert_eq!(c.io.map[&(select - 4)], 0);
            }
        } else {
            c.io.map.insert(sr, 2);
        }
        let reply = c.step().unwrap().unwrap().to_vec();
        assert_eq!(reply[0], 5);
        assert_eq!(reply[width], 6);
        assert_eq!(reply.len(), width * 2);
        assert_eq!(c.io.map[&(select - 4)], 1 << 9);
        assert_eq!(
            c.io.trace
                .iter()
                .filter(|(addr, _)| *addr == select)
                .count(),
            2
        );
        assert!(!c.io.trace.iter().any(|(addr, _)| *addr == gpio + 24));
    }
}

#[test]
fn single_wire_transfer_has_one_direction_and_no_legacy_unbounded_receive() {
    use crate::silicon::*;
    for hw in [f407::SPI3, g474::SPI1, h743::SPI2] {
        let b = hw.base;
        let wide = hw.ip == Ip::Spi3;
        let routes = [Route {
            hw,
            words: [
                16_000_000,
                if wide { 7 << 16 | 7 } else { 0xc004 },
                if wide { 1 << 29 | 1 << 22 | 3 << 17 } else { 4 },
                0,
                0,
                72 | 1 << 8,
            ],
        }];
        let mut c = routed(&routes);
        assert_eq!(c.start(op(0, 1), &[0]), Err(SsResult::Invalid));
        if !wide {
            assert_eq!(c.start(op(0, 1), &[]), Err(SsResult::Invalid));
        }
        c.start(op(0, 0), &[4, 6]).unwrap();
        let sr = b + if wide { 16 } else { 8 };
        c.io.map.insert(sr, 2);
        for _ in 0..2 {
            assert_eq!(c.step(), Ok(None));
        }
        if wide {
            c.io.map.insert(sr, 0x1008);
            assert_eq!(c.step(), Ok(None));
        }
        assert!(c.step().unwrap().unwrap().is_empty());
        if wide {
            c.start(op(0, 1), &[]).unwrap();
            assert_eq!(c.io.map[&b] & (1 << 11), 0);
            c.io.map.insert(sr, 1);
            c.io.map.insert(b + 48, 0x42);
            assert_eq!(c.step(), Ok(None));
            c.io.map.insert(sr, 0x1008);
            assert_eq!(c.step(), Ok(None));
            assert_eq!(c.step().unwrap().unwrap(), &[0x42]);
        }
    }
}

#[test]
fn i2c_v2_stop_is_required_and_combined_rxne_stop_and_repeated_starts_are_not_lost() {
    use crate::silicon::*;
    for hw in [
        g474::I2C1,
        g474::I2C2,
        g474::I2C3,
        g474::I2C4,
        h743::I2C1,
        h743::I2C2,
        h743::I2C3,
        h743::I2C4,
    ] {
        let b = hw.base;
        let routes = [
            Route {
                hw: h743::SPI2,
                words: [32_000_000, 7, 0, 0, 0, 8],
            },
            Route {
                hw,
                words: [16_000_000, 0x125244, 100_000, 300, 300, 0],
            },
        ];
        for (tx, rx) in [(0, 1), (1, 0), (2, 4), (64, 64)] {
            let mut c = routed(&routes);
            c.start(op(1, rx), &[0xab; 64][..tx]).unwrap();
            assert_eq!(c.io.map[&(b + 4)] >> 16 & 255, tx.max(1) as u32);
            assert_eq!(c.io.map[&(b + 4)] & 0xff, 0xa4);
            assert_eq!(c.io.map[&(b + 4)] >> 25 & 1, u32::from(tx == 0 || rx == 0));
            for _ in 0..tx {
                c.io.map.insert(b + 24, 2);
                assert_eq!(c.step(), Ok(None));
                assert_eq!(c.io.map[&(b + 40)], 0xab);
            }
            if tx > 0 && rx > 0 {
                c.io.map.insert(b + 24, 64);
                assert_eq!(c.step(), Ok(None));
                assert_eq!(c.io.map[&(b + 4)], 0x020024a4 | ((rx as u32) << 16));
            }
            for i in 1..rx {
                c.io.map.insert(b + 24, 4);
                c.io.map.insert(b + 36, i as u32);
                assert_eq!(c.step(), Ok(None));
            }
            c.io.map.insert(b + 24, 0);
            assert_eq!(c.step(), Ok(None));
            c.io.map.insert(b + 24, if rx != 0 { 36 } else { 32 });
            c.io.map.insert(b + 36, rx as u32);
            assert_eq!(
                c.step().unwrap().unwrap(),
                (1..=rx as u8).collect::<Vec<_>>().as_slice()
            );
            assert_eq!(c.io.map[&(b + 24)] & 32, 0);
            assert_eq!(c.io.map[&(b + 4)], 0);
        }
    }
}

#[test]
fn arbitration_loss_does_not_stop_a_foreign_master_or_clear_another_controller() {
    use crate::silicon::*;
    let routes = [
        Route {
            hw: g474::SPI2,
            words: [16_000_000, 4, 4, 0, 0, 8],
        },
        Route {
            hw: g474::I2C4,
            words: [16_000_000, 0x125244, 100_000, 300, 300, 0],
        },
    ];
    let b = g474::I2C4.base;
    let mut c = routed(&routes);
    assert_eq!(
        c.start(
            Transfer {
                device: 1,
                ..op(0, 1)
            },
            &[1]
        ),
        Err(SsResult::Invalid)
    );
    c.io.map.insert(b + 24, 1 << 15);
    assert_eq!(c.start(op(1, 1), &[]), Err(SsResult::Busy));
    assert!(c.io.trace.is_empty());
    for flags in [16, 32, 1 << 8, 1 << 10, 1 << 12] {
        c.io.map.insert(b + 24, 0);
        c.start(op(1, 1), &[]).unwrap();
        c.io.map.insert(b + 24, flags);
        assert_eq!(c.step(), Err(SsResult::Io));
        c.abort().unwrap();
    }
    c.start(op(1, 1), &[]).unwrap();
    c.io.map.insert(b + 24, (1 << 15) | (1 << 9));
    assert_eq!(c.step(), Err(SsResult::Io));
    assert_eq!(c.abort(), Err(SsResult::Busy));
    assert!(!c.io.trace.contains(&(b + 4, 1 << 14)));
    assert!(!c.io.trace.iter().any(|(addr, _)| *addr == g474::SPI2.reset));
}

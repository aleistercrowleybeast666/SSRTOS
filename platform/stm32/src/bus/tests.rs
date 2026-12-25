extern crate std;
use super::*;
mod target;
mod target_i2c;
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

pub(super) fn routed<'a>(routes: &'a [Route]) -> Controller<'a, Model> {
    let mut c = Controller::new(Host::Routed, Model::default(), &ROUTED).with_routes(routes);
    for p in routes {
        if matches!(p.hw.ip, Ip::Spi1 | Ip::Spi2 | Ip::Spi3) && p.words[3] != 0 {
            c.io.bsrr.insert(p.words[3], p.words[3] - 4);
            c.io.map.insert(p.words[3] - 4, p.words[4]);
        }
        if p.hw.ip == Ip::Spi3 {
            c.io.w1c.insert(p.hw.base + 0x18, p.hw.base + 0x14);
        }
        if p.hw.ip == Ip::I2C2 {
            c.io.w1c.insert(p.hw.base + 28, p.hw.base + 24);
            c.io.read_clear.insert(p.hw.base + 36, (p.hw.base + 24, 4));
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
        let sr = b + if wide { 0x14 } else { 8 };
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
        let sr = b + if wide { 0x14 } else { 8 };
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

pub(super) fn nvic(io: &mut Model) {
    for offset in [0, 4, 8, 12, 16] {
        io.w1c.insert(0xe000_e180 + offset, 0xe000_e100 + offset);
        io.w1c.insert(0xe000_e280 + offset, 0xe000_e200 + offset);
    }
}
#[test]
fn event_spi_reads_only_sr_never_ier_and_preserves_post_eot_guard() {
    use crate::silicon::*;
    use ss_driver::bus::EventPort;
    for hw in [f103::SPI1, f407::SPI2, g474::SPI3, h743::SPI4] {
        let b = hw.base;
        let wide = hw.ip == Ip::Spi3;
        let p = Route {
            hw,
            words: [
                16_000_000,
                if wide { 7 << 16 | 7 } else { 4 },
                0,
                0,
                0,
                8 | 9 << 8 | 1 << 31,
            ],
        };
        let mut c = routed(core::slice::from_ref(&p));
        nvic(&mut c.io);
        let irq = u32::from(hw.irq);
        let sr = b + if wide { 0x14 } else { 8 };
        let ier = b + if wide { 0x10 } else { 4 };
        c.start(op(0, 1), &[17]).unwrap();
        assert_eq!(c.step(), Ok(None));
        assert_ne!(c.io.read(ier), 0);
        c.io.map.insert(sr, 2);
        c.event(irq + 1);
        assert_eq!(c.sent, 0);
        c.event(irq);
        assert_eq!(c.sent, 1);
        assert_eq!(c.io.read(b + if wide { 32 } else { 12 }), 17);
        c.io.write(b + if wide { 48 } else { 12 }, 0xab);
        c.io.map.insert(sr, 1);
        c.event(irq);
        assert_eq!(c.io.read(ier), 0);
        assert_eq!(c.step(), Ok(None));
        c.io.map.insert(sr, if wide { 0x1008 } else { 2 });
        if wide {
            assert_eq!(c.step(), Ok(None));
            assert_eq!(c.step(), Ok(None));
        }
        assert_eq!(c.step(), Ok(Some(&[0xab][..])));
        assert!(!c.armed());
        if wide {
            assert!(c.io.trace.contains(&(b + 0x18, 0xff8)));
            assert!(!c.io.trace.iter().any(|&(a, _)| a == sr));
        }
    }
}
#[test]
fn event_i2c2_repeated_start_error_vector_and_completion_latch() {
    use ss_driver::bus::EventPort;
    for hw in [crate::silicon::g474::I2C3, crate::silicon::h743::I2C4] {
        let b = hw.base;
        let irq = u32::from(hw.irq);
        let p = Route {
            hw,
            words: [16000000, 0x125244, 100000, 500, 300, 1 << 31],
        };
        let mut c = routed(core::slice::from_ref(&p));
        nvic(&mut c.io);
        let req = Transfer {
            bus: Bus::I2c,
            endpoint: 0x30,
            ..op(0, 1)
        };
        c.start(req, &[7]).unwrap();
        assert_eq!(c.io.read(b) & 0xf6, 0xb2);
        c.io.map.insert(b + 24, 2);
        c.event(irq);
        assert_eq!(c.io.read(b + 40), 7);
        c.io.map.insert(b + 24, 64);
        c.event(irq);
        assert_eq!(c.io.read(b + 4) & 0x2400, 0x2400);
        c.io.write(b + 36, 0x45);
        c.io.map.insert(b + 24, 4 | 32);
        c.event(irq);
        assert_eq!(c.io.read(b) & 0xf6, 0);
        assert_eq!(c.start(req, &[2]), Err(SsResult::Busy));
        assert_eq!(c.step(), Ok(Some(&[0x45][..])));
        assert_eq!(c.io.read(b + 24) & 4, 0);
        c.start(req, &[2]).unwrap();
        c.io.map.insert(b + 24, 1 << 9);
        c.event(irq + 1);
        assert_eq!(c.step(), Err(SsResult::Io));
        assert_eq!(c.io.read(b) & 0xf6, 0);
        c.abort().unwrap();
        assert!(!c.io.trace.contains(&(b + 4, 1 << 14)));
        assert!(!c.armed());
    }
}
#[test]
fn event_i2c1_tail_waits_for_btf_and_retires_irqs_before_stop_poll() {
    use ss_driver::bus::EventPort;
    let hw = crate::silicon::f407::I2C1;
    let p = Route {
        hw,
        words: [16_000_000, 16, 80, 17, 100000, 1 << 31],
    };
    let mut c = routed(core::slice::from_ref(&p));
    nvic(&mut c.io);
    let b = hw.base;
    let irq = u32::from(hw.irq);
    c.start(
        Transfer {
            bus: Bus::I2c,
            endpoint: 0x30,
            ..op(0, 2)
        },
        &[],
    )
    .unwrap();
    for sr in [SB, ADDR] {
        c.io.map.insert(b + 20, sr);
        c.event(irq);
    }
    assert_eq!(c.io.read(b + 4) & 0x700, 0x300);
    c.io.map.insert(b + 20, BTF | RXNE);
    c.io.sequence.insert(b + 16, [11, 12].into());
    c.event(irq);
    assert_eq!(c.io.read(b + 4) & 0x700, 0);
    assert_eq!(c.step(), Ok(None));
    c.io.map.insert(b, 1);
    assert_eq!(c.step(), Ok(Some(&[11, 12][..])));
}
#[test]
fn masked_unsupported_event_is_bounded_and_cancel_clears_pending() {
    use ss_driver::bus::EventPort;
    let hw = crate::silicon::g474::SPI2;
    let p = Route {
        hw,
        words: [16_000_000, 4, 0, 0, 0, 8 | 1 << 31],
    };
    let mut c = routed(core::slice::from_ref(&p));
    nvic(&mut c.io);
    let irq = u32::from(hw.irq);
    c.start(op(0, 1), &[1]).unwrap();
    c.event(irq);
    assert_eq!(c.step(), Ok(None));
    c.event(irq);
    assert_eq!(c.step(), Err(SsResult::Io));
    assert_eq!(c.io.read(hw.base + 4) & 0xe0, 0);
    let bit = 1 << (irq % 32);
    c.io.map.insert(0xe000_e204, bit | 1);
    c.abort().unwrap();
    assert_eq!(c.io.read(0xe000_e204), 1);
    assert!(!c.armed());
}

#[test]
fn multi_select_switches_format_while_all_targets_are_idle_and_releases_on_abort() {
    use crate::silicon::f407::{GPIOA, SPI2};
    let cs = GPIOA + 24;
    let b = SPI2.base;
    let routes = [
        Route {
            hw: SPI2,
            words: [16_000_000, 0x304, 0, cs, 1 << 4, 8],
        },
        Route {
            hw: SPI2,
            words: [16_000_000, 0xb3f, 0, cs + 1024, 1 << 5, 16],
        },
    ];
    let devices = [Device {
        parameter: 0x101,
        ..ROUTED[0]
    }];
    let mut c = routed(&routes);
    c.devices = &devices;
    let request = Transfer {
        endpoint: 1,
        ..op(0, 2)
    };
    assert_eq!(
        c.start(
            Transfer {
                endpoint: 2,
                ..request
            },
            &[4, 5]
        ),
        Err(SsResult::Invalid)
    );
    c.io.map.insert(cs - 4, 0);
    assert_eq!(c.start(request, &[4, 5]), Err(SsResult::Busy));
    assert!(c.io.trace.is_empty());
    c.io.map.insert(cs - 4, 1 << 4);
    c.start(request, &[4, 5]).unwrap();
    assert_eq!(c.io.map[&(cs - 4)], 1 << 4);
    assert_eq!(c.io.map[&(cs + 1020)], 0);
    assert_eq!(c.io.map[&b], 0xb7f);
    assert_eq!(c.start(op(0, 1), &[2]), Err(SsResult::Busy));
    c.io.map.insert(b + 8, 2);
    assert!(c.step().unwrap().is_none());
    assert_eq!(c.io.map[&(b + 12)], 0x504);
    c.abort().unwrap();
    assert_eq!(c.io.map[&(cs + 1020)], 1 << 5);
    c.start(op(0, 1), &[2]).unwrap();
    assert_eq!(c.io.map[&b], 0x344);
    assert_eq!(c.io.map[&(cs + 1020)], 1 << 5);
    assert_eq!(c.io.map[&(cs - 4)], 0);
    assert!(c.step().unwrap().is_none());
    c.io.map.insert(b + 8, 1);
    c.io.map.insert(b + 12, 0x5a);
    assert!(c.step().unwrap().is_none());
    c.io.map.insert(b + 8, 2);
    assert_eq!(c.step().unwrap(), Some([0x5a].as_slice()));
    assert_eq!(c.io.map[&(cs - 4)], 1 << 4);
    // A failed selection must not put any subsequent data on the wire.
    c.io.bsrr.remove(&(cs + 1024));
    c.io.trace.clear();
    assert_eq!(c.start(request, &[9, 10]), Err(SsResult::Io));
    assert!(c.armed());
    assert!(!c.io.trace.iter().any(|&(a, _)| a == b + 12));
    c.abort().unwrap();
    assert!(!c.armed());
    assert_eq!(c.io.map[&b] & 64, 0);
}
#[test]
fn controller_never_accepts_a_secondary_route_from_a_different_spi_instance() {
    use crate::silicon::g474::{GPIOA, SPI1, SPI2};
    let routes = [SPI1, SPI2].map(|hw| Route {
        hw,
        words: [16_000_000, 0x304, 0x1700, GPIOA + 24, 16, 8],
    });
    let devices = [Device {
        parameter: 0x101,
        ..ROUTED[0]
    }];
    let mut c = routed(&routes);
    c.devices = &devices;
    assert_eq!(
        c.start(
            Transfer {
                endpoint: 1,
                ..op(0, 1)
            },
            &[4]
        ),
        Err(SsResult::State)
    );
    assert!(c.io.trace.is_empty());
}

#[test]
fn ten_bit_v1_addresses_repeated_start_and_legacy_ack_sequence() {
    use crate::silicon::{f103, f407};
    use ss_driver::bus::EventPort;
    for (host, hw) in [(Host::F103, f103::I2C1), (Host::F407, f407::I2C2)] {
        for address in [0, 0x52, 0x1a2, 0x27f, 0x3ff] {
            let b = hw.base;
            let irq = u32::from(hw.irq);
            let first = 0xf0 | ((address >> 8) << 1);
            let low = address & 255;
            let p = Route {
                hw,
                words: [
                    8_000_000,
                    8,
                    40,
                    9,
                    100_000,
                    crate::native::I2C_TEN | (1 << 31),
                ],
            };
            for (write, read) in [(true, false), (true, true), (false, true)] {
                let mut c = routed(core::slice::from_ref(&p));
                c.host = host;
                nvic(&mut c.io);
                let req = Transfer {
                    bus: Bus::I2c,
                    endpoint: address,
                    ..op(0, usize::from(read))
                };
                c.start(req, if write { &[0xab] } else { &[] }).unwrap();
                for sr in [SB, 8, ADDR] {
                    c.io.map.insert(b + 20, sr);
                    c.event(irq);
                }
                let mut expected = std::vec![first, low];
                if write {
                    for sr in [TXE, BTF] {
                        c.io.map.insert(b + 20, sr);
                        c.event(irq);
                    }
                    expected.push(0xab);
                }
                if read {
                    for sr in [SB, ADDR, RXNE] {
                        if sr == RXNE {
                            c.io.map.insert(b + 16, 0x81);
                        }
                        c.io.map.insert(b + 20, sr);
                        c.event(irq);
                    }
                    expected.push(first | 1);
                }
                let written =
                    c.io.trace
                        .iter()
                        .filter_map(|&(a, v)| (a == b + 16).then_some(v))
                        .collect::<Vec<_>>();
                assert_eq!(written, expected);
                assert_ne!(c.io.read(b) & STOP, 0);
                c.io.map.insert(b, 1);
                c.io.map.insert(b + 20, 0);
                assert_eq!(c.step().unwrap().unwrap(), &[0x81][..usize::from(read)]);
            }
        }
    }
}
#[test]
fn v2_uses_full_ten_bit_read_until_direction_changes_and_never_truncates() {
    use crate::silicon::{g474, h743};
    for hw in [g474::I2C2, h743::I2C4] {
        for address in [0, 0x52, 0x3ff] {
            let b = hw.base;
            let p = Route {
                hw,
                words: [16_000_000, 1, 100_000, 300, 300, crate::native::I2C_TEN],
            };
            let mut c = routed(core::slice::from_ref(&p));
            let req = Transfer {
                bus: Bus::I2c,
                endpoint: address,
                ..op(0, 1)
            };
            assert!(c.ten_bit(0));
            assert_eq!(
                c.start(
                    Transfer {
                        endpoint: 1024,
                        ..req
                    },
                    &[]
                ),
                Err(SsResult::Invalid)
            );
            assert!(c.io.trace.is_empty());
            for write in [false, true] {
                c.start(req, if write { &[1] } else { &[] }).unwrap();
                if write {
                    assert_eq!(c.io.read(b + 4), 0x0001_2800 | address);
                    c.io.map.insert(b + 24, 2);
                    assert_eq!(c.step(), Ok(None));
                    c.io.map.insert(b + 24, 64);
                    assert_eq!(c.step(), Ok(None));
                }
                assert_eq!(
                    c.io.read(b + 4),
                    0x0201_2c00 | address | (u32::from(write) << 12)
                );
                c.io.map.insert(b + 24, 36);
                c.io.map.insert(b + 36, 42);
                assert_eq!(c.step(), Ok(Some(&[42][..])));
            }
        }
    }
}

#[test]
fn v3_internal_select_tracks_ssm_even_without_gpio() {
    use crate::silicon::h743;
    let b = h743::SPI2.base;
    for (nss, expected) in [(1 << 26, 1 << 12), (1 << 29, 0)] {
        let routes = [Route {
            hw: h743::SPI2,
            words: [16_000_000, 7 << 16 | 7, nss | 1 << 22, 0, 0, 8 | 1 << 8],
        }];
        let mut c = routed(&routes);
        assert_eq!(c.io.map[&b], expected);
        for cancel in [true, false] {
            c.start(op(0, 1), &[0x42]).unwrap();
            assert_eq!(c.io.map[&b] & 0x1001, expected | 1);
            if cancel {
                c.abort().unwrap();
            } else {
                c.io.map.insert(b + 0x14, 2);
                assert_eq!(c.step(), Ok(None));
                c.io.map.insert(b + 0x14, 1);
                c.io.map.insert(b + 0x30, 0xa5);
                assert_eq!(c.step(), Ok(None));
                c.io.map.insert(b + 0x14, 0x1008);
                assert_eq!(c.step(), Ok(None));
                assert_eq!(c.step().unwrap().unwrap(), &[0xa5]);
            }
            assert_eq!(c.io.map[&b], expected);
        }
    }
}

#[test]
fn single_wire_interrupt_defers_rx_until_tc_and_recovers_to_receive() {
    use crate::silicon::*;
    use ss_driver::bus::EventPort;
    for hw in [
        f103::USART2,
        f407::UART4,
        g474::USART1,
        h743::UART8,
        c031::USART1,
        c071::USART1,
        g071::USART2,
    ] {
        let b = hw.base;
        let legacy = hw.ip == Ip::Uart1;
        let (sr, rx, tx, cr) = if legacy {
            (b, b + 4, b + 4, b + 12)
        } else {
            (b + 28, b + 36, b + 40, b)
        };
        let irq = u32::from(hw.irq);
        let p = Route {
            hw,
            words: [
                16_000_000,
                12,
                0,
                8,
                139,
                255 | (1 << 31) | crate::native::LINE,
            ],
        };
        let mut io = Model::default();
        io.map.insert(sr, 1 << 22);
        nvic(&mut io);
        p.init(&mut io).unwrap();
        let mut c =
            Controller::new(Host::Routed, io, &ROUTED).with_routes(core::slice::from_ref(&p));
        let req = Transfer {
            bus: Bus::UartIrq,
            ..op(0, 1)
        };
        if !legacy {
            assert_eq!(c.start(req, &[91]), Err(SsResult::WouldBlock));
            assert!(!c.armed());
            c.io.map.insert(sr, 1 << 21);
        }
        c.start(req, &[91]).unwrap();
        assert_eq!(c.io.map[&cr] & 0xec, 0x88);
        c.io.map.insert(sr, (1 << 21) | 128 | 64 | 32);
        c.event(irq);
        assert_eq!(c.io.map[&tx], 91);
        assert_eq!(c.received, 0);
        assert_eq!(c.io.map[&cr] & 0xec, 0x48);
        c.io.map.insert(sr, (1 << 21) | 64 | 32);
        c.event(irq);
        assert_eq!(c.received, 0);
        assert_eq!(c.io.map[&cr] & 0xec, 0x24);
        c.io.map.insert(rx, 17);
        c.io.map.insert(sr, (1 << 22) | 32);
        c.event(irq);
        assert_eq!(c.step(), Ok(Some(&[17][..])));
        assert_eq!(c.io.map[&cr] & 0xec, 4);
        c.io.map.insert(sr, 1 << 22);
        c.start(req, &[]).unwrap();
        c.abort().unwrap();
        assert_eq!(c.io.map[&cr] & 0xec, 4);
        assert!(!c.armed());
    }
}

#[test]
fn event_serial_duplex_keeps_early_input_distinct_and_waits_for_tc() {
    use crate::silicon::*;
    use ss_driver::bus::EventPort;
    for hw in [
        f103::USART1,
        f407::UART4,
        g474::USART3,
        h743::UART8,
        c071::USART1,
        g071::USART2,
    ] {
        let irq = u32::from(hw.irq);
        let legacy = hw.ip == Ip::Uart1;
        let b = hw.base;
        let (sr, rx, tx, cr) = if legacy {
            (b, b + 4, b + 4, b + 12)
        } else {
            (b + 28, b + 36, b + 40, b)
        };
        let p = Route {
            hw,
            words: [16_000_000, 12 | (1 << 12), 0, 0, 139, 511 | (1 << 31)],
        };
        let mut io = Model::default();
        io.map.insert(sr, 3 << 21);
        nvic(&mut io);
        p.init(&mut io).unwrap();
        let mut c =
            Controller::new(Host::Routed, io, &ROUTED).with_routes(core::slice::from_ref(&p));
        let req = Transfer {
            bus: Bus::UartIrq,
            ..op(0, 4)
        };
        assert_eq!(c.start(req, &[2, 2]), Err(SsResult::Invalid));
        assert_eq!(c.start(req, &[2]), Err(SsResult::Invalid));
        assert_eq!(c.start(req, &[0; 62]), Err(SsResult::Invalid));
        assert_eq!(
            c.start(
                Transfer {
                    bus: Bus::Uart,
                    ..req
                },
                &[1, 0]
            ),
            Err(SsResult::Invalid)
        );
        c.start(req, &[0xde, 1, 0xed, 0]).unwrap();
        assert_eq!(c.io.map[&cr] & 0xe0, 0xa0);
        for value in [0x11, 0x1ff] {
            c.io.map.insert(rx, value);
            c.io.map.insert(sr, 32);
            c.event(irq);
        }
        assert_eq!(c.io.map[&cr] & 0xe0, 128);
        c.io.map.insert(sr, 192);
        c.event(irq + 1);
        assert_eq!(c.sent, 0);
        c.event(irq);
        assert_eq!(c.io.map[&tx], 0x1de);
        c.event(irq);
        assert_eq!(c.io.map[&tx], 0xed);
        assert_eq!(c.io.map[&cr] & 0xe0, 64);
        assert_eq!(c.step(), Ok(None));
        c.event(irq);
        assert_eq!(c.io.map[&cr] & 0xe0, 0);
        assert_eq!(c.step(), Ok(Some(&[0x11, 0, 255, 1][..])));
        c.start(req, &[]).unwrap();
        c.io.map.insert(sr, 32 | 8);
        c.event(irq);
        assert_eq!(c.step(), Err(SsResult::Overflow));
        c.io.map.insert(sr, 3 << 21);
        c.abort().unwrap();
        assert!(!c.armed());
        c.start(Transfer { receive: 0, ..req }, &[42, 1]).unwrap();
        c.abort().unwrap();
        c.event(irq);
        assert_eq!(c.io.map[&cr] & 0xe0, 0);
        assert!(!c.armed());
    }
}

#[test]
fn fmp_preserves_the_other_syscfg_bits_and_filter_across_reinit() {
    use crate::silicon::*;
    for (hw, bank, index, reg, gate, bit) in [
        (g474::I2C3, 2, 2, g474::SYSCFG + 4, g474::USART1.enable, 0),
        (h743::I2C4, 3, 3, h743::SYSCFG + 4, h743::I2C4.enable, 1),
        (c031::I2C1, 1, 0, c031::SYSCFG, c031::USART1.enable, 0),
        (c071::I2C2, 1, 1, c071::SYSCFG, c071::USART1.enable, 0),
        (g071::I2C1, 1, 0, g071::SYSCFG, g071::USART1.enable, 0),
    ] {
        let flags = (bank << 6) | (index << 4) | 1;
        let mut p = Route {
            hw,
            words: [16_000_000, 0x00200707, 1_000_000, 120, 120, flags],
        };
        let mut io = Model::default();
        io.map.insert(reg, 0x8000);
        for _ in 0..2 {
            p.i2c_init(&mut io).unwrap();
            assert_eq!(
                io.map[&reg],
                0x8000 | (1 << (index + if bank == 3 { 0 } else { 20 }))
            );
            assert_eq!(io.map[&hw.base], 0x1101);
            assert_ne!(io.map[&gate] & (1 << bit), 0);
        }
        p.words[5] &= !15;
        assert_eq!(p.i2c_init(&mut io), Err(SsResult::Invalid));
        assert_eq!(io.map[&hw.base], 0);
    }
}

#[test]
fn i2c_filter_readback_and_recovery_use_the_right_register() {
    use crate::{native::I2C_FILTER, silicon::*};
    // F401/F411 share the v1 block address. FLTR is opt-in on those parts.
    for hw in [f407::I2C1, g474::I2C2, h743::I2C4, g071::I2C1] {
        let legacy = hw.ip == Ip::I2C1;
        for value in 0..32 {
            let b = hw.base;
            let addr = if legacy { b + 36 } else { b };
            let raw = if legacy { value } else { value << 8 };
            let control = I2C_FILTER | (value << 24);
            let words = if legacy {
                [16_000_000, 16, 80, 17, control | 100_000, 300]
            } else {
                [
                    16_000_000,
                    0x0f100101,
                    100_000,
                    1000,
                    control | 300,
                    value & 15,
                ]
            };
            let p = Route { hw, words };
            let mut io = Model::default();
            for _ in 0..2 {
                p.i2c_init(&mut io).unwrap();
                assert_eq!(io.map[&addr], if legacy { raw } else { raw | 1 });
                assert_eq!(io.map.contains_key(&(b + 36)), legacy);
            }
            io.sequence
                .insert(addr, [if raw == 0 { 0x101 } else { 0 }].into());
            assert_eq!(p.i2c_init(&mut io), Err(SsResult::Fault));
        }
    }
    let hw = g474::I2C1;
    let mut p = Route {
        hw,
        words: [
            64_000_000,
            0x00050303,
            1_000_000,
            40,
            I2C_FILTER | 40,
            2 << 6,
        ],
    };
    let mut io = Model::default();
    p.i2c_init(&mut io).unwrap();
    assert_eq!(io.map[&hw.base], 1);
    p.words[4] |= 3 << 24;
    assert_eq!(p.i2c_init(&mut io), Err(SsResult::Invalid));
    p.words[5] |= 3;
    p.i2c_init(&mut io).unwrap();
    assert_eq!(io.map[&hw.base], 0x301);
}

#[test]
fn idle_irq_delivers_complete_frames_before_the_limit_after_tc() {
    use crate::{native::IDLE, silicon::*};
    use ss_driver::bus::EventPort;
    for hw in [
        f103::USART1,
        f407::UART4,
        g474::USART3,
        h743::UART8,
        c031::USART1,
        c071::USART1,
        g071::USART2,
    ] {
        let irq = u32::from(hw.irq);
        let legacy = hw.ip == Ip::Uart1;
        let b = hw.base;
        let (sr, rx, cr) = if legacy {
            (b, b + 4, b + 12)
        } else {
            (b + 28, b + 36, b)
        };
        for width in [1, 2] {
            let p = Route {
                hw,
                words: [
                    16_000_000,
                    12 | if width == 2 { 1 << 12 } else { 0 },
                    0,
                    0,
                    139,
                    IDLE | (1 << 31) | if width == 2 { 511 } else { 255 },
                ],
            };
            for together in [true, false] {
                for frames in 1..64 / width {
                    let mut io = Model::default();
                    io.map.insert(sr, 3 << 21);
                    nvic(&mut io);
                    if legacy {
                        io.read_clear.insert(rx, (sr, 48));
                    } else {
                        io.w1c.insert(b + 32, sr);
                    }
                    p.init(&mut io).unwrap();
                    let mut c = Controller::new(Host::Routed, io, &ROUTED)
                        .with_routes(core::slice::from_ref(&p));
                    let req = Transfer {
                        bus: Bus::UartIrq,
                        ..op(0, 64 - width)
                    };
                    // Stale empty IDLE is discarded. The first active TXE can
                    // report IDLE with no data, never a zero-length completion.
                    c.io.map.insert(sr, 16);
                    c.start(req, &[7, 1][..width]).unwrap();
                    assert_eq!(c.io.read(sr) & 16, 0);
                    assert_eq!(c.io.read(cr) & 0xf0, 0xa0);
                    c.io.map.insert(sr, 16);
                    c.event(irq);
                    assert_eq!(c.step(), Ok(None));
                    for index in 0..frames {
                        let last = together && index + 1 == frames;
                        c.io.map.insert(rx, (index as u32 + 1) | 256);
                        c.io.map.insert(sr, if last { 48 } else { 32 });
                        c.event(irq);
                    }
                    if !together && frames * width < req.receive {
                        assert_eq!(c.io.read(cr) & 0xf0, 0xb0);
                        c.io.map.insert(sr, 16);
                        c.event(irq);
                    }
                    assert_eq!(c.io.read(cr) & 0xf0, 0x80);
                    assert_eq!(c.step(), Ok(None));
                    c.io.map.insert(sr, 192);
                    c.event(irq);
                    assert_eq!(c.io.read(cr) & 0xf0, 64);
                    assert_eq!(c.step(), Ok(None));
                    c.event(irq);
                    assert!(c.idle_prefix());
                    assert_eq!(c.io.read(cr) & 0xf0, 0);
                    let answer = c.step().unwrap().unwrap();
                    assert_eq!(answer.len(), width * frames);
                    for (i, word) in answer.chunks_exact(width).enumerate() {
                        assert_eq!(word[0], (i + 1) as u8);
                        if width == 2 {
                            assert_eq!(word[1], 1)
                        }
                    }
                }
            }
        }
    }
}

#[test]
fn idle_irq_errors_discard_prefix_and_cancel_masks_late_idle() {
    use crate::{native::IDLE, silicon::*};
    use ss_driver::bus::EventPort;
    for hw in [f407::USART1, h743::LPUART1] {
        let b = hw.base;
        let irq = u32::from(hw.irq);
        let (sr, rx, cr) = if hw.ip == Ip::Uart1 {
            (b, b + 4, b + 12)
        } else {
            (b + 28, b + 36, b)
        };
        let p = Route {
            hw,
            words: [
                16_000_000,
                12,
                0,
                0,
                if hw.ip == Ip::Uart1 { 139 } else { 35_556 },
                IDLE | 255 | (1 << 31),
            ],
        };
        let mut io = Model::default();
        io.map.insert(sr, 3 << 21);
        nvic(&mut io);
        p.init(&mut io).unwrap();
        let mut c =
            Controller::new(Host::Routed, io, &ROUTED).with_routes(core::slice::from_ref(&p));
        let req = Transfer {
            bus: Bus::UartIrq,
            ..op(0, 10)
        };
        for fault in [1, 2, 4, 8, 0] {
            c.start(req, &[]).unwrap();
            c.io.map.insert(rx, 42);
            c.io.map.insert(sr, 32);
            c.event(irq);
            assert_eq!(c.io.read(cr) & 0xf0, 48);
            if fault != 0 {
                c.io.map.insert(sr, 16 | 32 | fault);
                c.event(irq);
                assert_eq!(
                    c.step(),
                    Err(if fault == 8 {
                        SsResult::Overflow
                    } else {
                        SsResult::Io
                    })
                );
                assert!(!c.idle_prefix());
            }
            c.io.map.insert(sr, 3 << 21);
            c.abort().unwrap();
            c.io.map.insert(sr, 16);
            c.event(irq);
            assert_eq!(c.io.read(cr) & 0xf0, 0);
            assert!(!c.armed());
            c.io.map.insert(sr, 3 << 21);
        }
        c.start(req, &[]).unwrap();
        c.io.map.insert(rx, 23);
        c.io.map.insert(sr, 48);
        c.event(irq);
        assert_eq!(c.step(), Ok(Some(&[23][..])));
    }
}

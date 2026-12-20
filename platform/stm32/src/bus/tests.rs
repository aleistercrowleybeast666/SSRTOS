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

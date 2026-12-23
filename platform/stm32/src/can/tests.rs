use super::*;
use crate::model::Model;
use std_support::vec;
extern crate std as std_support;
fn plan(ip: u8) -> Plan {
    [
        2,
        ip.into(),
        EXTERNAL | AUTO,
        0x3c00,
        0x301,
        0,
        10,
        0,
        0x123,
        0x7ff,
        0,
        EXTENDED | 0x13579,
        0x1fff_ffff,
        1,
        2,
        16_000_000,
    ]
}
fn bx_model() -> Model {
    let mut io = Model::default();
    let b = silicon::f407::CAN1.base;
    io.map.insert(b + 8, 7 << 26);
    io.sequence.insert(b + 4, vec![1, 0].into());
    io.w1c.insert(b + 8, b + 8);
    for fifo in [12, 16] {
        io.w1c.insert(b + fifo, b + fifo);
    }
    io
}
#[test]
fn bxcan_nart_filter_fifo_and_mailbox_selection() {
    let b = silicon::f407::CAN1.base;
    for auto in [false, true] {
        let mut p = plan(BX);
        if !auto {
            p[2] &= !AUTO
        }
        let mut io = bx_model();
        Controller::<_, BX>::new(&mut io, &p).enable().unwrap();
        assert_eq!(io.map[&b] & 16 == 0, auto);
        assert_eq!(io.map[&(b + 0x240)], 0x123 << 21);
        assert_eq!(io.map[&(b + 0x244)], (0x7ff << 21) | 6);
        assert_eq!(io.map[&(b + 0x248)], (0x13579 << 3) | 4);
        assert_eq!(io.map[&(b + 0x24c)], 0xffff_fffe);
        assert_eq!(io.map[&(b + 0x214)] & 3, 2);
        let mut frame = Frame {
            id: EXTENDED | 0x13579,
            length: 5,
            ..Frame::EMPTY
        };
        frame.data.fill(0xaa);
        let mut can = Controller::<_, BX>::new(&mut io, &p);
        assert_eq!(can.submit(&frame, 7), Err(SsResult::WouldBlock));
        assert_eq!(can.submit(&frame, 3), Ok(2));
        assert_eq!(can.io.map[&(b + 0x1a0)], (0x13579 << 3) | 5);
        assert_eq!(can.io.map[&(b + 0x1ac)], 0xaa);
        can.abort(5);
        assert_eq!(can.io.trace.last(), Some(&(b + 8, 0x0080_0080)));
        for (bits, expected) in [
            (1, Sample::Cancelled),
            (3, Sample::Sent),
            (5, Sample::Arbitration),
            (9, Sample::Error),
            (0, Sample::Pending),
        ] {
            can.io.map.insert(b + 8, (7 << 26) | (bits << 16));
            assert_eq!(can.sample(2), expected);
        }
        can.io.map.insert(b + 16, 1);
        can.io.map.insert(b + 0x1c0, (0x13579 << 3) | 4);
        can.io.map.insert(b + 0x1c4, 5);
        can.io.map.insert(b + 0x1c8, 0xaaaa_aaaa);
        can.io.map.insert(b + 0x1cc, 0xffff_ffaa);
        let n = can.io.writes;
        assert_eq!(
            can.receive(1, |_| Err(SsResult::Denied)),
            Err(SsResult::Denied)
        );
        assert_eq!(can.io.writes, n);
        frame.data[5..].fill(0);
        assert_eq!(can.receive(1, |_| Ok(())), Ok(frame));
        assert_eq!(can.io.trace.last(), Some(&(b + 16, 32)));
    }
}
fn fd_variant<const IP: u8>(b: u32, ram: u32, rx1: u32, txp: u32, bo: u32) {
    for auto in [true, false] {
        let mut p = plan(IP);
        p[2] |= FLEX | FAST;
        if !auto {
            p[2] &= !AUTO;
        }
        let mut io = Model::default();
        io.w1c.insert(b + 0x50, b + 0x50);
        let mut can = Controller::<_, IP>::new(&mut io, &p);
        can.enable().unwrap();
        assert_eq!(can.io.map[&(b + 0x18)] & 64 == 0, auto);
        assert_eq!(can.io.map[&(b + 0x18)] & 0x300, 0x300);
        assert_eq!(can.io.map[&(b + 0x0c)], p[4]);
        assert_eq!(
            can.io.map[&ram],
            (2 << 30) | (1 << 27) | (0x123 << 16) | 0x7ff
        );
        assert_eq!(can.io.map[&(ram + 112)], (2 << 29) | 0x13579);
        assert_eq!(can.io.map[&(ram + 116)], (2 << 30) | 0x1fff_ffff);
        if IP == RAM {
            assert_eq!(can.io.map[&(b + 0xb0)], (3 << 16) | 392);
            assert_eq!(can.io.map[&(b + 0x88)], (1 << 16) | 112);
        } else {
            assert_eq!(can.io.map[&(b + 0x80)], 0x101002b);
        }
        let mut frame = Frame {
            id: EXTENDED | 0x13579,
            length: 64,
            flags: FD | BRS,
            ..Frame::EMPTY
        };
        for i in 0..64 {
            frame.data[i] = i as u8
        }
        can.io.map.insert(b + 0xc4, 2 << 16);
        assert_eq!(can.submit(&frame, 4), Err(SsResult::WouldBlock));
        assert_eq!(can.submit(&frame, 0), Ok(2));
        let ptr = ram + 632 + 144;
        assert_eq!(can.io.map[&ptr], (1 << 30) | 0x13579);
        assert_eq!(can.io.map[&(ptr + 4)], 0x3f0000);
        assert_eq!(can.io.map[&(ptr + 68)], 0x3f3e3d3c);
        assert_eq!(can.io.map[&(b + txp + 4)], 4);
        for (pending, sent, cancelled, expected) in [
            (4, 4, 4, Sample::Pending),
            (0, 4, 4, Sample::Sent),
            (0, 0, 4, Sample::Indeterminate),
            (0, 0, 0, Sample::Pending),
        ] {
            can.io.map.insert(b + txp, pending);
            can.io.map.insert(b + txp + 12, sent);
            can.io.map.insert(b + txp + 16, cancelled);
            assert_eq!(can.sample(2), expected);
        }
        can.io.map.insert(b + rx1, 0x101);
        for n in (0..72).step_by(4) {
            let tx = can.io.map[&(ptr + n)];
            can.io.map.insert(ram + 392 + 72 + n, tx);
        }
        let n = can.io.writes;
        assert_eq!(
            can.receive(1, |_| Err(SsResult::Denied)),
            Err(SsResult::Denied)
        );
        assert_eq!(can.io.writes, n);
        assert_eq!(can.receive(1, |_| Ok(())), Ok(frame));
        assert_eq!(can.io.trace.last(), Some(&(b + rx1 + 4, 1)));
        can.io.map.insert(b + 0x50, 1 << bo);
        assert!(can.bus_off());
        can.abort(6);
        assert_eq!(can.io.trace.last(), Some(&(b + txp + 8, 6)));
        assert_eq!(can.retire(), Err(SsResult::State));
        can.io.map.insert(b + rx1, 0);
        can.retire().unwrap();
        assert_eq!(can.io.map[&(b + 0x18)] & 3, 3);
    }
}
#[test]
fn fixed_ram_and_configurable_ram_use_different_registers() {
    fd_variant::<FIXED>(0x40006400, 0x4000a400, 0x98, 0xc8, 19);
    fd_variant::<RAM>(0x4000a000, 0x4000ac00, 0xb4, 0xcc, 25);
}
#[test]
fn reject_illegal_frame_and_mode_before_mmio() {
    let mut io = Model::default();
    let mut p = plan(BX);
    p[2] |= FAST;
    let mut c = Controller::<_, BX>::new(&mut io, &p);
    assert_eq!(c.enable(), Err(SsResult::Invalid));
    let mut frame = Frame {
        length: 9,
        ..Frame::EMPTY
    };
    assert_eq!(c.submit(&frame, 0), Err(SsResult::Invalid));
    frame.flags = FD;
    assert_eq!(c.submit(&frame, 0), Err(SsResult::Invalid));
    assert_eq!((io.reads, io.writes), (0, 0));
}

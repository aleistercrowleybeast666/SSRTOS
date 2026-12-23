//! Behavioral model for the *digital* contract only. Emulates W1C, FIFO
//! popping, endpoint enable/NAK, the global NAK handshake and disconnect.
//! It does not model the analog PHY, packets on D+/D-, or host scheduling.
extern crate std;
use super::*;
use crate::{
    silicon::{f407, h743},
    usb::Session,
};
use std::{
    collections::{BTreeMap, VecDeque},
    vec::Vec,
};
const OWNER: (u16, u8) = (1, 2);

#[derive(Default)]
struct Io {
    b: u32,
    regs: BTreeMap<u32, u32>,
    pop: VecDeque<u32>,
    rx: VecDeque<u32>,
    tx: Vec<(u32, u32)>,
    stuck: bool,
    bad_flush: bool,
    power_ready: bool,
    time: u32,
    halt: bool,
}
impl Io {
    fn board<const H: bool>() -> Self {
        let mut io = Self {
            b: base::<H>(),
            power_ready: true,
            time: 0xffff_0000,
            ..Self::default()
        };
        if H {
            io.write(h743::RCC + 0x54, 2 << 20)
        } else {
            io.write(f407::RCC, 1 << 25);
            io.write(f407::RCC + 4, 1 << 22)
        }
        io.regs.insert(io.b + RESET_CTL, 1 << 31);
        for n in 0..3 {
            io.regs.insert(input(io.b, n) + 0x18, 32);
        }
        io
    }
    fn raise(&mut self, flag: u32) {
        *self.regs.entry(self.b + STATUS).or_default() |= flag
    }
    fn xfr(&mut self, ep: u32, kind: u32, data: &[u8]) {
        self.pop
            .push_back(ep | ((data.len() as u32) << 4) | kind << 17);
        for chunk in data.chunks(4) {
            let mut w = [0; 4];
            w[..chunk.len()].copy_from_slice(chunk);
            self.rx.push_back(u32::from_le_bytes(w));
        }
    }
    fn done(&mut self, r: u32, flags: u32) {
        *self.regs.entry(r).or_default() &= !ENABLE;
        *self.regs.entry(r + 8).or_default() |= flags;
    }
}
impl Access for Io {
    fn read_half(&mut self, _: u32) -> u16 {
        panic!()
    }
    fn write_half(&mut self, _: u32, _: u16) {
        panic!()
    }
}
impl Registers for Io {
    fn fence(&mut self) {}
    fn read_byte(&mut self, _: u32) -> u8 {
        panic!()
    }
    fn write_byte(&mut self, _: u32, _: u8) {
        panic!()
    }
    fn read(&mut self, a: u32) -> u32 {
        if a == ss_arm::cycles::CYCCNT {
            self.time = self.time.wrapping_add(128_000);
            return self.time;
        }
        let mut value = self.regs.get(&a).copied().unwrap_or(0);
        if a == self.b + STATUS && !self.pop.is_empty() {
            value |= RX_LEVEL
        }
        if a == self.b + RX_POP {
            return self.pop.pop_front().unwrap();
        }
        if a == fifo(self.b, 0) {
            return self.rx.pop_front().unwrap();
        }
        value
    }
    fn write(&mut self, a: u32, mut v: u32) {
        let b = self.b;
        if a == b + RESET_CTL {
            if self.bad_flush && v & 0x30 != 0 {
                self.regs.insert(a, v);
                return;
            }
            if v & ALL_RX != 0 {
                self.pop.clear();
                self.rx.clear()
            }
            v = 1 << 31;
        }
        if a == 0x5802_480c && self.power_ready && v & (1 << 25) != 0 {
            v |= 1 << 26;
        }
        if a == b + STATUS || (0..3).any(|n| a == input(b, n) + 8 || a == output(b, n) + 8) {
            *self.regs.entry(a).or_default() &= !v;
            return;
        }
        if a == b + DCTL {
            if self.stuck && v & DISCONNECT != 0 {
                return;
            }
            if v & (1 << 9) != 0 {
                self.raise(1 << 7);
            }
            if v & (1 << 10) != 0 {
                *self.regs.entry(b + STATUS).or_default() &= !(1 << 7);
            }
            v &= !0x780;
        }
        for n in 0..3 {
            if a == fifo(b, n) {
                self.tx.push((n, v));
                return;
            }
            if a == input(b, n) || a == output(b, n) {
                if v & DISABLE != 0 && !self.halt {
                    v &= !ENABLE
                }
                v &= !(NAK | CLEAR_NAK | DISABLE | DATA0)
            }
        }
        self.regs.insert(a, v);
    }
}
const F4: u32 = (168 << 12) | 6;
const H7: u32 = (400 << 12) | (2 << 8) | 6;
fn linked<const H: bool>() -> (Io, Session<Device<H>>) {
    let mut io = Io::board::<H>();
    let b = io.b;
    prepare::<H>(&mut io, if H { H7 } else { F4 }).unwrap();
    let mut s = Session::from_port(Device::<H>::new());
    assert_ne!(io.read(b + DCTL) & DISCONNECT, 0);
    assert_eq!(io.read(b + 0x24), 128);
    s.control(&mut io, OWNER, Command::Attach, 0).unwrap();
    assert_eq!(s.write(&mut io, OWNER, 128, &[]), Err(SsResult::State));
    io.raise(RESET);
    assert_eq!(s.control(&mut io, OWNER, Command::Poll, 0), Ok(wire::RESET));
    s.control(&mut io, OWNER, Command::BusReset, 0).unwrap();
    (io, s)
}
fn configured<const H: bool>() -> (Io, Session<Device<H>>) {
    let (mut io, mut s) = linked::<H>();
    let b = io.b;
    io.raise(ENUM_DONE);
    io.regs.insert(b + 0x808, 6);
    assert_eq!(s.control(&mut io, OWNER, Command::Poll, 0), Ok(0));
    assert_eq!(
        s.control(&mut io, OWNER, Command::Configure, 1),
        Err(SsResult::State)
    );
    s.control(&mut io, OWNER, Command::SetAddress, 7).unwrap();
    s.control(&mut io, OWNER, Command::Configure, 1).unwrap();
    (io, s)
}
#[test]
fn gates_pll_power_and_both_fifo_plans_are_checked() {
    for invalid in [0, 1, 0x310, 0x400, 0x40, 12 << 12 | 6] {
        let mut io = Io::board::<false>();
        assert!(prepare::<false>(&mut io, invalid).is_err())
    }
    let mut io = Io::board::<true>();
    io.power_ready = false;
    assert_eq!(prepare::<true>(&mut io, H7 | 16), Err(SsResult::Timeout));
    assert_eq!(prepare::<true>(&mut io, H7), Err(SsResult::State));
    io.power_ready = true;
    prepare::<true>(&mut io, H7 | 16).unwrap();
    assert_eq!(io.read(0x5802_480c) >> 24, 7);
    assert_eq!(
        prepare::<true>(&mut io, H7 ^ (3 << 8)),
        Err(SsResult::State)
    );
    let mut f = Io::board::<false>();
    f.write(f407::RCC + 4, 0);
    assert_eq!(prepare::<false>(&mut f, F4), Err(SsResult::State))
}
#[test]
fn ep0_setup_interrupts_old_control_transfer_and_keeps_short_reads_pending() {
    let (mut io, mut s) = linked::<false>();
    let b = io.b;
    let packet = [0, 5, 7, 0, 0, 0, 0, 0];
    s.write(&mut io, OWNER, 128, &[3]).unwrap();
    io.xfr(0, 6, &packet);
    assert_eq!(s.control(&mut io, OWNER, Command::Poll, 0), Ok(0));
    io.xfr(0, 4, &[]);
    io.done(output(b, 0), SETUP_DONE | DONE);
    assert_eq!(s.control(&mut io, OWNER, Command::Poll, 0), Ok(wire::SETUP));
    assert_eq!(
        s.read(&mut io, OWNER, 0, &mut [0; 7]),
        Err(SsResult::Overflow)
    );
    assert_eq!(s.control(&mut io, OWNER, Command::Poll, 0), Ok(wire::SETUP));
    let mut data = [0; 8];
    assert_eq!(s.read(&mut io, OWNER, 0, &mut data), Ok(8));
    assert_eq!(data, packet);
    s.write(&mut io, OWNER, 128, &[]).unwrap();
    assert_eq!(
        s.control(&mut io, OWNER, Command::SetAddress, 7),
        Err(SsResult::State)
    );
    io.done(input(b, 0), DONE);
    assert_eq!(s.control(&mut io, OWNER, Command::Poll, 0), Ok(1 << 8));
    s.control(&mut io, OWNER, Command::SetAddress, 7).unwrap();
    assert_eq!(io.read(b + DCFG) >> 4 & 127, 7);
}

#[test]
fn bulk_packets_zero_to_full_and_little_endian_tail() {
    let (mut io, mut s) = configured::<true>();
    let b = io.b;
    let mut data = [0u8; 64];
    for (i, v) in data.iter_mut().enumerate() {
        *v = i as u8 ^ 0x98
    }
    for n in 0..=64 {
        io.xfr(2, 2, &data[..n]);
        io.done(output(b, 2), DONE);
        assert_eq!(s.control(&mut io, OWNER, Command::Poll, 0), Ok(4));
        let mut out = [0x77; 64];
        assert_eq!(s.read(&mut io, OWNER, 2, &mut out), Ok(n));
        assert_eq!(out[..n], data[..n]);
        assert!(out[n..].iter().all(|&v| v == 0x77));
        assert_eq!(
            s.read(&mut io, OWNER, 2, &mut out),
            Err(SsResult::WouldBlock)
        );
        io.tx.clear();
        s.write(&mut io, OWNER, 0x82, &data[..n]).unwrap();
        assert_eq!(
            s.write(&mut io, OWNER, 0x82, &[]),
            Err(SsResult::WouldBlock)
        );
        assert_eq!(io.read(input(b, 2) + 0x10), ONE_PACKET | n as u32);
        let packed = io
            .tx
            .iter()
            .flat_map(|&(ep, w)| {
                assert_eq!(ep, 2);
                w.to_le_bytes()
            })
            .collect::<Vec<_>>();
        assert_eq!(packed[..n], data[..n]);
        assert!(packed[n..].iter().all(|&x| x == 0));
        io.done(input(b, 2), DONE);
        assert_eq!(s.control(&mut io, OWNER, Command::Poll, 0), Ok(1 << 10));
        assert_eq!(s.control(&mut io, OWNER, Command::Poll, 0), Ok(0));
    }
    assert_eq!(
        s.write(&mut io, OWNER, 129, &[0; 9]),
        Err(SsResult::Overflow)
    );
    assert_eq!(
        s.write(&mut io, OWNER, 130, &[0; 65]),
        Err(SsResult::Overflow)
    );
    assert_eq!(s.write(&mut io, OWNER, 2, &[]), Err(SsResult::Invalid));
}
#[test]
fn suspend_stall_reset_deconfigure_and_resume() {
    let (mut io, mut s) = configured::<false>();
    let b = io.b;
    for cmd in [Command::Stall, Command::Unstall] {
        s.control(&mut io, OWNER, cmd, 130).unwrap();
        assert_eq!(
            s.control(&mut io, OWNER, Command::Stalled, 130),
            Ok((cmd == Command::Stall) as u32)
        );
    }
    io.raise(SUSPEND);
    assert_eq!(
        s.control(&mut io, OWNER, Command::Poll, 0),
        Ok(wire::SUSPEND)
    );
    s.control(&mut io, OWNER, Command::Suspend, 0).unwrap();
    assert_eq!(s.write(&mut io, OWNER, 129, &[]), Err(SsResult::State));
    io.raise(RESUME);
    assert_eq!(
        s.control(&mut io, OWNER, Command::Poll, 0),
        Ok(wire::RESUME)
    );
    s.control(&mut io, OWNER, Command::Resume, 0).unwrap();
    s.write(&mut io, OWNER, 129, &[]).unwrap();
    s.control(&mut io, OWNER, Command::Configure, 0).unwrap();
    assert_eq!(io.read(output(b, 2)) & ACTIVE, 0);
    s.control(&mut io, OWNER, Command::Configure, 1).unwrap();
    io.xfr(2, 2, &[5]);
    io.done(output(b, 2), DONE);
    assert_eq!(s.control(&mut io, OWNER, Command::Poll, 0), Ok(4));
    io.raise(RESET | RESUME);
    s.control(&mut io, OWNER, Command::BusReset, 0).unwrap();
    s.control(&mut io, OWNER, Command::SetAddress, 4).unwrap();
    s.control(&mut io, OWNER, Command::Configure, 1).unwrap();
    assert_eq!(
        s.read(&mut io, OWNER, 2, &mut [0; 4]),
        Err(SsResult::WouldBlock)
    );
}
#[test]
fn unknown_endpoint_broken_rx_and_unconfirmed_detach_never_transfer_ownership() {
    let (mut io, mut s) = configured::<true>();
    let other = (1, 3);
    assert_eq!(s.write(&mut io, other, 128, &[]), Err(SsResult::Denied));
    for (ep, size, status) in [(15, 0, 2), (2, 65, 2), (2, 8, 6), (0, 7, 6), (0, 0, 15)] {
        io.xfr(ep, status, &[7; 65][..size]);
        assert_eq!(
            s.control(&mut io, OWNER, Command::Poll, 0),
            Err(SsResult::Io)
        );
        assert_eq!(s.write(&mut io, OWNER, 128, &[]), Err(SsResult::State));
        io.raise(RESET);
        s.control(&mut io, OWNER, Command::BusReset, 0).unwrap();
    }
    s.write(&mut io, OWNER, 128, &[1, 2, 3]).unwrap();
    s.revoke(&mut io, 1, Some(3)).unwrap();
    assert!(s.pending(1, None));
    io.stuck = true;
    assert_eq!(s.revoke(&mut io, 1, None), Err(SsResult::Io));
    io.stuck = false;
    io.halt = true;
    assert_eq!(s.revoke(&mut io, 1, None), Err(SsResult::Timeout));
    io.halt = false;
    io.bad_flush = true;
    assert_eq!(s.revoke(&mut io, 1, None), Err(SsResult::Timeout));
    assert_eq!(
        s.control(&mut io, other, Command::Attach, 0),
        Err(SsResult::Busy)
    );
    assert_eq!(
        s.control(&mut io, OWNER, Command::Poll, 0),
        Err(SsResult::Io)
    );
    io.bad_flush = false;
    s.revoke(&mut io, 1, None).unwrap();
    assert!(!s.pending(1, None));
    s.control(&mut io, other, Command::Attach, 0).unwrap();
    assert_eq!(
        s.read(&mut io, other, 0, &mut [0; 64]),
        Err(SsResult::State)
    )
}

//! Minimal PMA model. Emulates toggle-on-one and clear-on-zero, USB reset,
//! completion flags and halfword-only accesses, not the analog PHY.
use super::*;

struct Model {
    reg: [u16; 48],
    pma: [u16; 512],
    detach_stuck: bool,
}
impl Default for Model {
    fn default() -> Self {
        Self {
            reg: [0; 48],
            pma: [0; 512],
            detach_stuck: false,
        }
    }
}
impl Registers for Model {
    fn read(&mut self, _: u32) -> u32 {
        panic!("word read")
    }
    fn write(&mut self, _: u32, _: u32) {
        panic!("word write")
    }
    fn read_byte(&mut self, _: u32) -> u8 {
        panic!("byte read")
    }
    fn write_byte(&mut self, _: u32, _: u8) {
        panic!("byte write")
    }
    fn fence(&mut self) {}
}
impl Model {
    fn at(&mut self, addr: u32) -> &mut u16 {
        assert_eq!(addr % 2, 0);
        if addr >= PMA {
            &mut self.pma[((addr - PMA) / 2) as usize]
        } else {
            &mut self.reg[((addr - BASE) / 2) as usize]
        }
    }
    fn host_reset(&mut self) {
        *self.at(ISTR) |= RESET;
    }
    fn out(&mut self, ep: Endpoint, buf: &[u8], setup: bool) {
        assert_eq!(self.read_half(ep.reg()) & STAT_RX, VALID << 12);
        assert_eq!(self.read_half(ep.table() + 6), RX64);
        assert!(buf.len() <= 64);
        *self.at(ep.reg()) = self.read_half(ep.reg()) & !(STAT_RX | SETUP)
            | CTR_RX
            | NAK << 12
            | if setup { SETUP } else { 0 };
        let start = PMA + u32::from(self.read_half(ep.table() + 4));
        for (i, chunk) in buf.chunks(2).enumerate() {
            *self.at(start + 2 * i as u32) =
                u16::from_le_bytes([chunk[0], chunk.get(1).copied().unwrap_or(0)]);
        }
        *self.at(ep.table() + 6) |= buf.len() as u16;
    }
    fn sent(&mut self, ep: Endpoint, expected: &[u8]) {
        assert_eq!(self.read_half(ep.reg()) & STAT_TX, VALID << 4);
        assert_eq!(self.read_half(ep.table() + 2), expected.len() as u16);
        let start = PMA + u32::from(self.read_half(ep.table()));
        for (i, chunk) in expected.chunks(2).enumerate() {
            assert_eq!(
                self.read_half(start + 2 * i as u32),
                u16::from_le_bytes([chunk[0], chunk.get(1).copied().unwrap_or(0)])
            );
        }
        *self.at(ep.reg()) = self.read_half(ep.reg()) & !STAT_TX | CTR_TX | NAK << 4;
    }
}
impl Access for Model {
    fn read_half(&mut self, a: u32) -> u16 {
        *self.at(a)
    }
    fn write_half(&mut self, a: u32, v: u16) {
        if a == BCDR && v == 0 && self.detach_stuck {
            return;
        }
        if a == CNTR && v & 1 != 0 {
            self.reg[..16].fill(0);
        }
        let old = self.read_half(a);
        *self.at(a) = match a {
            ISTR => old & v,
            x if (BASE..BASE + 32).contains(&x) => {
                assert_eq!(x % 4, 0);
                ((old ^ v) & TOGGLES)
                    | (v & RW)
                    | (old & v & (CTR_RX | CTR_TX))
                    | (if old & v & CTR_RX != 0 {
                        old & SETUP
                    } else {
                        0
                    })
            }
            _ => v,
        };
    }
}

const OWNER: (u16, u8) = (4, 7);

#[test]
fn owner_retained_until_detach_observed() {
    use Command::*;
    let mut bus = Session::new();
    let mut m = Model::default();
    prepare(&mut m).unwrap();
    assert_eq!(
        bus.control(&mut m, OWNER, Attach, 1),
        Err(SsResult::Invalid)
    );
    assert!(!bus.pending(4, None));
    assert_eq!(bus.control(&mut m, OWNER, Attach, 0), Ok(0));
    assert_eq!(bus.control(&mut m, OWNER, Attach, 0), Err(SsResult::Busy));
    for caller in [(4, 1), (5, 7)] {
        assert_eq!(
            bus.control(&mut m, caller, Detach, 0),
            Err(SsResult::Denied)
        );
        assert_eq!(bus.write(&mut m, caller, 0x80, &[]), Err(SsResult::Denied));
        assert_eq!(bus.read(&mut m, caller, 0, &mut []), Err(SsResult::Denied));
        bus.revoke(&mut m, caller.0, Some(caller.1)).unwrap();
    }
    assert!(bus.pending(4, Some(7)));
    m.detach_stuck = true;
    assert_eq!(bus.revoke(&mut m, 4, None), Err(SsResult::Io));
    assert!(bus.pending(4, None));
    assert_eq!(bus.control(&mut m, OWNER, Poll, 0), Err(SsResult::Io));
    assert_eq!(bus.control(&mut m, OWNER, Attach, 0), Err(SsResult::Busy));
    m.detach_stuck = false;
    bus.revoke(&mut m, 4, Some(7)).unwrap();
    assert!(!bus.pending(4, None));
    bus.control(&mut m, (4, 8), Attach, 0).unwrap();
    assert_eq!(
        bus.read(&mut m, (4, 8), 2, &mut [0; 64]),
        Err(SsResult::State)
    );
}

#[test]
fn enumerate_short_packets_backpressure_and_reset() {
    use Command::*;
    let mut bus = Session::new();
    let mut m = Model::default();
    prepare(&mut m).unwrap();
    bus.control(&mut m, OWNER, Attach, 0).unwrap();
    assert!(bus.control(&mut m, OWNER, BusReset, 0).is_err());
    m.host_reset();
    assert_eq!(bus.control(&mut m, OWNER, Poll, 0), Ok(wire::RESET));
    bus.control(&mut m, OWNER, BusReset, 0).unwrap();
    assert_eq!(
        bus.control(&mut m, OWNER, Configure, 1),
        Err(SsResult::State)
    );
    let setup = [0, 5, 7, 0, 0, 0, 0, 0];
    m.out(CONTROL, &setup, true);
    assert_eq!(bus.control(&mut m, OWNER, Poll, 0), Ok(wire::SETUP));
    let mut buf = [0xa5; 64];
    assert_eq!(bus.read(&mut m, OWNER, 0, &mut buf), Ok(8));
    assert_eq!(&buf[..8], &setup);
    bus.write(&mut m, OWNER, 0x80, &[]).unwrap();
    m.sent(CONTROL, &[]);
    assert_eq!(bus.control(&mut m, OWNER, Poll, 0), Ok(1 << 8));
    bus.control(&mut m, OWNER, SetAddress, 7).unwrap();
    bus.control(&mut m, OWNER, Configure, 1).unwrap();
    assert_eq!(
        bus.write(&mut m, OWNER, 0x81, &[0; 9]),
        Err(SsResult::Overflow)
    );
    assert_eq!(
        bus.write(&mut m, OWNER, 0x82, &[0; 65]),
        Err(SsResult::Overflow)
    );
    for n in 0..=64 {
        let data = [0x56; 64];
        bus.write(&mut m, OWNER, 0x82, &data[..n]).unwrap();
        assert_eq!(
            bus.write(&mut m, OWNER, 0x82, &[]),
            Err(SsResult::WouldBlock)
        );
        m.out(BULK, &data[..n], false);
        m.sent(BULK, &data[..n]);
        assert_eq!(bus.control(&mut m, OWNER, Poll, 0), Ok(0x404));
        assert_eq!(bus.control(&mut m, OWNER, Poll, 0), Ok(4));
        buf.fill(0xa5);
        if n > 0 {
            assert_eq!(
                bus.read(&mut m, OWNER, 2, &mut buf[..n - 1]),
                Err(SsResult::Overflow)
            );
        }
        assert_eq!(bus.read(&mut m, OWNER, 2, &mut buf), Ok(n));
        assert_eq!(&buf[..n], &data[..n]);
        assert!(buf[n..].iter().all(|&b| b == 0xa5));
        assert_eq!(
            bus.read(&mut m, OWNER, 2, &mut buf),
            Err(SsResult::WouldBlock)
        );
    }
    bus.control(&mut m, OWNER, Stall, 0x82).unwrap();
    assert_eq!(bus.control(&mut m, OWNER, Stalled, 0x82), Ok(1));
    bus.control(&mut m, OWNER, Unstall, 0x82).unwrap();
    *m.at(ISTR) |= SUSP;
    assert_eq!(bus.control(&mut m, OWNER, Poll, 0), Ok(wire::SUSPEND));
    bus.control(&mut m, OWNER, Suspend, 0).unwrap();
    assert_eq!(bus.write(&mut m, OWNER, 0x82, &[1]), Err(SsResult::State));
    *m.at(ISTR) |= WKUP;
    assert_eq!(bus.control(&mut m, OWNER, Poll, 0), Ok(wire::RESUME));
    bus.control(&mut m, OWNER, Resume, 0).unwrap();
    bus.write(&mut m, OWNER, 0x82, &[1]).unwrap();
    m.out(BULK, &[9], false);
    m.host_reset();
    assert_eq!(
        bus.read(&mut m, OWNER, 2, &mut buf),
        Err(SsResult::WouldBlock)
    );
    bus.control(&mut m, OWNER, BusReset, 0).unwrap();
    assert_eq!(bus.read(&mut m, OWNER, 2, &mut buf), Err(SsResult::State));
    assert_eq!(bus.control(&mut m, OWNER, Poll, 0), Ok(0));
}

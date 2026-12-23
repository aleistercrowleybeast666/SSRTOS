//! STM32G474 full-speed device, polling, single-buffered packet memory.
//! Only the CDC endpoint layout is available. Neither PMA addresses nor
//! register masks are derived from packet data or supplied by applications.
use super::{
    g474::{APB1, RCC},
    ip, Registers,
};
use ss_core::{
    usb::{self as wire, Command},
    Ss, SsResult,
};

const CRS: u32 = 0x4000_2000;
const BASE: u32 = 0x4000_5c00;
const PMA: u32 = 0x4000_6000;
const CNTR: u32 = BASE + 0x40;
const ISTR: u32 = BASE + 0x44;
const DADDR: u32 = BASE + 0x4c;
const BTABLE: u32 = BASE + 0x50;
const BCDR: u32 = BASE + 0x58;
const DPPU: u16 = 1 << 15;
const FSUSP: u16 = 1 << 3;
const EF: u16 = 1 << 7;
const ERRORS: u16 = (1 << 14) | (1 << 13);
const WKUP: u16 = 1 << 12;
const SUSP: u16 = 1 << 11;
const RESET: u16 = 1 << 10;

const CTR_RX: u16 = 1 << 15;
const DTOG_RX: u16 = 1 << 14;
const STAT_RX: u16 = 3 << 12;
const SETUP: u16 = 1 << 11;
const CTR_TX: u16 = 1 << 7;
const DTOG_TX: u16 = 1 << 6;
const STAT_TX: u16 = 3 << 4;
const RW: u16 = 0x070f; // EP_TYPE, EP_KIND, EA
const TOGGLES: u16 = DTOG_RX | STAT_RX | DTOG_TX | STAT_TX;
const NAK: u16 = 2;
const VALID: u16 = 3;
const STALL: u16 = 1;
const RX64: u16 = 0x8400; // BL_SIZE = 1, NUM_BLOCK = 1: 2 * 32 bytes

/// STM32G4 uses two consecutive halfword accesses per 32 bits of PMA.
pub trait Access: Registers {
    fn read_half(&mut self, address: u32) -> u16;
    fn write_half(&mut self, address: u32, value: u16);
}

pub(super) fn clocks(io: &mut impl Registers) -> Ss {
    // Leave SYSCLK alone. Select the independent HSI48 for USB, with
    // automatic frequency correction from USB SOF at 1 kHz.
    io.update(RCC + 0x98, 0, 1);
    ip::wait(io, RCC + 0x98, 2, 2)?;
    io.update(RCC + 0x88, 3 << 26, 0);
    ip::clock(io, APB1, 8); // CRS
    ip::clock(io, APB1, 23); // USB
    io.update(CRS, 0x60, 0);
    io.write(CRS + 4, (2 << 28) | (0x22 << 16) | 47_999);
    io.update(CRS, 0, 0x60);
    Ok(())
}

/// Runs at board initialization after the USB clock has been selected.
/// Keep the device detached, with no IRQ and no endpoint enabled.
pub fn prepare(io: &mut impl Access) -> Ss {
    io.write_half(BCDR, 0);
    io.write_half(CNTR, 1); // FRES set, PDWN cleared
    for _ in 0..16_000 {
        let _ = io.read_half(CNTR);
    }
    io.write_half(CNTR, 0);
    io.write_half(ISTR, 0);
    io.write_half(DADDR, 0);
    detached(io)
}

fn detached(io: &mut impl Access) -> Ss {
    io.fence();
    if io.read_half(BCDR) & DPPU != 0 || io.read_half(DADDR) & EF != 0 {
        return Err(SsResult::Io);
    }
    Ok(())
}

mod session;
pub use session::{Port,Session};
#[cfg(any(test,feature="usb-otg"))]
pub mod otg;

#[derive(Clone, Copy)]
struct Endpoint {
    index: u16,
    kind: u16,
    tx: u16,
    rx: u16,
    tx_limit: u16,
}
const CONTROL: Endpoint = Endpoint {
    index: 0,
    kind: 1 << 9,
    tx: 0x40,
    rx: 0x80,
    tx_limit: 64,
};
const NOTIFY: Endpoint = Endpoint {
    index: 1,
    kind: 3 << 9,
    tx: 0xc0,
    rx: 0,
    tx_limit: 8,
};
const BULK: Endpoint = Endpoint {
    index: 2,
    kind: 0,
    tx: 0x100,
    rx: 0x140,
    tx_limit: 64,
};

impl Endpoint {
    fn reg(self) -> u32 {
        BASE + u32::from(self.index) * 4
    }
    fn table(self) -> u32 {
        PMA + u32::from(self.index) * 8
    }
    fn initialize(self, io: &mut impl Access, enable: bool) {
        // Disable both directions before touching descriptors. Status and
        // DTOG fields toggle on ones. CTR flags clear on zeros.
        let old = io.read_half(self.reg());
        io.write_half(self.reg(), (old & TOGGLES) | self.kind | self.index);
        let table = self.table();
        let rx = enable && self.rx != 0;
        io.write_half(table, self.tx);
        io.write_half(table + 2, 0);
        io.write_half(table + 4, self.rx);
        io.write_half(table + 6, if rx { RX64 } else { 0 });
        io.fence();
        if enable {
            let stat = (NAK << 4) | if rx { VALID << 12 } else { 0 };
            io.write_half(self.reg(), self.kind | self.index | stat);
        }
    }

    fn set(self, io: &mut impl Access, transmit: bool, state: u16, ack: bool, clear_toggle: bool) {
        let (shift, toggle, ctr) = if transmit {
            (4, DTOG_TX, CTR_TX)
        } else {
            (12, DTOG_RX, CTR_RX)
        };
        let old = io.read_half(self.reg());
        let toggles =
            ((old ^ (state << shift)) & (3 << shift)) | if clear_toggle { old & toggle } else { 0 };
        // Write ones for both completion flags unless explicitly
        // acknowledging one. Never lose a simultaneous opposite transfer.
        let keep = (CTR_RX | CTR_TX) & if ack { !ctr } else { u16::MAX };
        io.write_half(self.reg(), (old & RW) | toggles | keep);
    }

    fn events(self, io: &mut impl Access) -> u32 {
        let e = io.read_half(self.reg());
        let mut events = 0;
        if e & CTR_RX != 0 && self.rx != 0 {
            events |= if self.index == 0 && e & SETUP != 0 {
                wire::SETUP
            } else {
                1 << self.index
            };
        }
        if e & CTR_TX != 0 {
            // IN completions are edge events. OUT stays pending until read.
            io.write_half(self.reg(), (e & RW) | CTR_RX);
            events |= 1 << (8 + self.index);
        }
        events
    }
}

#[derive(Default)]
pub struct Function {
    attached: bool,
    addressed: bool,
    configured: bool,
    suspended: bool,
}

impl Function {
    pub const fn new() -> Self {
        Self {
            attached: false,
            addressed: false,
            configured: false,
            suspended: false,
        }
    }
    pub fn detach(&mut self, io: &mut impl Access) -> Ss {
        io.write_half(BCDR, 0);
        io.write_half(DADDR, 0);
        io.write_half(CNTR, 1);
        io.fence();
        io.write_half(CNTR, 0);
        io.write_half(ISTR, 0);
        detached(io)?;
        *self = Self::new();
        Ok(())
    }

    fn endpoint(&self, ep: u32) -> Ss<Endpoint> {
        match ep {
            0 | 0x80 => Ok(CONTROL),
            0x81 if self.configured => Ok(NOTIFY),
            2 | 0x82 if self.configured => Ok(BULK),
            2 | 0x81 | 0x82 => Err(SsResult::State),
            _ => Err(SsResult::Invalid),
        }
    }

    fn reset(&mut self, io: &mut impl Access) {
        io.write_half(DADDR, 0);
        io.write_half(ISTR, 0);
        io.write_half(CNTR, 0);
        io.write_half(BTABLE, 0);
        CONTROL.initialize(io, true);
        NOTIFY.initialize(io, false);
        BULK.initialize(io, false);
        io.write_half(DADDR, EF);
        self.addressed = false;
        self.configured = false;
        self.suspended = false;
    }

    fn ready(&self, io: &mut impl Access) -> Ss {
        if !self.attached || self.suspended || io.read_half(DADDR) & EF == 0 {
            return Err(SsResult::State);
        }
        let sr = io.read_half(ISTR);
        if sr & ERRORS != 0 {
            return Err(SsResult::Io);
        }
        if sr & RESET != 0 {
            return Err(SsResult::WouldBlock);
        }
        Ok(())
    }

    fn events(&mut self, io: &mut impl Access) -> Ss<u32> {
        let sr = io.read_half(ISTR);
        if sr & RESET != 0 {
            return Ok(wire::RESET);
        }
        if sr & ERRORS != 0 {
            return Err(SsResult::Io);
        }
        if sr & WKUP != 0 {
            io.write_half(ISTR, 0x7f80 & !(SUSP | WKUP));
            if self.suspended {
                return Ok(wire::RESUME);
            }
        } else if sr & SUSP != 0 {
            io.write_half(ISTR, 0x7f80 & !SUSP);
            return Ok(wire::SUSPEND);
        }
        if self.suspended {
            return Ok(0);
        }
        let mut events = CONTROL.events(io);
        if self.configured {
            events |= NOTIFY.events(io) | BULK.events(io);
        }
        Ok(events)
    }

    pub fn control(&mut self, io: &mut impl Access, cmd: Command, arg: u32) -> Ss<u32> {
        if !cmd.accepts(arg) {
            return Err(SsResult::Invalid);
        }
        if cmd != Command::Attach && !self.attached {
            return Err(SsResult::State);
        }
        match cmd {
            Command::Attach => {
                if self.attached {
                    return Err(SsResult::Busy);
                }
                io.write_half(DADDR, 0);
                io.write_half(ISTR, 0);
                io.write_half(BCDR, DPPU);
                io.fence();
                if io.read_half(BCDR) & DPPU == 0 {
                    return Err(SsResult::Io);
                }
                self.attached = true;
            }
            Command::Detach => self.detach(io)?,
            Command::Poll => return self.events(io),
            Command::BusReset => {
                if io.read_half(ISTR) & RESET == 0 {
                    return Err(SsResult::State);
                }
                self.reset(io);
            }
            Command::Suspend => {
                io.write_half(CNTR, FSUSP);
                self.suspended = true;
            }
            Command::Resume => {
                io.write_half(CNTR, 0);
                self.suspended = false;
            }
            Command::SetAddress => {
                self.ready(io)?;
                if self.configured {
                    return Err(SsResult::State);
                }
                io.write_half(DADDR, EF | arg as u16);
                self.addressed = arg != 0;
            }
            Command::Configure => {
                self.ready(io)?;
                if arg == 1 && !self.addressed {
                    return Err(SsResult::State);
                }
                self.configured = arg != 0;
                NOTIFY.initialize(io, self.configured);
                BULK.initialize(io, self.configured);
            }
            Command::Stall | Command::Unstall | Command::Stalled => {
                self.ready(io)?;
                let ep = self.endpoint(arg)?;
                let tx = arg & 0x80 != 0;
                let stalled = io.read_half(ep.reg()) >> if tx { 4 } else { 12 } & 3 == STALL;
                if cmd == Command::Stalled {
                    return Ok(u32::from(stalled));
                }
                if cmd == Command::Stall {
                    ep.set(io, tx, STALL, false, false);
                } else if stalled {
                    ep.set(io, tx, if tx { NAK } else { VALID }, true, ep.index != 0);
                }
            }
        }
        Ok(0)
    }

    pub fn write(&self, io: &mut impl Access, addr: u8, data: &[u8]) -> Ss {
        if addr & 0x80 == 0 {
            return Err(SsResult::Invalid);
        }
        let ep = self.endpoint(addr.into())?;
        if data.len() > usize::from(ep.tx_limit) {
            return Err(SsResult::Overflow);
        }
        self.ready(io)?;
        let reg = io.read_half(ep.reg());
        if reg & CTR_TX != 0 || reg & STAT_TX != NAK << 4 {
            return Err(SsResult::WouldBlock);
        }
        for (i, bytes) in data.chunks(2).enumerate() {
            let pair = [bytes[0], bytes.get(1).copied().unwrap_or(0)];
            io.write_half(
                PMA + u32::from(ep.tx) + i as u32 * 2,
                u16::from_le_bytes(pair),
            );
        }
        io.write_half(ep.table() + 2, data.len() as u16);
        io.fence();
        self.ready(io)?;
        ep.set(io, true, VALID, false, false);
        Ok(())
    }

    pub fn read(&self, io: &mut impl Access, addr: u8, data: &mut [u8]) -> Ss<usize> {
        if addr & 0x80 != 0 {
            return Err(SsResult::Invalid);
        }
        let ep = self.endpoint(addr.into())?;
        self.ready(io)?;
        let reg = io.read_half(ep.reg());
        if reg & CTR_RX == 0 {
            return Err(SsResult::WouldBlock);
        }
        let n = usize::from(io.read_half(ep.table() + 6) & 0x3ff);
        if n > 64 || n > data.len() {
            return Err(SsResult::Overflow);
        }
        if reg & SETUP != 0 && (n != 8 || addr != 0) {
            return Err(SsResult::Io);
        }
        for (i, chunk) in data[..n].chunks_mut(2).enumerate() {
            let bytes = io
                .read_half(PMA + u32::from(ep.rx) + i as u32 * 2)
                .to_le_bytes();
            chunk.copy_from_slice(&bytes[..chunk.len()]);
        }
        self.ready(io)?;
        io.write_half(ep.table() + 6, RX64);
        io.fence();
        ep.set(io, false, VALID, true, false);
        Ok(n)
    }
}

#[cfg(test)]
mod model;

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn packet_storage_is_disjoint_and_within_pma() {
        let mut used = [false; 1024];
        used[..8 * 8].fill(true);
        for ep in [CONTROL, NOTIFY, BULK] {
            assert_eq!(ep.table(), PMA + 8 * u32::from(ep.index));
            assert!(ep.table() + 8 <= PMA + 64);
            for (offset, count) in [(ep.tx, ep.tx_limit), (ep.rx, 64)] {
                if offset == 0 {
                    assert_eq!(ep.index, 1);
                    continue;
                }
                assert_eq!(offset % 2, 0);
                let region = &mut used[usize::from(offset)..usize::from(offset + count)];
                assert!(!region.iter().any(|&v| v));
                region.fill(true);
            }
        }
    }

    #[test]
    fn endpoint_selection_requires_exact_address_and_configuration() {
        let mut bus = Function::new();
        for addr in 0..=256u32 {
            assert_eq!(bus.endpoint(addr).is_ok(), matches!(addr, 0 | 0x80));
        }
        bus.configured = true;
        for addr in 0..=256u32 {
            assert_eq!(
                bus.endpoint(addr).is_ok(),
                matches!(addr, 0 | 0x80 | 0x81 | 2 | 0x82)
            );
        }
        assert!(bus.endpoint(u32::MAX).is_err());
    }
}

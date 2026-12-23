//! STM32 OTG_FS (F405/F407 and H743 USB2). Embedded full speed PHY in
//! peripheral-only mode. No VBUS output, DMA, device IRQ handler or heap.
//! The owner polls for progress. At most one incoming packet is copied
//! out of the receive FIFO per call, even on a continuously busy link.
use super::{wire, Access, Command, Port, Registers, Ss, SsResult};
mod init;
mod receive;
pub use init::prepare;
use receive::Packet;
#[cfg(test)]
mod tests;

const fn base<const H7: bool>() -> u32 {
    if H7 {
        0x4008_0000
    } else {
        0x5000_0000
    }
}
const AHB: u32 = 8;
const USB_CFG: u32 = 0xc;
const RESET_CTL: u32 = 0x10;
const STATUS: u32 = 0x14;
const MASK: u32 = 0x18;
const RX_POP: u32 = 0x20;
const DCFG: u32 = 0x800;
const DCTL: u32 = 0x804;
const DISCONNECT: u32 = 2;
const RX_LEVEL: u32 = 1 << 4;
const SUSPEND: u32 = 1 << 11;
const RESET: u32 = 1 << 12;
const ENUM_DONE: u32 = 1 << 13;
const RESUME: u32 = 1 << 31;
const BUS_FLAGS: u32 = RESET | ENUM_DONE | RESUME | SUSPEND;
const ALL_TX: u32 = (16 << 6) | (1 << 5);
const ALL_RX: u32 = 1 << 4;
const ACTIVE: u32 = 1 << 15;
const STALL: u32 = 1 << 21;
const CLEAR_NAK: u32 = 1 << 26;
const NAK: u32 = 1 << 27;
const DATA0: u32 = 1 << 28;
const DISABLE: u32 = 1 << 30;
const ENABLE: u32 = 1 << 31;
const DONE: u32 = 1;
const DISABLED: u32 = 2;
const TIMEOUT: u32 = 8;
const SETUP_DONE: u32 = 8;
const ONE_PACKET: u32 = 1 << 19;

const fn input(b: u32, n: u32) -> u32 {
    b + 0x900 + n * 0x20
}
const fn output(b: u32, n: u32) -> u32 {
    b + 0xb00 + n * 0x20
}
const fn fifo(b: u32, n: u32) -> u32 {
    b + 0x1000 + n * 0x1000
}

fn flush(io: &mut impl Registers, b: u32, what: u32) -> Ss {
    io.write(b + RESET_CTL, what);
    crate::ip::wait_samples::<128>(io, b + RESET_CTL, 0x30, 0)?;
    io.fence();
    Ok(())
}
fn stop_in(io: &mut impl Registers, b: u32, n: u32) -> Ss {
    let ctrl = input(b, n);
    if io.read(ctrl) & ENABLE != 0 {
        io.update(ctrl, 0, NAK | DISABLE);
        crate::ip::wait_samples::<128>(io, ctrl, ENABLE, 0)?;
    }
    io.write(ctrl + 8, DONE | DISABLED | TIMEOUT);
    flush(io, b, n << 6 | 1 << 5)
}
fn arm(io: &mut impl Registers, b: u32, n: u32) {
    let r = output(b, n);
    let setup_count = if n == 0 { 3 << 29 } else { 0 };
    io.write(r + 0x10, setup_count | ONE_PACKET | 64);
    io.update(r, NAK | DISABLE, CLEAR_NAK | ENABLE);
}

pub struct Device<const H7: bool> {
    attached: bool,
    reset: bool,
    addressed: bool,
    configured: bool,
    suspended: bool,
    invalid: bool,
    tx: u8,
    rx: [Packet; 2],
}
impl<const H7: bool> Default for Device<H7> {
    fn default() -> Self {
        Self::new()
    }
}
impl<const H7: bool> Device<H7> {
    pub const fn new() -> Self {
        Self {
            attached: false,
            reset: false,
            addressed: false,
            configured: false,
            suspended: false,
            invalid: false,
            tx: 0,
            rx: [Packet::EMPTY; 2],
        }
    }
    fn ready(&self, io: &mut impl Registers) -> Ss {
        let b = base::<H7>();
        if !self.attached
            || self.invalid
            || !self.reset
            || self.suspended
            || io.read(b + DCTL) & DISCONNECT != 0
            || io.read(b + STATUS) & (1 | RESET) != 0
        {
            return Err(SsResult::State);
        }
        Ok(())
    }
    fn endpoint(&self, addr: u8) -> Ss<u32> {
        match addr {
            0 | 0x80 => Ok(0),
            0x81 | 2 | 0x82 if self.configured => Ok(u32::from(addr & 3)),
            0x81 | 2 | 0x82 => Err(SsResult::State),
            _ => Err(SsResult::Invalid),
        }
    }

    fn bus_reset(&mut self, io: &mut impl Registers) -> Ss {
        let b = base::<H7>();
        if io.read(b + STATUS) & RESET == 0 {
            return Err(SsResult::State);
        }
        self.invalid = true;
        // Ack this reset before programming. Any later RESET stays pending.
        io.write(b + STATUS, RESET | SUSPEND | RESUME);
        io.update(b + DCFG, 127 << 4, 0);
        flush(io, b, ALL_TX)?;
        flush(io, b, ALL_RX)?;
        for n in 0..3 {
            io.write(input(b, n) + 8, DONE | DISABLED | TIMEOUT);
            io.write(input(b, n), NAK);
            if n != 1 {
                io.write(
                    output(b, n) + 8,
                    DONE | DISABLED | if n == 0 { SETUP_DONE } else { 0 },
                );
                io.write(output(b, n), NAK);
            }
        }
        io.write(input(b, 0), ACTIVE | NAK);
        io.write(output(b, 0), ACTIVE | NAK);
        arm(io, b, 0);
        io.fence();
        *self = Self {
            attached: true,
            reset: true,
            ..Self::new()
        };
        Ok(())
    }
    fn configure(&mut self, io: &mut impl Registers, enabled: bool) -> Ss {
        self.ready(io)?;
        let b = base::<H7>();
        if enabled && !self.addressed {
            return Err(SsResult::State);
        }
        if self.configured == enabled {
            return Ok(());
        }
        self.invalid = true;
        if enabled {
            // EP1 interrupt IN 8 bytes, EP2 bulk IN/OUT 64 bytes.
            io.write(input(b, 1), 8 | ACTIVE | 3 << 18 | 1 << 22 | NAK | DATA0);
            io.write(input(b, 2), 64 | ACTIVE | 2 << 18 | 2 << 22 | NAK | DATA0);
            io.write(output(b, 2), 64 | ACTIVE | 2 << 18 | NAK | DATA0);
            arm(io, b, 2);
        } else {
            stop_in(io, b, 1)?;
            stop_in(io, b, 2)?;
            io.write(input(b, 1), NAK);
            io.write(input(b, 2), NAK);
            // Stop the data endpoint and discard its staged packet. Never
            // flush the shared RX FIFO here: EP0 must keep control traffic.
            self.stop_out(io, 2)?;
            io.write(output(b, 2), NAK);
            self.rx[1] = Packet::EMPTY;
            self.tx &= 1;
        }
        self.configured = enabled;
        self.invalid = false;
        Ok(())
    }
    fn stall(&mut self, io: &mut impl Registers, cmd: Command, addr: u8) -> Ss<u32> {
        self.ready(io)?;
        let b = base::<H7>();
        let n = self.endpoint(addr)?;
        let tx = addr & 128 != 0;
        let r = if tx { input(b, n) } else { output(b, n) };
        let stalled = io.read(r) & STALL != 0;
        if cmd == Command::Stalled {
            return Ok(u32::from(stalled));
        }
        if (cmd == Command::Stall) == stalled {
            return Ok(0);
        }
        self.invalid = true;
        if cmd == Command::Stall {
            if tx {
                stop_in(io, b, n)?;
                self.tx &= !(1u8 << n);
            }
            io.update(r, 0, STALL);
        } else {
            io.update(r, STALL, if n == 0 { 0 } else { DATA0 });
            if !tx && !self.rx[n as usize / 2].pending && io.read(r) & ENABLE == 0 {
                arm(io, b, n)
            }
        }
        self.invalid = false;
        Ok(0)
    }
    fn poll(&mut self, io: &mut impl Registers) -> Ss<u32> {
        let b = base::<H7>();
        let flags = io.read(b + STATUS);
        if flags & RESET != 0 {
            return Ok(wire::RESET);
        }
        if self.invalid || flags & 1 != 0 {
            return Err(SsResult::Io);
        }
        if flags & ENUM_DONE != 0 {
            io.write(b + STATUS, ENUM_DONE);
            if (io.read(b + 0x808) >> 1) & 3 != 3 {
                return Err(SsResult::Io);
            }
            io.update(b + DCTL, 0, 1 << 8); // clear global IN NAK
        }
        if flags & RESUME != 0 {
            io.write(b + STATUS, RESUME | SUSPEND);
            if self.suspended {
                return Ok(wire::RESUME);
            }
        } else if flags & SUSPEND != 0 {
            io.write(b + STATUS, SUSPEND);
            if self.reset {
                return Ok(wire::SUSPEND);
            }
        }
        if self.suspended || !self.reset {
            return Ok(0);
        }
        let mut events = self.receive(io)?;
        for n in 0..if self.configured { 3 } else { 1 } {
            let r = input(b, n) + 8;
            let status = io.read(r);
            if status & TIMEOUT != 0 {
                return Err(SsResult::Io);
            }
            if status & DONE != 0 {
                io.write(r, DONE);
                if self.tx & (1 << n) != 0 {
                    events |= 1 << (8 + n);
                    self.tx &= !(1 << n);
                }
            }
        }
        if io.read(b + STATUS) & RESET != 0 {
            return Ok(wire::RESET);
        }
        Ok(events)
    }
}

impl<const H7: bool> Port for Device<H7> {
    fn detach(&mut self, io: &mut impl Access) -> Ss {
        let b = base::<H7>();
        self.invalid = true;
        io.update(b + DCTL, 0, DISCONNECT);
        io.fence();
        if io.read(b + DCTL) & DISCONNECT == 0 || io.read(b + AHB) & 0x21 != 0 {
            return Err(SsResult::Io);
        }
        // No system-memory DMA. Revoke the link before touching the FIFOs.
        for n in 0..3 {
            if io.read(input(b, n)) & ENABLE != 0 {
                stop_in(io, b, n)?;
            }
            if n != 1 {
                io.update(output(b, n), 0, NAK);
            }
        }
        io.update(b + DCFG, 127 << 4, 0);
        flush(io, b, ALL_TX)?;
        flush(io, b, ALL_RX)?;
        io.write(b + STATUS, BUS_FLAGS);
        io.fence();
        if io.read(b + DCTL) & DISCONNECT == 0
            || io.read(b + DCFG) & (127 << 4) != 0
            || io.read(b + STATUS) & RX_LEVEL != 0
        {
            return Err(SsResult::Io);
        }
        *self = Self::new();
        Ok(())
    }
    fn control(&mut self, io: &mut impl Access, cmd: Command, arg: u32) -> Ss<u32> {
        if !cmd.accepts(arg) {
            return Err(SsResult::Invalid);
        }
        if cmd != Command::Attach && !self.attached {
            return Err(SsResult::State);
        }
        let b = base::<H7>();
        match cmd {
            Command::Attach => {
                if self.attached {
                    return Err(SsResult::Busy);
                }
                if self.invalid
                    || io.read(b + DCTL) & DISCONNECT == 0
                    || io.read(b + AHB) & 0x21 != 0
                {
                    return Err(SsResult::State);
                }
                io.write(b + STATUS, BUS_FLAGS);
                io.update(b + DCTL, DISCONNECT, 0);
                io.fence();
                if io.read(b + DCTL) & DISCONNECT != 0 {
                    return Err(SsResult::Io);
                }
                self.attached = true;
            }
            Command::Detach => self.detach(io)?,
            Command::BusReset => self.bus_reset(io)?,
            Command::Poll => return self.poll(io),
            Command::Suspend => self.suspended = true,
            Command::Resume => self.suspended = false,
            Command::SetAddress => {
                self.ready(io)?;
                if self.configured || self.tx & 1 != 0 {
                    return Err(SsResult::State);
                }
                io.update(b + DCFG, 127 << 4, arg << 4);
                if io.read(b + DCFG) >> 4 & 127 != arg {
                    return Err(SsResult::Io);
                }
                self.addressed = arg != 0;
            }
            Command::Configure => self.configure(io, arg != 0)?,
            Command::Stall | Command::Unstall | Command::Stalled => {
                return self.stall(io, cmd, arg as u8)
            }
        }
        Ok(0)
    }
    fn write(&mut self, io: &mut impl Access, addr: u8, bytes: &[u8]) -> Ss {
        if addr & 128 == 0 {
            return Err(SsResult::Invalid);
        }
        let n = self.endpoint(addr)?;
        if bytes.len() > if n == 1 { 8 } else { 64 } {
            return Err(SsResult::Overflow);
        }
        self.ready(io)?;
        let b = base::<H7>();
        let r = input(b, n);
        let size = bytes.len() as u32;
        if self.tx & (1 << n) != 0
            || io.read(r) & (ENABLE | STALL | ACTIVE) != ACTIVE
            || io.read(r + 0x18) & 0xffff < size.div_ceil(4)
        {
            return Err(SsResult::WouldBlock);
        }
        io.write(r + 8, DONE | TIMEOUT);
        io.write(r + 0x10, ONE_PACKET | size);
        io.update(r, NAK | DISABLE, ENABLE | CLEAR_NAK);
        for block in bytes.chunks(4) {
            let mut word = [0u8; 4];
            word[..block.len()].copy_from_slice(block);
            io.write(fifo(b, n), u32::from_le_bytes(word))
        }
        io.fence();
        self.tx |= 1 << n;
        self.ready(io)
    }
    fn read(&mut self, io: &mut impl Access, addr: u8, bytes: &mut [u8]) -> Ss<usize> {
        if addr & 128 != 0 {
            return Err(SsResult::Invalid);
        }
        let n = self.endpoint(addr)?;
        self.ready(io)?;
        let b = base::<H7>();
        let rx = &mut self.rx[n as usize / 2];
        if !rx.complete || io.read(output(b, n)) & STALL != 0 {
            return Err(SsResult::WouldBlock);
        }
        let len = rx.len as usize;
        if bytes.len() < len {
            return Err(SsResult::Overflow);
        }
        bytes[..len].copy_from_slice(&rx.data[..len]);
        *rx = Packet::EMPTY;
        arm(io, b, n);
        self.ready(io)?;
        Ok(len)
    }
}

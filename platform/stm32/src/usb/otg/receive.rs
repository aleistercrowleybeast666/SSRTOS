//! RX status words and matching FIFO data are consumed together. OUT stays
//! NAKed until its staged packet is taken. No pointer arithmetic uses an
//! unchecked endpoint or packet length.
use super::*;

#[derive(Clone, Copy)]
pub(super) struct Packet {
    pub(super) data: [u8; 64],
    pub(super) len: u8,
    pub(super) pending: bool,
    pub(super) complete: bool,
    setup: bool,
}
impl Packet {
    pub(super) const EMPTY: Self = Self {
        data: [0; 64],
        len: 0,
        pending: false,
        complete: false,
        setup: false,
    };
}

impl<const H7: bool> Device<H7> {
    fn pop(&mut self, io: &mut impl Registers) -> Ss {
        let b = base::<H7>();
        let header = io.read(b + RX_POP);
        let n = header & 15;
        let size = (header >> 4 & 0x7ff) as usize;
        let status = header >> 17 & 15;
        if status == 1 && size == 0 {
            return Ok(());
        } // global OUT NAK
        if !(n == 0 || n == 2 && self.configured) || size > 64 {
            return Err(SsResult::Io);
        }
        match status {
            2 | 6 => {
                let setup = status == 6;
                if setup {
                    if size != 8 || n != 0 {
                        return Err(SsResult::Io);
                    }
                    // A new SETUP always takes precedence over an incomplete
                    // control transfer. Never publish the old completion.
                    if self.tx & 1 != 0 {
                        stop_in(io, b, 0)?;
                        self.tx &= !1;
                    }
                    io.update(input(b, 0), STALL, 0);
                    io.update(output(b, 0), STALL, 0);
                }
                let slot = &mut self.rx[n as usize / 2];
                if slot.pending && !setup {
                    return Err(SsResult::Overflow);
                }
                for chunk in slot.data[..size].chunks_mut(4) {
                    let value = io.read(fifo(b, 0)).to_le_bytes();
                    chunk.copy_from_slice(&value[..chunk.len()]);
                }
                slot.pending = true;
                slot.setup = setup;
                slot.complete = false;
                slot.len = size as u8;
                Ok(())
            }
            // Completion may follow a separate status pop. Require a
            // matching payload and the endpoint indication before delivery.
            3 if size == 0 => Ok(()),
            4 if size == 0 && n == 0 => Ok(()),
            _ => Err(SsResult::Io),
        }
    }

    pub(super) fn receive(&mut self, io: &mut impl Registers) -> Ss<u32> {
        let b = base::<H7>();
        if io.read(b + STATUS) & RX_LEVEL != 0 {
            if let Err(e) = self.pop(io) {
                // Stop consuming an untrusted FIFO layout. Only a link
                // reset or a successful detach makes the port usable again.
                self.invalid = true;
                return Err(e);
            }
        }
        let mut events = 0;
        for n in [0, 2] {
            let slot = &mut self.rx[n as usize / 2];
            if !slot.pending {
                continue;
            }
            let event = if slot.setup { SETUP_DONE } else { DONE };
            if !slot.complete {
                let intr = output(b, n) + 8;
                if io.read(intr) & event == 0 {
                    continue;
                }
                io.write(intr, if slot.setup { SETUP_DONE | DONE } else { DONE });
                slot.complete = true;
            }
            events |= if slot.setup { wire::SETUP } else { 1 << n };
        }
        Ok(events)
    }
    pub(super) fn stop_out(&mut self, io: &mut impl Registers, n: u32) -> Ss {
        let b = base::<H7>();
        let r = output(b, n);
        const EFFECTIVE: u32 = 1 << 7;
        if io.read(r) & ENABLE != 0 {
            io.update(b + DCTL, 0, 1 << 9); // global OUT NAK
                                            // The core can queue a global NAK status behind an OUT or
                                            // SETUP. Preserve control packets during deconfiguration.
            let result = (|| {
                let mut consumed = 0;
                for _ in 0..128 {
                    let flags = io.read(b + STATUS);
                    if flags & RX_LEVEL != 0 {
                        if consumed >= 8 {
                            return Err(SsResult::Overflow);
                        }
                        self.pop(io)?;
                        consumed += 1;
                    } else if flags & EFFECTIVE != 0 {
                        break;
                    }
                }
                if io.read(b + STATUS) & (RX_LEVEL | EFFECTIVE) != EFFECTIVE {
                    return Err(SsResult::Timeout);
                }
                io.update(r, 0, NAK | DISABLE);
                crate::ip::wait_samples::<128>(io, r, ENABLE, 0)
            })();
            io.update(b + DCTL, 1 << 9, 1 << 10);
            result?;
        }
        io.write(r + 8, DONE | DISABLED);
        Ok(())
    }
}

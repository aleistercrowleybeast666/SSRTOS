use super::*;

fn pack(id: u32) -> u32 {
    if id & EXTENDED != 0 {
        ((id & !EXTENDED) << 3) | 4
    } else {
        id << 21
    }
}
impl<R: Registers, const IP: u8> Controller<'_, R, IP> {
    fn bx_mcr(&self) -> u32 {
        // Locked receive FIFO, automatic bus-off recovery off. Set TXFP
        // for request order, NART only in one-shot or software retry mode.
        8 | (if self.has(PRIORITY) { 0 } else { 4 }) | if self.has(AUTO) { 0 } else { 16 }
    }
    pub(super) fn bx_start(&mut self) -> Ss {
        let config = self.bx_mcr();
        self.write(0, config | 1);
        self.wait(4, 3, 1)?;
        self.write(0x14, 0);
        self.write(
            0x1c,
            self.params[3] | if self.has(EXTERNAL) { 0 } else { 3 << 30 },
        );
        self.bx_clear()?;
        // CAN1 owns the two low filter banks only. No CAN2 reset.
        let b = Self::BASE;
        self.io.update(b + 0x200, 0, 1);
        self.io.update(b + 0x21c, 3, 0);
        self.io.update(b + 0x204, 3, 0);
        self.io.update(b + 0x20c, 0, 3);
        let mut fifo_bits = 0;
        for n in 0..self.params[14] {
            let k = 8 + 3 * n as usize;
            let key = self.params[k];
            let mask = self.params[k + 1];
            self.write(0x240 + n * 8, pack(key));
            // IDE and RTR are always compared. Reject remote frames.
            self.write(
                0x244 + n * 8,
                (mask << if key & EXTENDED == 0 { 21 } else { 3 }) | 6,
            );
            fifo_bits |= self.params[k + 2] << n;
        }
        self.io.update(b + 0x214, 3, fifo_bits);
        self.io.update(b + 0x21c, 0, (1 << self.params[14]) - 1);
        self.io.update(b + 0x200, 1, 0);
        self.write(0, config);
        // Synchronization needs eleven recessive bits. Never spin here on a busy bus.
        self.io.fence();
        Ok(())
    }
    fn bx_clear(&mut self) -> Ss {
        for fifo in [12, 16] {
            for _ in 0..3 {
                if self.read(fifo) & 3 == 0 {
                    break;
                }
                self.write(fifo, 1 << 5);
            }
            self.write(fifo, 0x18);
            if self.read(fifo) & 0x1b != 0 {
                return Err(SsResult::State);
            }
        }
        self.write(8, 0x0001_0101);
        self.write(0x18, 0);
        self.write(4, 4);
        self.io.fence();
        self.wait(8, (7 << 26) | 0x010101, 7 << 26)
    }
    pub(super) fn bx_retire(&mut self) -> Ss {
        self.abort(7);
        self.write(0, self.bx_mcr() | 1);
        self.wait(4, 1, 1)?;
        self.bx_clear()
    }
    pub(super) fn bx_send(&mut self, f: &Frame, taken: u8, dlc: u8) -> Ss<u8> {
        if self.read(4) & 3 != 0 {
            return Err(SsResult::WouldBlock);
        }
        let ready = ((self.read(8) >> 26) as u8) & 7 & !taken;
        if ready == 0 {
            return Err(SsResult::WouldBlock);
        }
        let i = ready.trailing_zeros();
        let addr = 0x180 + i * 16;
        self.write(8, 1 << (8 * i));
        self.write(addr + 4, u32::from(dlc));
        // Do not expose uninitialized bytes beyond DLC.
        let mut bytes = [0; 8];
        bytes[..dlc as usize].copy_from_slice(&f.data[..dlc as usize]);
        self.write(addr + 8, u32::from_le_bytes(bytes[..4].try_into().unwrap()));
        self.write(
            addr + 12,
            u32::from_le_bytes(bytes[4..].try_into().unwrap()),
        );
        self.io.fence();
        self.write(addr, pack(f.id) | 1);
        self.io.fence();
        Ok(i as u8)
    }
    pub(super) fn bx_sample(&mut self, i: u8) -> Sample {
        let tsr = self.read(8);
        let flags = tsr >> (8 * i);
        if tsr & (1 << (26 + i)) == 0 || flags & 1 == 0 {
            return Sample::Pending;
        }
        if flags & 2 != 0 {
            Sample::Sent
        } else if flags & 4 != 0 {
            Sample::Arbitration
        } else if flags & 8 != 0 {
            Sample::Error
        } else {
            Sample::Cancelled
        }
    }
    pub(super) fn bx_receive(&mut self, fifo: u32, accept: impl FnOnce(&Frame) -> Ss) -> Ss<Frame> {
        let control = 12 + fifo * 4;
        if self.read(control) & 3 == 0 {
            return Err(SsResult::WouldBlock);
        }
        let addr = 0x1b0 + 16 * fifo;
        let raw = self.read(addr);
        let len = self.read(addr + 4) & 15;
        if raw & 2 != 0 || len > 8 {
            self.write(control, 1 << 5);
            return Err(SsResult::Io);
        }
        let id = if raw & 4 != 0 {
            EXTENDED | (raw >> 3)
        } else {
            raw >> 21
        };
        let mut f = Frame {
            id,
            length: len as u8,
            ..Frame::EMPTY
        };
        accept(&f)?;
        for (i, chunk) in f.data[..len as usize].chunks_mut(4).enumerate() {
            let value = self.read(addr + 8 + 4 * i as u32).to_le_bytes();
            chunk.copy_from_slice(&value[..chunk.len()]);
        }
        self.io.fence();
        self.write(control, 1 << 5);
        Ok(f)
    }
}

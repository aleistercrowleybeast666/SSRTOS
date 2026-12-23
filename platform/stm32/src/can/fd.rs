use super::*;

const EXT: u32 = 112;
const RX: u32 = 176;
const TX: u32 = 632;
const ELEMENT: u32 = 72;
const INIT: u32 = 1;
const CCE: u32 = 2;
const XTD: u32 = 1 << 30;
const FDF: u32 = 1 << 21;

impl<R: Registers, const IP: u8> Controller<'_, R, IP> {
    // G4 has one fixed 212-word region per controller. H7 allocates
    // 1280 words per instance out of a common 2560-word RAM.
    fn region(&self) -> u32 {
        if IP == FIXED {
            self.bank * 848
        } else {
            self.bank * 5120
        }
    }
    fn ram(&self) -> u32 {
        (if IP == FIXED {
            silicon::g474::SRAMCAN
        } else {
            silicon::h743::SRAMCAN
        }) + self.region()
    }
    pub(super) const TXP: u32 = if IP == FIXED { 0xc8 } else { 0xcc };
    pub(super) const RX0: u32 = if IP == FIXED { 0x90 } else { 0xa4 };
    pub(super) const RX1: u32 = if IP == FIXED { 0x98 } else { 0xb4 };

    fn fd_init(&mut self) -> Ss {
        let control = self.base + 0x18;
        self.io.update(control, 1 << 4, 0);
        self.wait(0x18, 1 << 3, 0)?;
        self.io.update(control, 0, INIT);
        self.wait(0x18, INIT, INIT)?;
        self.io.update(control, 0, CCE);
        self.wait(0x18, INIT | CCE, INIT | CCE)?;
        self.write(0x54, 0);
        self.write(0x5c, 0);
        let flags = self.read(0x50);
        self.write(0x50, flags);
        self.io.fence();
        self.wait(Self::TXP, 7, 0)?;
        if self.read(Self::RX0) & 0x7f != 0
            || self.read(Self::RX1) & 0x7f != 0
            || self.read(Self::TXP + 12) & 7 != 0
            || self.read(Self::TXP + 16) & 7 != 0
        {
            return Err(SsResult::State);
        }
        Ok(())
    }
    pub(super) fn fd_retire(&mut self) -> Ss {
        self.abort(7);
        // INIT acknowledgement plus CCE reset of TX requests and both
        // RX FIFOs. No RCC reset of another controller or shared RAM.
        self.fd_init()
    }
    fn fd_filters(&mut self) {
        let mut standard = 0;
        let mut extended = 0;
        for n in 0..self.params[14] as usize {
            let k = 8 + n * 3;
            let key = self.params[k];
            let mask = self.params[k + 1];
            let action = self.params[k + 2] + 1;
            if key & EXTENDED != 0 {
                let ptr = self.ram() + EXT + extended * 8;
                self.io.write(ptr, (action << 29) | (key & !EXTENDED));
                self.io.write(ptr + 4, (2 << 30) | mask);
                extended += 1;
            } else {
                let ptr = self.ram() + standard * 4;
                self.io
                    .write(ptr, (2 << 30) | (action << 27) | (key << 16) | mask);
                standard += 1;
            }
        }
        // Reject unmatched and remote frames, blocking RX FIFOs.
        let reject = (2 << 4) | (2 << 2) | 3;
        if IP == FIXED {
            self.write(0x80, (extended << 24) | (standard << 16) | reject);
            self.write(0x84, 0x1fff_ffff);
            self.write(0xc0, u32::from(self.has(PRIORITY)) << 24);
        } else {
            let sa = self.region();
            self.write(0x80, reject);
            self.write(0x84, (standard << 16) | sa);
            self.write(0x88, (extended << 16) | (sa + EXT));
            self.write(0x90, 0x1fff_ffff);
            self.write(0xa0, (3 << 16) | (sa + RX));
            self.write(0xb0, (3 << 16) | (sa + RX + 3 * ELEMENT));
            self.write(0xbc, 0x77);
            self.write(
                0xc0,
                (u32::from(self.has(PRIORITY)) << 30) | (3 << 24) | (sa + TX),
            );
            self.write(0xc8, 7);
            self.write(0xf0, 0);
        }
    }
    pub(super) fn fd_start(&mut self) -> Ss {
        self.fd_init()?;
        let mut mode = INIT | CCE;
        if !self.has(EXTERNAL) {
            mode |= (1 << 5) | (1 << 7)
        }
        if !self.has(AUTO) {
            mode |= 1 << 6
        }
        if self.has(FLEX) {
            mode |= 1 << 8
        }
        if self.has(FAST) {
            mode |= 1 << 9
        }
        self.write(0x18, mode);
        if !self.has(EXTERNAL) {
            self.write(0x10, 1 << 4)
        }
        self.write(0x1c, self.params[3]);
        if self.has(FAST) {
            self.write(0x0c, self.params[4]);
            self.write(0x48, self.params[5]);
        }
        for offset in (0..TX + 3 * ELEMENT).step_by(4) {
            self.io.write(self.ram() + offset, 0);
        }
        self.fd_filters();
        self.io.fence();
        self.io.update(self.base + 0x18, INIT | CCE, 0);
        self.wait(0x18, INIT | CCE, 0)
    }
    pub(super) fn fd_send(&mut self, f: &Frame, taken: u8, dlc: u8) -> Ss<u8> {
        let q = self.read(0xc4);
        let i = (q >> 16) & 31;
        if q & (1 << 21) != 0 {
            return Err(SsResult::WouldBlock);
        }
        if i >= 3 {
            return Err(SsResult::Io);
        }
        if (self.read(Self::TXP) | u32::from(taken)) & (1 << i) != 0 {
            return Err(SsResult::WouldBlock);
        }
        let ptr = self.ram() + TX + i * ELEMENT;
        let key = if f.id & EXTENDED != 0 {
            XTD | (f.id & !EXTENDED)
        } else {
            f.id << 18
        };
        let mut ctrl = u32::from(dlc) << 16;
        if f.flags & FD != 0 {
            ctrl |= FDF
        }
        if f.flags & BRS != 0 {
            ctrl |= 1 << 20
        }
        self.io.write(ptr, key);
        self.io.write(ptr + 4, ctrl);
        for (n, part) in f.data[..f.length as usize].chunks(4).enumerate() {
            let mut bytes = [0; 4];
            bytes[..part.len()].copy_from_slice(part);
            self.io
                .write(ptr + 8 + 4 * n as u32, u32::from_le_bytes(bytes));
        }
        self.io.fence();
        self.write(Self::TXP + 4, 1 << i);
        self.io.fence();
        Ok(i as u8)
    }
    pub(super) fn fd_sample(&mut self, i: u8) -> Sample {
        let mask = 1 << i;
        if self.read(Self::TXP) & mask != 0 {
            return Sample::Pending;
        }
        if self.read(Self::TXP + 12) & mask != 0 {
            Sample::Sent
        } else if self.read(Self::TXP + 16) & mask != 0 {
            // DAR can report either arbitration loss or a send error here.
            // LEC is controller-wide and cannot disambiguate a ticket.
            Sample::Indeterminate
        } else {
            Sample::Pending
        }
    }
    pub(super) fn fd_receive(&mut self, fifo: u32, accept: impl FnOnce(&Frame) -> Ss) -> Ss<Frame> {
        let register = if fifo == 0 { Self::RX0 } else { Self::RX1 };
        let status = self.read(register);
        if status & 0x7f == 0 {
            return Err(SsResult::WouldBlock);
        }
        let i = (status >> 8) & 63;
        if i >= 3 || status & 0x7f > 3 {
            return Err(SsResult::Io);
        }
        let ptr = self.ram() + RX + (3 * fifo + i) * ELEMENT;
        self.io.fence();
        let raw = self.io.read(ptr);
        let ctrl = self.io.read(ptr + 4);
        let len = DLC[((ctrl >> 16) & 15) as usize];
        let mut flags = 0;
        if ctrl & FDF != 0 {
            flags |= FD
        }
        if ctrl & (1 << 20) != 0 {
            flags |= BRS
        }
        let id = if raw & XTD != 0 {
            EXTENDED | (raw & 0x1fff_ffff)
        } else {
            (raw >> 18) & 0x7ff
        };
        let mut f = Frame {
            id,
            length: len,
            flags,
            ..Frame::EMPTY
        };
        if raw & (1 << 29) != 0 || f.dlc(self.has(FLEX), self.has(FAST)).is_err() {
            self.write(register + 4, i);
            return Err(SsResult::Io);
        }
        if raw & (1 << 31) != 0 && flags & FD != 0 {
            f.flags |= ESI
        }
        accept(&f)?;
        for (n, part) in f.data[..len as usize].chunks_mut(4).enumerate() {
            let bytes = self.io.read(ptr + 8 + 4 * n as u32).to_le_bytes();
            part.copy_from_slice(&bytes[..part.len()]);
        }
        self.io.fence();
        self.write(register + 4, i);
        Ok(f)
    }
}

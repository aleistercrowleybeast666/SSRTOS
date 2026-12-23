//! Static CAN register protocols. One monomorphization per selected hardware IP.
//! bxCAN (RM0090), fixed RAM FDCAN (RM0440), configurable RAM FDCAN (RM0433).
//! IRQ lines remain disabled. The owner services RX FIFO 0 or 1 explicitly.
use crate::{
    ip,
    silicon::{self, Instance},
    Registers,
};
use ss_core::{Ss, SsResult};
use ss_driver::can::{Frame, Sample, TxPort, BRS, DLC, ESI, EXTENDED, FD};
mod bx;
mod fd;
#[cfg(test)]
mod tests;

pub const BX: u8 = 0;
pub const FIXED: u8 = 1;
pub const RAM: u8 = 2;
pub const EXTERNAL: u32 = 1;
pub const AUTO: u32 = 2;
pub const FLEX: u32 = 4;
pub const FAST: u32 = 8;
pub const PRIORITY: u32 = 16;
pub const WIDTH: usize = 16;
pub type Plan = [u32; WIDTH];
pub const FLAGS: usize = 2;
pub const TIMEOUT: usize = 6;
pub const RETRIES: usize = 7;

/// IP number in bits 0..7, physical controller (zero based) in bits 8..15.
/// These are platform facts, never MMIO addresses from an application.
pub const BX_F1: u8 = 3;
pub const fn classic(ip: u8) -> bool {
    ip == BX || ip == BX_F1
}
pub const fn count(ip: u8) -> u32 {
    match ip {
        BX_F1 => 1,
        BX | RAM => 2,
        FIXED => 3,
        _ => 0,
    }
}

pub struct Controller<'a, R: Registers, const IP: u8> {
    io: &'a mut R,
    params: &'a Plan,
    bank: u32,
    base: u32,
}
impl<'a, R: Registers, const IP: u8> Controller<'a, R, IP> {
    fn hardware(bank: u32) -> Instance {
        match (IP, bank) {
            (BX_F1, _) => silicon::f103::CAN1,
            (BX, 1) => silicon::f407::CAN2,
            (BX, _) => silicon::f407::CAN1,
            (FIXED, 2) => silicon::g474::FDCAN3,
            (FIXED, 1) => silicon::g474::FDCAN2,
            (FIXED, _) => silicon::g474::FDCAN1,
            (RAM, 1) => silicon::h743::FDCAN2,
            (RAM, _) => silicon::h743::FDCAN1,
            _ => panic!("unsupported CAN IP"),
        }
    }
    /// Compatibility constructor for the original, single-controller API.
    pub fn new(io: &'a mut R, params: &'a Plan) -> Self {
        Self {
            io,
            params,
            bank: 0,
            base: Self::hardware(0).base,
        }
    }
    pub fn bind(io: &'a mut R, params: &'a Plan) -> Ss<Self> {
        let bank = params[1] >> 8;
        if bank >= count(IP) || params[1] & 255 != u32::from(IP) {
            return Err(SsResult::Invalid);
        }
        Ok(Self {
            io,
            params,
            bank,
            base: Self::hardware(bank).base,
        })
    }
    fn gate(&mut self) {
        // bxCAN2 uses the filter fabric clocked through CAN1.
        if IP == BX && self.bank != 0 {
            let shared = Self::hardware(0);
            ip::clock(self.io, shared.enable, shared.bit);
        }
        let hw = Self::hardware(self.bank);
        ip::clock(self.io, hw.enable, hw.bit);
    }
    fn validate(&self) -> Ss {
        if self.params[1] != (u32::from(IP) | (self.bank << 8))
            || self.params[FLAGS] & !31 != 0
            || self.params[14] == 0
            || self.params[14] > 2
            || (self.has(FAST) && !self.has(FLEX))
            || (classic(IP) && self.has(FLEX))
            || (self.has(AUTO) && self.params[RETRIES] != 0)
            || (0..self.params[14] as usize).any(|n| self.params[10 + 3 * n] > 1)
        {
            return Err(SsResult::Invalid);
        }
        Ok(())
    }
    /// Program the shared filter block once, before any controller starts.
    pub fn boot(io: &mut R, plans: &[Plan]) -> Ss {
        let mut present = 0u32;
        for plan in plans {
            let port = Controller::<R, IP>::bind(io, plan)?;
            port.validate()?;
            if present & (1 << port.bank) != 0 {
                return Err(SsResult::Invalid);
            }
            present |= 1 << port.bank;
        }
        if present == 0 {
            return Err(SsResult::Invalid);
        }
        for plan in plans {
            Controller::<R, IP>::bind(io, plan)?.gate();
        }
        if classic(IP) {
            Self::banks(io, plans)?;
        }
        for plan in plans {
            Controller::<R, IP>::bind(io, plan)?.resume()?;
        }
        Ok(())
    }
    /// A runtime restart must never enter the peer's filter initialization
    /// mode, reprogram a shared clock or assert a shared reset.
    pub fn resume(&mut self) -> Ss {
        self.validate()?;
        if classic(IP) {
            self.bx_check()?;
            self.bx_start()
        } else {
            self.fd_start()
        }
    }
    pub fn enable(&mut self) -> Ss {
        self.validate()?;
        Self::boot(self.io, core::slice::from_ref(self.params))
    }
    fn has(&self, mode: u32) -> bool {
        self.params[FLAGS] & mode != 0
    }
    fn read(&mut self, offset: u32) -> u32 {
        self.io.read(self.base + offset)
    }
    fn write(&mut self, offset: u32, value: u32) {
        self.io.write(self.base + offset, value);
    }
    fn wait(&mut self, offset: u32, mask: u32, value: u32) -> Ss {
        ip::wait_samples::<128>(self.io, self.base + offset, mask, value)
    }
    pub fn receive(&mut self, fifo: u32, accept: impl FnOnce(&Frame) -> Ss) -> Ss<Frame> {
        if fifo > 1 {
            return Err(SsResult::Invalid);
        }
        if classic(IP) {
            self.bx_receive(fifo, accept)
        } else {
            self.fd_receive(fifo, accept)
        }
    }
    /// Read protocol status only on an explicit query. FDCAN PSR.LEC and
    /// ECR.CEL have read side effects, so tick and TX paths use IR.BO.
    pub fn diagnostics(&mut self) -> [u32; 8] {
        if classic(IP) {
            let esr = self.read(0x18);
            let status = self.read(8);
            let a = self.read(12);
            let b = self.read(16);
            let over = ((a >> 4) & 1) << 3 | ((b >> 4) & 1) << 4;
            [
                (esr & 7) | over,
                (!status >> 26) & 7,
                a & 3,
                b & 3,
                (esr >> 16) & 255,
                (esr >> 24) & 255,
                (esr >> 4) & 7,
                esr,
            ]
        } else {
            let psr = self.read(0x44);
            let ecr = self.read(0x40);
            let a = self.read(Self::RX0);
            let b = self.read(Self::RX1);
            let over = ((a >> 25) & 1) << 3 | ((b >> 25) & 1) << 4;
            [
                ((psr >> 6) & 1) | (((psr >> 5) & 1) << 1) | (((psr >> 7) & 1) << 2) | over,
                self.read(Self::TXP) & 7,
                a & 0x7f,
                b & 0x7f,
                ecr & 255,
                (ecr >> 8) & 127,
                (psr & 7) | ((psr >> 4) & 0x70),
                psr,
            ]
        }
    }
}
impl<R: Registers, const IP: u8> TxPort for Controller<'_, R, IP> {
    fn submit(&mut self, frame: &Frame, taken: u8) -> Ss<u8> {
        let dlc = frame.dlc(self.has(FLEX), self.has(FAST))?;
        if classic(IP) {
            self.bx_send(frame, taken, dlc)
        } else {
            self.fd_send(frame, taken, dlc)
        }
    }
    fn sample(&mut self, index: u8) -> Sample {
        if index >= 3 {
            return Sample::Pending;
        }
        if classic(IP) {
            self.bx_sample(index)
        } else {
            self.fd_sample(index)
        }
    }
    fn bus_off(&mut self) -> bool {
        if classic(IP) {
            self.read(0x18) & 4 != 0
        } else {
            self.read(0x50) & (1 << if IP == FIXED { 19 } else { 25 }) != 0
        }
    }
    fn abort(&mut self, mask: u8) {
        if classic(IP) {
            let mut abort = 0;
            for i in 0..3 {
                if mask & (1 << i) != 0 {
                    abort |= 1 << (i * 8 + 7);
                }
            }
            self.write(8, abort);
        } else {
            self.write(Self::TXP + 8, u32::from(mask & 7));
        }
        self.io.fence();
    }
    fn retire(&mut self) -> Ss {
        if classic(IP) {
            self.bx_retire()
        } else {
            self.fd_retire()
        }
    }
    fn isolate(&mut self) {
        self.abort(7);
        self.io
            .update(self.base + if classic(IP) { 0 } else { 0x18 }, 0, 1);
        self.io.fence();
    }
}

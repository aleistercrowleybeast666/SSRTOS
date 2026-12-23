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

pub struct Controller<'a, R: Registers, const IP: u8> {
    io: &'a mut R,
    params: &'a Plan,
}
impl<'a, R: Registers, const IP: u8> Controller<'a, R, IP> {
    const DEVICE: Instance = match IP {
        BX => silicon::f407::CAN1,
        FIXED => silicon::g474::FDCAN1,
        RAM => silicon::h743::FDCAN1,
        _ => panic!("unsupported CAN IP"),
    };
    const BASE: u32 = Self::DEVICE.base;
    pub fn new(io: &'a mut R, params: &'a Plan) -> Self {
        Self { io, params }
    }
    fn has(&self, mode: u32) -> bool {
        self.params[FLAGS] & mode != 0
    }
    fn read(&mut self, offset: u32) -> u32 {
        self.io.read(Self::BASE + offset)
    }
    fn write(&mut self, offset: u32, value: u32) {
        self.io.write(Self::BASE + offset, value);
    }
    fn wait(&mut self, offset: u32, mask: u32, value: u32) -> Ss {
        ip::wait_samples::<128>(self.io, Self::BASE + offset, mask, value)
    }
    /// Gate is enabled only after the clock tree has selected the source.
    pub fn enable(&mut self) -> Ss {
        if self.params[1] != u32::from(IP)
            || self.params[FLAGS] & !31 != 0
            || self.params[14] == 0
            || self.params[14] > 2
            || (self.has(FAST) && !self.has(FLEX))
            || (IP == BX && self.has(FLEX))
            || (self.has(AUTO) && self.params[RETRIES] != 0)
        {
            return Err(SsResult::Invalid);
        }
        ip::clock(self.io, Self::DEVICE.enable, Self::DEVICE.bit);
        if IP == BX {
            self.bx_start()
        } else {
            self.fd_start()
        }
    }
    pub fn receive(&mut self, fifo: u32, accept: impl FnOnce(&Frame) -> Ss) -> Ss<Frame> {
        if fifo > 1 {
            return Err(SsResult::Invalid);
        }
        if IP == BX {
            self.bx_receive(fifo, accept)
        } else {
            self.fd_receive(fifo, accept)
        }
    }
    /// Read protocol status only on an explicit query. FDCAN PSR.LEC and
    /// ECR.CEL have read side effects, so tick and TX paths use IR.BO.
    pub fn diagnostics(&mut self) -> [u32; 8] {
        if IP == BX {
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
        if IP == BX {
            self.bx_send(frame, taken, dlc)
        } else {
            self.fd_send(frame, taken, dlc)
        }
    }
    fn sample(&mut self, index: u8) -> Sample {
        if index >= 3 {
            return Sample::Pending;
        }
        if IP == BX {
            self.bx_sample(index)
        } else {
            self.fd_sample(index)
        }
    }
    fn bus_off(&mut self) -> bool {
        if IP == BX {
            self.read(0x18) & 4 != 0
        } else {
            self.read(0x50) & (1 << if IP == FIXED { 19 } else { 25 }) != 0
        }
    }
    fn abort(&mut self, mask: u8) {
        if IP == BX {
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
        if IP == BX {
            self.bx_retire()
        } else {
            self.fd_retire()
        }
    }
    fn isolate(&mut self) {
        self.abort(7);
        self.io
            .update(Self::BASE + if IP == BX { 0 } else { 0x18 }, 0, 1);
        self.io.fence();
    }
}

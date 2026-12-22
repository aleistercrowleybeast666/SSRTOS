//! STM32 FDCAN, one standard-ID RX filter and FIFO 0. TX uses FIFO mode.
//! Fixed 500 kbit/s nominal rate, no bitrate switching. Internal loopback is
//! the default. Extended IDs, remote frames and DLC rounding are forbidden.
use crate::{ip, Registers};
use ss_core::{Ss, SsResult};

const LENGTHS: [usize; 16] = [0, 1, 2, 3, 4, 5, 6, 7, 8, 12, 16, 20, 24, 32, 48, 64];
const ELEMENT: u32 = 72;
const RX: u32 = 176;
const TX: u32 = 632;
const END: u32 = TX + 3 * ELEMENT;
const CCCR: u32 = 0x18;
const FDF: u32 = 1 << 21;
const INIT: u32 = 1;
const CCE: u32 = 2;
const TEST: u32 = 1 << 7;
const MON: u32 = 1 << 5;
const DAR: u32 = 1 << 6;
const FDOE: u32 = 1 << 8;
const LBCK: u32 = 1 << 4;

#[derive(Clone, Copy)]
pub(crate) struct Controller {
    pub base: u32,
    pub ram: u32,
    pub hz: u32,
    pub configurable: bool,
}

impl Controller {
    pub fn init(self, io: &mut impl Registers, rx_id: u32, external: bool) -> Ss {
        if rx_id > 0x7ff
            || !(8_000_000..=128_000_000).contains(&self.hz)
            || !self.hz.is_multiple_of(8_000_000)
        {
            return Err(SsResult::Invalid);
        }
        let b = self.base;
        io.update(b + CCCR, 1 << 4, 0);
        ip::wait(io, b + CCCR, 1 << 3, 0)?;
        io.update(b + CCCR, 0, INIT);
        ip::wait(io, b + CCCR, INIT, INIT)?;
        io.update(b + CCCR, 0, CCE);
        ip::wait(io, b + CCCR, CCE, CCE)?;
        let config = INIT | CCE | DAR | FDOE | if external { 0 } else { TEST | MON };
        io.write(b + CCCR, config);
        if !external {
            io.write(b + 0x10, LBCK);
        }
        // 16 time quanta, sample at 13/16. SJW=1, TSEG1=12, TSEG2=3.
        io.write(b + 0x1c, ((self.hz / 8_000_000 - 1) << 16) | (11 << 8) | 2);
        io.write(b + 0x50, u32::MAX);
        for offset in (0..END).step_by(4) {
            io.write(self.ram + offset, 0);
        }
        // Accept one 11-bit ID, reject nonmatching and remote frames.
        io.write(self.ram, (2 << 30) | (1 << 27) | (rx_id << 16) | 0x7ff);
        let reject = (2 << 4) | (2 << 2) | 3;
        if self.configurable {
            // H7 M_CAN offsets are relative to the message RAM. Use the
            // same 18-word elements and starts as the fixed G4 layout.
            io.write(b + 0x80, reject);
            io.write(b + 0x84, 1 << 16);
            io.write(b + 0x88, 0);
            io.write(b + 0xa0, (3 << 16) | RX);
            io.write(b + 0xb0, 0);
            io.write(b + 0xbc, 7);
            io.write(b + 0xc0, (3 << 24) | TX);
            io.write(b + 0xc8, 7);
        } else {
            io.write(b + 0x80, (1 << 16) | reject);
            io.write(b + 0xc0, 0);
        }
        io.fence();
        io.update(b + CCCR, INIT, 0);
        ip::wait(io, b + CCCR, INIT, 0)
    }

    pub fn send(self, io: &mut impl Registers, id: u32, data: &[u8], fd: bool) -> Ss {
        if id > 0x7ff || (!fd && data.len() > 8) {
            return Err(SsResult::Invalid);
        }
        let dlc = LENGTHS
            .iter()
            .position(|n| *n == data.len())
            .ok_or(SsResult::Invalid)?;
        let status = io.read(self.base + 0xc4);
        if status & (1 << 21) != 0 {
            return Err(SsResult::WouldBlock);
        }
        let index = (status >> 16) & 31;
        if index >= 3 {
            return Err(SsResult::Io);
        }
        let addr = self.ram + TX + index * ELEMENT;
        io.write(addr, id << 18);
        io.write(addr + 4, ((dlc as u32) << 16) | if fd { FDF } else { 0 });
        for (i, chunk) in data.chunks(4).enumerate() {
            let mut bytes = [0; 4];
            bytes[..chunk.len()].copy_from_slice(chunk);
            io.write(addr + 8 + i as u32 * 4, u32::from_le_bytes(bytes));
        }
        io.fence();
        io.write(
            self.base + if self.configurable { 0xd0 } else { 0xcc },
            1 << index,
        );
        Ok(())
    }

    pub fn receive(
        self,
        io: &mut impl Registers,
        id: u32,
        fd: bool,
        out: &mut [u8; 64],
    ) -> Ss<usize> {
        if id > 0x7ff {
            return Err(SsResult::Invalid);
        }
        let status_reg = self.base + if self.configurable { 0xa4 } else { 0x90 };
        let status = io.read(status_reg);
        if status & 0x7f == 0 {
            return Err(SsResult::WouldBlock);
        }
        let index = (status >> 8) & 63;
        if index >= 3 || status & 0x7f > 3 {
            return Err(SsResult::Io);
        }
        let addr = self.ram + RX + index * ELEMENT;
        io.fence();
        let first = io.read(addr);
        let second = io.read(addr + 4);
        let length = LENGTHS[((second >> 16) & 15) as usize];
        if first & (3 << 29) != 0 || second & (1 << 20) != 0 || (second & FDF == 0 && length > 8) {
            io.write(status_reg + 4, index);
            return Err(SsResult::Io);
        }
        // A caller with a different grant must not consume another ID.
        if (first >> 18) & 0x7ff != id || (second & FDF != 0) != fd {
            return Err(SsResult::WouldBlock);
        }
        for (i, chunk) in out[..length].chunks_mut(4).enumerate() {
            let raw = io.read(addr + 8 + (i as u32) * 4).to_le_bytes();
            chunk.copy_from_slice(&raw[..chunk.len()]);
        }
        io.fence();
        io.write(status_reg + 4, index);
        Ok(length)
    }
}

#[cfg(any(test, feature = "ip-can"))]
impl Controller {
    /// Revoke only silent, private loopback. RM0440 / RM0433: while INIT
    /// is acknowledged, setting CCE resets RX FIFOs and TX requests. Leave
    /// the filter, nominal clock, message RAM layout and other instances alone.
    pub(super) fn retire_loopback(self, io: &mut impl Registers) -> Ss {
        const LIMIT: usize = 128;
        const IR: u32 = 0x50;
        let b = self.base;
        let control = b + CCCR;
        let mode = TEST | MON | DAR | FDOE;
        if io.read(control) & (mode | INIT | CCE) != mode
            || io.read(b + 0x10) & LBCK == 0
            || io.read(b + 0x54) != 0
            || io.read(b + 0x5c) != 0
        {
            return Err(SsResult::State);
        }
        io.update(control, 0, INIT);
        ip::wait_samples::<LIMIT>(io, control, INIT, INIT)?;
        io.update(control, 0, CCE);
        ip::wait_samples::<LIMIT>(io, control, INIT | CCE, INIT | CCE)?;
        let flags = io.read(b + IR);
        io.write(b + IR, flags);
        io.fence();
        self.check_empty(io)?;
        io.update(control, INIT | CCE, 0);
        ip::wait_samples::<LIMIT>(io, control, INIT | CCE | mode, mode)?;
        self.check_empty(io)
    }

    fn check_empty(self, io: &mut impl Registers) -> Ss {
        let b = self.base;
        let rx = b + if self.configurable { 0xa4 } else { 0x90 };
        let tx = b + if self.configurable { 0xcc } else { 0xc8 };
        // RXF0S (including lost/full), TXBRP, TXBTO, TXBCF and IR.
        // The three configured transmit buffers are the only valid slots.
        if io.read(rx) != 0
            || io.read(tx) & 7 != 0
            || io.read(tx + 12) & 7 != 0
            || io.read(tx + 16) & 7 != 0
            || io.read(b + 0x50) != 0
        {
            return Err(SsResult::State);
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::model::Model;
    const CAN: Controller = Controller {
        base: 0x40006400,
        ram: 0x4000a400,
        hz: 16_000_000,
        configurable: false,
    };

    fn active_loopback() -> Model {
        let mut io = Model::default();
        io.map.insert(CAN.base + CCCR, TEST | MON | FDOE | DAR);
        io.map.insert(CAN.base + 0x10, LBCK);
        io.w1c.insert(CAN.base + 0x50, CAN.base + 0x50);
        io
    }

    #[test]
    fn retire_resets_fifo_and_tx_state_without_touching_shared_ram() {
        for configurable in [false, true] {
            let can = Controller {
                configurable,
                ..CAN
            };
            let mut io = active_loopback();
            io.map.insert(can.base + 0x50, 0x101);
            can.retire_loopback(&mut io).unwrap();
            let mode = TEST | MON | FDOE | DAR;
            assert_eq!(
                io.trace,
                [
                    (can.base + CCCR, mode | INIT),
                    (can.base + CCCR, mode | INIT | CCE),
                    (can.base + 0x50, 0x101),
                    (can.base + CCCR, mode),
                ]
            );
            for reg in if configurable {
                [0xa4, 0xcc, 0xd8, 0xdc]
            } else {
                [0x90, 0xc8, 0xd4, 0xd8]
            } {
                let mut io = active_loopback();
                io.map.insert(can.base + reg, 1);
                assert_eq!(can.retire_loopback(&mut io), Err(SsResult::State));
                assert_eq!(io.map[&(can.base + CCCR)], mode | INIT | CCE);
            }
        }
    }

    #[test]
    fn reject_live_interrupts_missing_loopback_and_unacknowledged_init() {
        for (reg, value) in [(0x54, 1), (0x5c, 1), (0x10, 0), (CCCR, FDOE)] {
            let mut io = active_loopback();
            io.map.insert(CAN.base + reg, value);
            assert_eq!(CAN.retire_loopback(&mut io), Err(SsResult::State));
            assert_eq!(io.writes, 0);
        }
        let mut io = active_loopback();
        let mode = TEST | MON | FDOE | DAR;
        io.sequence
            .entry(CAN.base + CCCR)
            .or_default()
            .extend([mode; 130]);
        assert_eq!(CAN.retire_loopback(&mut io), Err(SsResult::Timeout));
        assert_eq!(io.trace, [(CAN.base + CCCR, mode | INIT)]);
        assert!(io.reads <= 134);
        let mut io = active_loopback();
        io.w1c.clear();
        io.map.insert(CAN.base + 0x50, 1);
        assert_eq!(CAN.retire_loopback(&mut io), Err(SsResult::State));
    }

    #[test]
    fn internal_loopback_filter_bit_timing_and_all_dlc_values() {
        let mut io = Model::default();
        CAN.init(&mut io, 0x137, false).unwrap();
        assert_eq!(
            io.map[&(CAN.base + CCCR)] & (MON | TEST | FDOE | INIT),
            MON | TEST | FDOE
        );
        assert_eq!(io.map[&(CAN.base + 0x1c)], 0x10b02);
        assert_eq!(io.map[&CAN.ram], 0x893707ff);
        io.map.insert(CAN.base + 0xc4, 2 << 16);
        let data = core::array::from_fn::<u8, 64, _>(|i| i as u8 + 3);
        for bytes in 0..=65 {
            if !LENGTHS.contains(&bytes) {
                assert!(CAN.send(&mut io, 0x137, &[0; 65][..bytes], true).is_err());
                continue;
            }
            CAN.send(&mut io, 0x137, &data[..bytes], true).unwrap();
            assert_eq!(io.map[&(CAN.base + 0xcc)], 4);
            for offset in (0..ELEMENT).step_by(4) {
                let w = io.map[&(CAN.ram + TX + 2 * ELEMENT + offset)];
                io.map.insert(CAN.ram + RX + ELEMENT + offset, w);
            }
            io.map.insert(CAN.base + 0x90, 0x101);
            let mut out = [0xcc; 64];
            assert_eq!(CAN.receive(&mut io, 0x137, true, &mut out), Ok(bytes));
            assert_eq!(&out[..bytes], &data[..bytes]);
            assert_eq!(&out[bytes..], &[0xcc; 64][bytes..]);
            assert_eq!(io.map[&(CAN.base + 0x94)], 1);
        }
    }
    #[test]
    fn configurable_ip_uses_dedicated_fifo_registers() {
        let mut io = Model::default();
        let port = Controller {
            base: 0x4000_a000,
            ram: 0x4000_ac00,
            hz: 32_000_000,
            configurable: true,
        };
        let b = port.base;
        port.init(&mut io, 0x113, true).unwrap();
        assert_eq!(io.map[&(b + 0xa0)], (3 << 16) + 176);
        assert_eq!(io.map[&(b + 0xc0)], (3 << 24) + 632);
        assert_eq!(io.map[&(b + 0x1c)], 0x30b02);
        assert_eq!(io.map[&(b + CCCR)] & (MON | TEST | INIT), 0);
        port.send(&mut io, 0x113, &[4; 48], true).unwrap();
        assert_eq!(io.map[&(b + 0xd0)], 1);
        assert!(!io.map.contains_key(&(b + 0xcc)));
        io.map.insert(b + 0xa4, 1);
        io.map.insert(port.ram + 176, 0x113 << 18);
        io.map.insert(port.ram + 180, FDF | (1 << 16));
        io.map.insert(port.ram + 184, 0x42);
        let mut out = [0; 64];
        assert_eq!(port.receive(&mut io, 0x113, true, &mut out), Ok(1));
        assert_eq!(out[0], 0x42);
        assert_eq!(io.map[&(b + 0xa8)], 0);
    }
    #[test]
    fn full_invalid_and_unauthorized_fifos() {
        let mut io = Model::default();
        io.map.insert(CAN.base + 0xc4, 1 << 21);
        assert_eq!(
            CAN.send(&mut io, 1, &[0; 4], false),
            Err(SsResult::WouldBlock)
        );
        io.map.insert(CAN.base + 0xc4, 3 << 16);
        assert_eq!(CAN.send(&mut io, 1, &[0; 4], true), Err(SsResult::Io));
        assert!(CAN.send(&mut io, 2048, &[], true).is_err());
        io.map.insert(CAN.base + 0x90, 1);
        io.map.insert(CAN.ram + RX, 3 << 18);
        let mut out = [0; 64];
        assert_eq!(
            CAN.receive(&mut io, 5, false, &mut out),
            Err(SsResult::WouldBlock)
        );
        assert_eq!(io.writes, 0);
        io.map.insert(CAN.ram + RX, 1 << 29);
        assert_eq!(CAN.receive(&mut io, 0, false, &mut out), Err(SsResult::Io));
        assert_eq!(io.writes, 1);
    }
}

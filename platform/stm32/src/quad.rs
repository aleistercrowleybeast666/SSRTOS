//! QUADSPI indirect single-line mode. Address selection is static. These
//! are the control registers, not the memory-mapped external device.
use super::{
    ip,
    media_clock::Fixed,
    silicon::{g474 as g, h743 as h},
    Registers,
};
use ss_core::{Ss, SsResult};

pub(crate) struct Block<const G4: bool>;
impl<const G4: bool> Block<G4> {
    pub(crate) const CR: u32 = if G4 { g::QUADSPI } else { h::QUADSPI };
    pub(crate) const DCR: u32 = Self::CR + 4;
    pub(crate) const SR: u32 = Self::CR + 8;
    pub(crate) const FCR: u32 = Self::CR + 12;
    pub(crate) const DLR: u32 = Self::CR + 16;
    pub(crate) const CCR: u32 = Self::CR + 20;
    pub(crate) const AR: u32 = Self::CR + 24;
    pub(crate) const DR: u32 = Self::CR + 32;
    pub(crate) const BUSY: u32 = 1 << 5;
    pub(crate) const FIFO: u32 = if G4 { g::QUAD_FIFO } else { h::QUAD_FIFO };
    pub(crate) const LEVEL: u32 = (2 * Self::FIFO - 1) << 8;
    pub(crate) const CONFIG: u32 = (22 << 16) | (7 << 8);
    const GATE: u32 = if G4 {
        g::RCC + g::QUAD_GATE
    } else {
        h::RCC + h::QUAD_GATE
    };
    const BIT: u8 = if G4 {
        g::QUAD_BIT as u8
    } else {
        h::QUAD_BIT as u8
    };
    const MUX: u32 = if G4 {
        g::RCC + g::QUAD_MUX
    } else {
        h::RCC + h::QUAD_MUX
    };
    const SHIFT: u32 = if G4 { g::QUAD_SHIFT } else { h::QUAD_SHIFT };
    pub(crate) fn init<R: Registers>(io: &mut R) -> Ss {
        let control = Fixed::<R, G4>::QUAD;
        if control == 0 {
            return Err(SsResult::State);
        }
        if R::SERIAL_HZ.is_none() {
            io.update(Self::MUX, 3 << Self::SHIFT, 0);
        }
        ip::clock(io, Self::GATE, Self::BIT);
        if io.read(Self::SR) & (Self::BUSY | Self::LEVEL) != 0 {
            return Err(SsResult::Busy);
        }
        io.write(Self::CR, control & !1);
        io.write(Self::DCR, Self::CONFIG);
        io.write(Self::FCR, 0x1b);
        io.write(Self::CR, control);
        if io.read(Self::CR) != control || io.read(Self::DCR) != Self::CONFIG {
            return Err(SsResult::Io);
        }
        Ok(())
    }

    // Standard compatibility operation, ID or SFDP only. Every read
    // includes an opcode. Do not issue a data-only indirect read.
    pub(crate) fn identify<R: Registers>(io: &mut R, index: u32) -> Ss<u32> {
        let (count, ccr) = match index {
            0 => (3, 0x9f),
            1..=64 => (4, 0x5a | (1 << 10) | (2 << 12) | (8 << 18)),
            _ => return Err(SsResult::Invalid),
        };
        if io.read(Self::SR) & (Self::BUSY | Self::LEVEL) != 0 {
            return Err(SsResult::Busy);
        }
        io.write(Self::FCR, 0x1b);
        io.write(Self::DLR, count - 1);
        io.write(Self::CCR, ccr | (1 << 8) | (1 << 24) | (1 << 26));
        if index != 0 {
            io.write(Self::AR, (index - 1) * 4);
        }
        let result = (|| {
            for _ in 0..2048 {
                let sr = io.read(Self::SR);
                if sr & 1 != 0 {
                    return Err(SsResult::Io);
                }
                if sr & 2 == 0 {
                    continue;
                }
                if sr & Self::LEVEL != count << 8 {
                    return Err(SsResult::Io);
                }
                let mut data = [0u8; 4];
                for b in &mut data[..count as usize] {
                    *b = io.read_byte(Self::DR);
                }
                ip::wait(io, Self::SR, Self::BUSY | Self::LEVEL, 0)?;
                return Ok(if index == 0 {
                    u32::from_be_bytes(data) >> 8
                } else {
                    u32::from_le_bytes(data)
                });
            }
            Err(SsResult::Timeout)
        })();
        if result.is_err() {
            io.update(Self::CR, 0, 2);
            ip::wait(io, Self::SR, Self::BUSY | Self::LEVEL, 0)?;
        }
        io.write(Self::FCR, 0x1b);
        result
    }
}

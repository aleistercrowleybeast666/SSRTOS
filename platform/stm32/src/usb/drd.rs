//! The board clock plan owns USBSEL and oscillator startup. Recheck
//! both before touching USB. C071's CPU HSI is a separate oscillator.
use super::*;
use crate::silicon::c071::{RCC, USB_CRS as CRS};
const APB: u32 = RCC + 0x3c;
const SOURCE: u32 = RCC + 0x58;
const DEVICE: u32 = 1 << 13;
const CORRECTION: u32 = 1 << 16;

pub(crate) fn clocks(io: &mut impl Registers, selection: u32) -> Ss {
    let ready = match selection {
        0 => 1 << 23, // HSIUSB48
        1 => 1 << 17, // HSE at 48 MHz
        _ => return Err(SsResult::Invalid),
    };
    if io.read(SOURCE) & (1 << 12) != selection << 12 || io.read(RCC) & ready == 0 {
        return Err(SsResult::State);
    }
    let mask = DEVICE | if selection == 0 { CORRECTION } else { 0 };
    io.update(APB, 0, mask);
    io.fence();
    if io.read(APB) & mask != mask {
        return Err(SsResult::Io);
    }
    if selection == 0 {
        let sync = (2 << 28) | (0x22 << 16) | 47_999;
        io.update(CRS, 0x60, 0);
        io.write(CRS + 4, sync);
        io.update(CRS, 0, 0x60);
        io.fence();
        if io.read(CRS + 4) != sync || io.read(CRS) & 0x60 != 0x60 {
            return Err(SsResult::Io);
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::{clocks, APB, CORRECTION, CRS, DEVICE, RCC, SOURCE};
    use crate::model::Model;
    use ss_core::SsResult;

    #[test]
    fn source_checked_before_enable_and_no_oscillator_mutation() {
        let mut io = Model::default();
        assert_eq!(clocks(&mut io, 0), Err(SsResult::State));
        assert_eq!(clocks(&mut io, 2), Err(SsResult::Invalid));
        io.map.insert(RCC, (1 << 17) | (1 << 23));
        assert_eq!(clocks(&mut io, 1), Err(SsResult::State));
        assert!(io.trace.is_empty());
        io.map.insert(APB, 9);
        clocks(&mut io, 0).unwrap();
        assert_eq!(io.map[&APB], 9 | CORRECTION | DEVICE);
        assert_eq!(io.map[&CRS] & 0x60, 0x60);
        assert_eq!(io.map[&(CRS + 4)], (2 << 28) | (0x22 << 16) | 47_999);
        io.trace.clear();
        io.map.insert(SOURCE, 1 << 12);
        io.map.insert(APB, 1);
        clocks(&mut io, 1).unwrap();
        assert_eq!(io.trace, [(APB, 1 | DEVICE)]);
    }
}

//! Chip gates and full-speed core initialization. Only the boot path waits
//! for mode settling. The owner controls pull-up after the VBUS check.
use super::*;
use crate::{
    ip,
    silicon::{f407, h743},
};
use ss_arm::cycles;

fn gate<const H7: bool>(io: &mut impl Registers, word: u32) -> Ss {
    let (rcc, gate, reset, bit) = if H7 {
        let r = h743::RCC;
        let mux = (word >> 8) & 3;
        if !matches!(mux, 1 | 2) || (io.read(r + 0x54) >> 20) & 3 != mux {
            return Err(SsResult::State);
        }
        // PWR_CR3. Never silently switch a regulator already feeding the PHY.
        const POWER: u32 = 0x5802_480c;
        let regulator = (word >> 4) & 1;
        if regulator == 0 && io.read(POWER) & (1 << 25) != 0 {
            return Err(SsResult::State);
        }
        io.update(POWER, 0, 1 << 24 | regulator << 25);
        io.fence();
        if io.read(POWER) >> 24 & 3 != (1 | regulator << 1) {
            return Err(SsResult::Io);
        }
        if regulator == 1 {
            ip::wait_samples::<65536>(io, POWER, 1 << 26, 1 << 26)?;
        }
        (r, 0xd8, 0x80, 27)
    } else {
        let r = f407::RCC;
        // No dedicated USB mux on F405/407. PLL from HSE must be ready.
        if word & 0x310 != 0 || io.read(r) & (1 << 25) == 0 || io.read(r + 4) & (1 << 22) == 0 {
            return Err(SsResult::State);
        }
        (r, 0x34, 0x14, 7)
    };
    ip::clock(io, rcc + gate, bit);
    let mask = 1u32 << bit;
    if io.read(rcc + gate) & mask == 0 {
        return Err(SsResult::Io);
    }
    io.update(rcc + reset, 0, mask);
    io.fence();
    if io.read(rcc + reset) & mask == 0 {
        return Err(SsResult::Io);
    }
    io.update(rcc + reset, mask, 0);
    io.fence();
    if io.read(rcc + reset) & mask != 0 {
        return Err(SsResult::Io);
    }
    Ok(())
}

/// RM0090 / RM0433 force-device settling. No scheduler time source yet.
/// A working cycle counter avoids a conservative startup loop on fast parts.
/// Do not reset it or reconfigure the OS timer.
fn settle(io: &mut impl Registers, mhz: u32, reg: u32) -> Ss {
    let ticks = mhz * 30_000;
    if cycles::start(io) == cycles::Status::Counting {
        let base = io.read(cycles::CYCCNT);
        for _ in 0..ticks {
            if io.read(cycles::CYCCNT).wrapping_sub(base) >= ticks {
                return Ok(());
            }
        }
        return Err(SsResult::Timeout);
    }
    // One Device-memory read per iteration. This is before the scheduler.
    for _ in 0..ticks {
        let _ = io.read(reg);
    }
    Ok(())
}

pub fn prepare<const H7: bool>(io: &mut impl Registers, word: u32) -> Ss {
    let trdt = word & 15;
    let mhz = word >> 12;
    if word & 0xce0 != 0 || !(6..=15).contains(&trdt) || !(15..=480).contains(&mhz) {
        return Err(SsResult::Invalid);
    }
    gate::<H7>(io, word)?;
    let b = base::<H7>();
    io.write(b + AHB, 0);
    io.write(b + MASK, 0);
    io.update(b + USB_CFG, 0, 1 << 6);
    ip::wait(io, b + RESET_CTL, 1 << 31, 1 << 31)?;
    io.write(b + RESET_CTL, 1);
    ip::wait(io, b + RESET_CTL, 1, 0)?;
    io.fence();
    ip::wait(io, b + RESET_CTL, 1 << 31, 1 << 31)?;
    io.update(
        b + USB_CFG,
        (3 << 29) | (15 << 10),
        1 << 30 | 1 << 6 | trdt << 10,
    );
    settle(io, mhz, b + USB_CFG)?;
    if io.read(b + STATUS) & 1 != 0
        || io.read(b + USB_CFG) & ((3 << 29) | (15 << 10) | (1 << 6))
            != 1 << 30 | 1 << 6 | trdt << 10
    {
        return Err(SsResult::State);
    }
    io.write(b + 0xe00, 0); // keep PHY clocks running during suspend
    io.write(b + AHB, 0); // slave FIFO mode without DMA or global IRQ
    io.write(b + MASK, 0);
    io.write(b + DCTL, DISCONNECT);
    io.fence();
    if io.read(b + DCTL) & DISCONNECT == 0 {
        return Err(SsResult::Io);
    }
    if H7 {
        io.update(b + 0x38, 1 << 21, 1 << 16);
        io.update(b, 0, 3 << 6); // device B session valid, no VBUS sensing pin
    } else {
        io.update(b + 0x38, 3 << 18, 1 << 21 | 1 << 16);
    }
    io.write(b + DCFG, 3); // full speed on the embedded FS PHY
                           // RX and dedicated EP0/1/2 TX FIFOs, in words. 256 of the 320 available.
    io.write(b + 0x24, 128);
    io.write(b + 0x28, 32 << 16 | 128);
    io.write(b + 0x104, 32 << 16 | 160);
    io.write(b + 0x108, 64 << 16 | 192);
    io.write(b + 0x810, 0);
    io.write(b + 0x814, 0);
    io.write(b + 0x81c, 0);
    flush(io, b, ALL_TX)?;
    flush(io, b, ALL_RX)?;
    io.write(b + STATUS, BUS_FLAGS);
    io.fence();
    if io.read(b + AHB) & 0x21 != 0
        || io.read(b + DCFG) & 3 != 3
        || io.read(b + DCTL) & DISCONNECT == 0
        || io.read(b + 0x24) != 128
        || io.read(b + 0x108) != (64 << 16 | 192)
        || io.read(b + 0x38) & (1 << 16) == 0
    {
        return Err(SsResult::Io);
    }
    Ok(())
}

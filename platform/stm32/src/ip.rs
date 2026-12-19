//! Shared register-level transactions. Callers own RCC, pin selection and IRQs.
use super::{Device, Registers};
use ss_core::{Ss, SsResult};
use ss_driver::{Operation, Request};

pub fn clock(io: &mut impl Registers, enable: u32, bit: u8) {
    io.update(enable, 0, 1 << bit);
    let _ = io.read(enable);
    io.fence();
}

pub fn baud_divisor(clock_hz: u32, baud: u32) -> Ss<u32> {
    if !(1200..=1_000_000).contains(&baud) {
        return Err(SsResult::Invalid);
    }
    let div = (clock_hz + baud / 2) / baud;
    // 16x oversampling. Keep actual baud error below 2% before clock tolerance.
    if !(16..=65535).contains(&div)
        || u64::from((baud * div).abs_diff(clock_hz)) * 50 > u64::from(baud) * u64::from(div)
    {
        return Err(SsResult::Invalid);
    }
    Ok(div)
}

pub fn uart_v1_init(io: &mut impl Registers, base: u32, hz: u32, baud: u32) -> Ss {
    let div = baud_divisor(hz, baud)?;
    io.write(base + 12, 0);
    io.write(base + 8, div);
    io.write(base + 12, (1 << 13) | (1 << 3) | (1 << 2));
    Ok(())
}

pub fn uart_v1(io: &mut impl Registers, base: u32, r: Request) -> Ss<u32> {
    let sr = io.read(base);
    match r.op {
        Operation::UartTx if r.value <= 255 => {
            if sr & (1 << 7) == 0 {
                return Err(SsResult::WouldBlock);
            }
            io.write(base + 4, r.value);
            Ok(0)
        }
        Operation::UartRx => {
            if sr & 15 != 0 {
                let _ = io.read(base + 4);
                return Err(SsResult::Io);
            }
            if sr & (1 << 5) == 0 {
                return Err(SsResult::WouldBlock);
            }
            Ok(io.read(base + 4) & 255)
        }
        _ => Err(SsResult::Invalid),
    }
}

/// One-microsecond timebase. Advanced timers keep MOE clear unless a channel
/// was explicitly selected. Only channel 1, up-counting PWM mode 1 is used.
pub fn timer_init(io: &mut impl Registers, base: u32, hz: u32, d: Device, advanced: bool) -> Ss {
    if hz < 1_000_000 || !hz.is_multiple_of(1_000_000) || d.parameter == 0 {
        return Err(SsResult::Invalid);
    }
    io.write(base, 0);
    io.write(base + 0x28, hz / 1_000_000 - 1);
    io.write(base + 0x2c, d.parameter - 1);
    if d.outputs & 1 != 0 {
        io.write(base + 0x34, 0);
        io.write(base + 0x18, 0x68);
        io.write(base + 0x20, 1);
        if advanced {
            io.write(base + 0x44, 1 << 15);
        }
    }
    io.write(base + 0x14, 1);
    io.write(base, 0x81);
    Ok(())
}

pub fn gpio(
    io: &mut impl Registers,
    base: u32,
    idr: u32,
    bsrr: u32,
    d: Device,
    r: Request,
) -> Ss<u32> {
    let x = r.endpoint;
    if x >= 16 || d.mask & (1 << x) == 0 {
        return Err(SsResult::Invalid);
    }
    match r.op {
        Operation::PinRead => Ok((io.read(base + idr) >> x) & 1),
        Operation::PinWrite if d.outputs & (1 << x) == 0 => Err(SsResult::Denied),
        Operation::PinWrite if r.value <= 1 => {
            io.write(base + bsrr, 1 << (x + if r.value == 0 { 16 } else { 0 }));
            Ok(0)
        }
        _ => Err(SsResult::Invalid),
    }
}

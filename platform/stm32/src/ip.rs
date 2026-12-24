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
    #[cfg(any(test, feature = "timer-control"))]
    if d.mask == 1 && d.outputs == 0 {
        return super::timer::initialize(io, base, d.parameter, advanced);
    }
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

/// Regular sequence of one 12-bit sample, G4 and H7 register layout.
/// Callers have already checked the instance's actual channel selection.
pub fn adc_single(io: &mut impl Registers, adc: u32, channel: u32) -> Ss<u32> {
    if io.read(adc + 8) & 4 != 0 {
        return Err(SsResult::Busy);
    }
    io.write(adc + 0x30, channel << 6);
    io.write(adc, 0x1c); // W1C: EOC, EOS, OVR
    io.update(adc + 8, 0, 4);
    wait(io, adc, 4, 4)?;
    if io.read(adc) & (1 << 4) != 0 {
        return Err(SsResult::Overflow);
    }
    Ok(io.read(adc + 0x40) & 4095)
}

pub fn wait(io: &mut impl Registers, reg: u32, mask: u32, expected: u32) -> Ss {
    wait_samples::<2048>(io, reg, mask, expected)
}

pub fn wait_samples<const LIMIT: usize>(
    io: &mut impl Registers,
    reg: u32,
    mask: u32,
    expected: u32,
) -> Ss {
    for _ in 0..LIMIT {
        if io.read(reg) & mask == expected {
            return Ok(());
        }
    }
    Err(SsResult::Timeout)
}

pub fn pin_v2(io: &mut impl Registers, enable: u32, bank0: u32, p: super::Pin) -> Ss {
    let last = if bank0 == super::silicon::h743::GPIOA { 10 } else { 8 };
    if p.bank > last || p.index >= 16 || p.mode > 3 || p.af >= 16 || p.pull > 2 || p.speed > 3 {
        return Err(SsResult::Invalid);
    }
    let base = bank0 + 0x400 * u32::from(p.bank);
    let pin = p.index;
    clock(io, enable, p.bank);
    if p.mode == 1 {
        io.write(base + 0x18, 1 << (if p.high { pin } else { pin + 16 }));
    }
    io.update(base + 4, 1 << pin, u32::from(p.open_drain) << pin);
    io.update(base + 8, 3 << (pin * 2), u32::from(p.speed) << (pin * 2));
    io.update(base + 12, 3 << (pin * 2), u32::from(p.pull) << (pin * 2));
    if p.mode == 2 {
        let af = base + 0x20 + u32::from(pin / 8) * 4;
        let shift = (pin % 8) * 4;
        io.update(af, 15 << shift, u32::from(p.af) << shift);
    }
    io.update(base, 3 << (pin * 2), u32::from(p.mode) << (pin * 2));
    Ok(())
}

pub fn uart_v2_init(
    io: &mut impl Registers,
    base: u32,
    hz: u32,
    baud: u32,
    internal_rx_low: bool,
) -> Ss {
    let div = baud_divisor(hz, baud)?;
    io.write(base, 0);
    if internal_rx_low {
        // Only the pin-free G4/H7 USART2 bench has a low disconnected
        // input. Set CR2.RXINV while UE=0 so that low means idle. Keep
        // TX polarity and framing/error detection exactly as configured.
        const RXINV: u32 = 1 << 16;
        io.update(base + 4, 0, RXINV);
        io.fence();
        if io.read(base + 4) & RXINV == 0 {
            return Err(SsResult::Fault);
        }
    }
    io.write(base + 0x0c, div);
    io.write(base, 1 | (1 << 3) | (1 << 2));
    wait(io, base + 0x1c, 3 << 21, 3 << 21)
}

pub fn uart_v2(io: &mut impl Registers, base: u32, r: Request) -> Ss<u32> {
    let sr = io.read(base + 0x1c);
    match r.op {
        Operation::UartTx if r.value <= 255 => {
            if sr & (1 << 7) == 0 {
                return Err(SsResult::WouldBlock);
            }
            io.write(base + 0x28, r.value);
            Ok(0)
        }
        Operation::UartRx => {
            if sr & 15 != 0 {
                io.write(base + 0x20, sr & 15);
                let _ = io.read(base + 0x24);
                return Err(SsResult::Io);
            }
            if sr & (1 << 5) == 0 {
                return Err(SsResult::WouldBlock);
            }
            Ok(io.read(base + 0x24) & 255)
        }
        _ => Err(SsResult::Invalid),
    }
}

pub fn enable_irq(io: &mut impl Registers, irq: u32) {
    let shift = (irq % 4) * 8;
    io.update(0xe000_e400 + (irq / 4) * 4, 255 << shift, 0xa0 << shift);
    io.write(0xe000_e280 + (irq / 32) * 4, 1 << (irq % 32));
    io.write(0xe000_e100 + (irq / 32) * 4, 1 << (irq % 32));
    io.fence();
}

#[inline(always)]
pub(crate) fn flash_word(address: u32, configured: u32, maximum: u32) -> bool {
    configured <= maximum
        && configured >= 4
        && address & 3 == 0
        && address.wrapping_sub(0x0800_0000) <= configured - 4
}
#[cfg(test)]
#[test]
fn configured_internal_flash_does_not_extend_to_larger_density() {
    for bytes in [64, 128, 256, 512, 1024, 2048].map(|n| n * 1024) {
        let end = 0x0800_0000 + bytes;
        assert!(flash_word(end - 4, bytes, bytes));
        for bad in [0x07ff_fffc, end - 3, end, u32::MAX] {
            assert!(!flash_word(bad, bytes, 2048 * 1024));
        }
        assert!(!flash_word(0x0800_0000, bytes, bytes - 1));
    }
    assert!(!flash_word(0x0800_0000, 0, 65536));
}

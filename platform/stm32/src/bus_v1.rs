//! STM32F1/F4 legacy SPI and I2C controllers at reset bus clocks.
//! Called with exclusive access from the platform backend. The one-byte
//! master-receive ADDR/STOP pair runs within the SVC critical section.
use super::{ip, Registers};
use ss_core::{Ss, SsResult};

pub fn spi_init(io: &mut impl Registers, base: u32, mode: u32) {
    // Master, software NSS, PCLK2/16, 8-bit MSB first.
    io.write(base, 0x300 | (3 << 3) | (1 << 2) | (1 << 6) | mode);
}

pub fn spi(io: &mut impl Registers, base: u32, bsrr: u32, value: u32, n: u8) -> Ss<u32> {
    io.write(bsrr, 1 << (4 + 16));
    let result = (|| {
        let mut value_in = 0;
        for i in (0..n).rev() {
            ip::wait(io, base + 8, 2, 2)?;
            io.write_byte(base + 12, (value >> (8 * i)) as u8);
            ip::wait(io, base + 8, 1, 1)?;
            value_in = (value_in << 8) | u32::from(io.read_byte(base + 12));
        }
        ip::wait(io, base + 8, 1 << 7, 0)?;
        if io.read(base + 8) & 0x70 != 0 {
            return Err(SsResult::Io);
        }
        Ok(value_in)
    })();
    io.write(bsrr, 1 << 4);
    result
}

pub fn i2c_init(io: &mut impl Registers, base: u32, mhz: u32) {
    // Standard mode at 100 kHz, TRISE for a maximum of 1000 ns.
    io.write(base, 0);
    io.write(base + 4, mhz);
    io.write(base + 0x1c, 5 * mhz);
    io.write(base + 0x20, mhz + 1);
    io.write(base, 1);
}

// GPIO reads are volatile on target. Even at one cycle per iteration
// the 16 MHz profile provides more than a standard-mode half period.
fn i2c_delay(io: &mut impl Registers, idr: u32) {
    for _ in 0..96 {
        let _ = io.read(idr);
    }
}

// The caller switches both lines to GPIO open drain and restores the
// saved pin mux even if the slave is still holding SCL or SDA low.
pub fn i2c_pulses(io: &mut impl Registers, idr: u32, bsrr: u32, scl: u32) -> Ss {
    let sda = scl << 1;
    let mask = scl | sda;

    ip::wait(io, idr, scl, scl)?;
    for _ in 0..9 {
        if io.read(idr) & sda != 0 {
            break;
        }
        io.write(bsrr, scl << 16);
        i2c_delay(io, idr);
        io.write(bsrr, scl);
        ip::wait(io, idr, scl, scl)?;
        i2c_delay(io, idr);
    }
    if io.read(idr) & sda == 0 {
        return Err(SsResult::Busy);
    }
    // STOP from an idle bus without a spurious START.
    io.write(bsrr, scl << 16);
    i2c_delay(io, idr);
    io.write(bsrr, sda << 16);
    i2c_delay(io, idr);
    io.write(bsrr, scl);
    ip::wait(io, idr, scl, scl)?;
    i2c_delay(io, idr);
    io.write(bsrr, sda);
    i2c_delay(io, idr);
    ip::wait(io, idr, mask, mask)
}

fn i2c_flag(io: &mut impl Registers, base: u32, mask: u32) -> Ss {
    for _ in 0..2048 {
        let sr = io.read(base + 0x14);
        if sr & 0xdf00 != 0 {
            return Err(SsResult::Io);
        }
        if sr & mask == mask {
            return Ok(());
        }
    }
    Err(SsResult::Timeout)
}
fn i2c_address(io: &mut impl Registers, base: u32, address: u32, read: bool) -> Ss {
    io.update(base, 0, 1 << 8);
    i2c_flag(io, base, 1)?;
    io.write(base + 0x10, address << 1 | u32::from(read));
    i2c_flag(io, base, 2)?;
    if read {
        io.update(base, (1 << 10) | (1 << 11), 0);
    }
    // The preceding SR1 read followed by SR2 clears ADDR.
    let _ = io.read(base + 0x18);
    Ok(())
}

pub fn i2c(io: &mut impl Registers, base: u32, address: u32, value: u32, read: bool) -> Ss<u32> {
    ip::wait(io, base + 0x18, 2, 0)?;
    let result = (|| {
        i2c_address(io, base, address, false)?;
        i2c_flag(io, base, 1 << 7)?;
        io.write(base + 0x10, value & 255);
        if read {
            i2c_flag(io, base, 4)?;
            i2c_address(io, base, address, true)?;
            io.update(base, 0, 1 << 9);
            i2c_flag(io, base, 1 << 6)?;
            Ok(io.read(base + 0x10) & 255)
        } else {
            i2c_flag(io, base, 1 << 7)?;
            io.write(base + 0x10, value >> 8 & 255);
            i2c_flag(io, base, 4)?;
            io.update(base, 0, 1 << 9);
            Ok(0)
        }
    })();
    if result.is_err() {
        if io.read(base + 0x18) & 1 != 0 {
            io.update(base, 0, 1 << 9);
        }
        io.write(base + 0x14, 0);
    }
    let value = result?;
    // Wait for the STOP to release the bus, then reject a late AF/BERR.
    ip::wait(io, base + 0x18, 2, 0)?;
    if io.read(base + 0x14) & 0xdf00 != 0 {
        io.write(base + 0x14, 0);
        return Err(SsResult::Io);
    }
    Ok(value)
}

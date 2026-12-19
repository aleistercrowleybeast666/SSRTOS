//! STM32F407VG reference profile. Reset HSI = 16 MHz, APB1/2 undivided.
//! Bounded register polling. No pad, clock or DMA changes for disabled devices.
use super::{ip, Registers};
pub use super::{Device, Kind, Pin};
use ss_core::{Ss, SsResult};
use ss_driver::{Backend, Operation, Request};
const RCC: u32 = 0x4002_3800;
const AHB1: u32 = RCC + 0x30;
const APB1: u32 = RCC + 0x40;
const APB2: u32 = RCC + 0x44;
const GPIO: u32 = 0x4002_0000;
const UART1: u32 = 0x4001_1000;
const UART: u32 = 0x4000_4400;
const SPI: u32 = 0x4001_3000;
const I2C: u32 = 0x4000_5400;
const I2C2: u32 = 0x4000_5800;
const CAN: u32 = 0x4000_6400;
const TIM: u32 = 0x4000_0000;
const ADC: u32 = 0x4001_2000;
const DAC: u32 = 0x4000_7400;
const SD: u32 = 0x4001_2c00;
const DMA1: u32 = 0x4002_6000;
const STREAM6: u32 = DMA1 + 0xa0;
const DMA_MASK: u32 = 0x3d << 16;
const HSI: u32 = 16_000_000;
const POLLS: usize = 2048;

pub struct F407<'a, R: Registers> {
    pub io: R,
    pub devices: &'a [Device],
}
impl<R: Registers> F407<'_, R> {
    pub const DMA_IRQ: u32 = 17;
    fn clock(&mut self, reg: u32, bit: u8) {
        ip::clock(&mut self.io, reg, bit);
    }
    fn wait(&mut self, address: u32, mask: u32, expected: u32) -> Ss {
        ip::wait(&mut self.io, address, mask, expected)
    }
    pub fn configure_pin(&mut self, p: Pin) -> Ss {
        ip::pin_v2(&mut self.io, AHB1, GPIO, p)
    }
    #[cfg(any(test, feature = "timer-control"))]
    /// Only internal compare mode can be reconfigured dynamically.
    pub fn timer_command(&mut self, id: u16, command: ss_driver::TimerCommand) -> Ss<u32> {
        let d = *self.devices.get(id as usize).ok_or(SsResult::Invalid)?;
        if !d.enabled || d.kind != Kind::Tim2 || d.mask != 1 || d.outputs != 0 {
            return Err(SsResult::Unsupported);
        }
        super::timer::command(&mut self.io, TIM, d.parameter, false, command)
    }
    pub fn init(&mut self, d: Device) -> Ss {
        if !d.enabled {
            return Ok(());
        }
        match d.kind {
            Kind::Gpio(bank) if bank <= 8 => self.clock(AHB1, bank),
            Kind::Gpio(_) => return Err(SsResult::Invalid),
            Kind::Usart1 => {
                self.clock(APB2, 4);
                ip::uart_v1_init(&mut self.io, UART1, HSI, d.parameter)?;
            }
            Kind::Usart2 => {
                if !(1200..=1_000_000).contains(&d.parameter) {
                    return Err(SsResult::Invalid);
                }
                self.clock(APB1, 17);
                ip::uart_v1_init(&mut self.io, UART, HSI, d.parameter)?;
                if d.dma {
                    self.clock(AHB1, 21);
                    ip::enable_irq(&mut self.io, Self::DMA_IRQ);
                }
            }
            Kind::Spi1 => {
                if d.parameter > 3 {
                    return Err(SsResult::Invalid);
                }
                self.clock(APB2, 12);
                // Master, software NSS, APB2/16, 8-bit MSB first.
                self.io
                    .write(SPI, 0x300 | (3 << 3) | (1 << 2) | (1 << 6) | d.parameter);
            }
            Kind::I2c1 | Kind::I2c2 => {
                let (base, gate) = if d.kind == Kind::I2c1 {
                    (I2C, 21)
                } else {
                    (I2C2, 22)
                };
                self.clock(APB1, gate);
                self.i2c_init(base);
            }
            Kind::Can1 => {
                self.clock(APB1, 25);
                self.io.write(CAN, 1);
                self.wait(CAN + 4, 1, 1)?;
                // 500 kbit/s at HSI. Default is silent internal loopback.
                self.io.write(
                    CAN + 0x1c,
                    0x001c_0001 | if d.parameter == 0 { 3 << 30 } else { 0 },
                );
                self.io.update(CAN + 0x200, 0, 1);
                self.io.update(CAN + 0x21c, 1, 0);
                self.io.update(CAN + 0x204, 1, 0);
                self.io.update(CAN + 0x20c, 0, 1);
                self.io.update(CAN + 0x214, 1, 0);
                self.io.write(CAN + 0x240, 0);
                self.io.write(CAN + 0x244, 6); // Standard data frames only.
                self.io.update(CAN + 0x21c, 0, 1);
                self.io.update(CAN + 0x200, 1, 0);
                self.io.write(CAN, 1 << 4);
                self.wait(CAN + 4, 1, 0)?;
            }
            Kind::Tim2 => {
                if d.parameter == 0 {
                    return Err(SsResult::Invalid);
                }
                self.clock(APB1, 0);
                ip::timer_init(&mut self.io, TIM, HSI, d, false)?;
            }
            Kind::Adc1 => {
                self.clock(APB2, 8);
                if d.parameter == 17 {
                    // TSVREFE in the common CCR. Channel 17 uses the longest
                    // sampling window (480 clocks at PCLK2/2).
                    self.io.update(ADC + 0x304, 0, 1 << 23);
                    self.io.update(ADC + 0x0c, 7 << 21, 7 << 21);
                    for _ in 0..512 {
                        let _ = self.io.read(ADC);
                    }
                }
                self.io.write(ADC + 0x10, 0x1b6d_b6db);
                self.io.write(ADC + 8, 1);
                // Read back ADON. The first sample is requested by a thread.
                let _ = self.io.read(ADC + 8);
            }
            Kind::Dac => {
                self.clock(APB1, 29);
                self.io.write(DAC + 8, 0);
                self.io.write(DAC, 1);
            }
            Kind::Sdio => {
                // Dedicated 48 MHz PLLQ. SYSCLK remains HSI throughout.
                if self.io.read(RCC) & (1 << 24) != 0 {
                    return Err(SsResult::Busy);
                }
                self.io.write(RCC + 4, (7 << 24) | (336 << 6) | 16);
                self.io.update(RCC, 0, 1 << 24);
                self.wait(RCC, 1 << 25, 1 << 25)?;
                self.clock(APB2, 11);
                self.io.write(SD, 3);
                self.io.write(SD + 4, (1 << 8) | 118);
            }
            Kind::Flash => {}
            _ => return Err(SsResult::Unsupported),
        }
        Ok(())
    }
    fn spi(&mut self, value: u32, n: u8) -> Ss<u32> {
        self.io.write(GPIO + 0x18, 1 << (4 + 16));
        let result = (|| {
            let mut value_in = 0;
            for i in (0..n).rev() {
                self.wait(SPI + 8, 2, 2)?;
                self.io.write_byte(SPI + 12, (value >> (8 * i)) as u8);
                self.wait(SPI + 8, 1, 1)?;
                value_in = (value_in << 8) | u32::from(self.io.read_byte(SPI + 12));
            }
            self.wait(SPI + 8, 1 << 7, 0)?;
            if self.io.read(SPI + 8) & 0x70 != 0 {
                return Err(SsResult::Io);
            }
            Ok(value_in)
        })();
        self.io.write(GPIO + 0x18, 1 << 4);
        result
    }
    fn i2c_init(&mut self, base: u32) {
        // PCLK1 = 16 MHz, standard mode 100 kHz, 1000 ns rise limit.
        self.io.write(base, 0);
        self.io.write(base + 4, 16);
        self.io.write(base + 0x1c, 80);
        self.io.write(base + 0x20, 17);
        self.io.write(base, 1);
    }

    // AHB1 reads are volatile on target. Even at one cycle per iteration
    // the 16 MHz profile provides more than a standard-mode half period.
    fn i2c_delay(&mut self, idr: u32) {
        for _ in 0..96 {
            let _ = self.io.read(idr);
        }
    }
    // UM10204 3.1.16. Only for an explicitly declared single-master bus.
    // The pin plan already set OTYPER to open drain. Never force a line high.
    fn i2c_clear(&mut self, base: u32) -> Ss {
        let first = if base == I2C { 6 } else { 10 };
        let gpio = GPIO + 0x400;
        let idr = gpio + 0x10;
        let bsrr = gpio + 0x18;
        let scl = 1 << first;
        let sda = scl << 1;
        let mask = scl | sda;
        if self.io.read(gpio + 4) & mask != mask {
            return Err(SsResult::State);
        }
        let mode = self.io.read(gpio);
        let odr = self.io.read(gpio + 0x14);
        self.io.write(base, 0);
        self.io.write(bsrr, mask);
        self.io.update(gpio, 15 << (2 * first), 5 << (2 * first));
        let result = (|| {
            self.wait(idr, scl, scl)?;
            for _ in 0..9 {
                if self.io.read(idr) & sda != 0 {
                    break;
                }
                self.io.write(bsrr, scl << 16);
                self.i2c_delay(idr);
                self.io.write(bsrr, scl);
                self.wait(idr, scl, scl)?;
                self.i2c_delay(idr);
            }
            if self.io.read(idr) & sda == 0 {
                return Err(SsResult::Busy);
            }
            // STOP from an idle bus without a spurious START.
            self.io.write(bsrr, scl << 16);
            self.i2c_delay(idr);
            self.io.write(bsrr, sda << 16);
            self.i2c_delay(idr);
            self.io.write(bsrr, scl);
            self.wait(idr, scl, scl)?;
            self.i2c_delay(idr);
            self.io.write(bsrr, sda);
            self.i2c_delay(idr);
            self.wait(idr, mask, mask)
        })();
        self.io.write(bsrr, mask);
        self.io.write(gpio, mode);
        self.io.write(bsrr, (odr & mask) | ((!odr & mask) << 16));
        self.io.write(base, 1 << 15);
        self.i2c_init(base);
        result
    }
    fn i2c_flag(&mut self, base: u32, mask: u32) -> Ss {
        for _ in 0..POLLS {
            let sr = self.io.read(base + 0x14);
            if sr & 0xdf00 != 0 {
                return Err(SsResult::Io);
            }
            if sr & mask == mask {
                return Ok(());
            }
        }
        Err(SsResult::Timeout)
    }
    fn i2c_address(&mut self, base: u32, address: u32, read: bool) -> Ss {
        self.io.update(base, 0, 1 << 8);
        self.i2c_flag(base, 1)?;
        self.io.write(base + 0x10, address << 1 | u32::from(read));
        self.i2c_flag(base, 2)?;
        if read {
            self.io.update(base, (1 << 10) | (1 << 11), 0);
        }
        // The preceding SR1 read followed by SR2 clears ADDR.
        let _ = self.io.read(base + 0x18);
        Ok(())
    }
    fn i2c(&mut self, base: u32, clear: bool, address: u32, value: u32, read: bool) -> Ss<u32> {
        if !(8..=119).contains(&address) {
            return Err(SsResult::Invalid);
        }
        if clear && self.io.read(base + 0x18) & 2 != 0 {
            self.i2c_clear(base)?;
        }
        self.wait(base + 0x18, 2, 0)?;
        let result = (|| {
            self.i2c_address(base, address, false)?;
            self.i2c_flag(base, 1 << 7)?;
            self.io.write(base + 0x10, value & 255);
            if read {
                self.i2c_flag(base, 4)?;
                self.i2c_address(base, address, true)?;
                self.io.update(base, 0, 1 << 9);
                self.i2c_flag(base, 1 << 6)?;
                Ok(self.io.read(base + 0x10) & 255)
            } else {
                self.i2c_flag(base, 1 << 7)?;
                self.io.write(base + 0x10, value >> 8 & 255);
                self.i2c_flag(base, 4)?;
                self.io.update(base, 0, 1 << 9);
                Ok(0)
            }
        })();
        if result.is_err() {
            if self.io.read(base + 0x18) & 1 != 0 {
                self.io.update(base, 0, 1 << 9);
            }
            self.io.write(base + 0x14, 0);
        }
        let value = result?;
        // Wait for the STOP to release the bus, then reject a late AF/BERR.
        self.wait(base + 0x18, 2, 0)?;
        if self.io.read(base + 0x14) & 0xdf00 != 0 {
            self.io.write(base + 0x14, 0);
            return Err(SsResult::Io);
        }
        Ok(value)
    }
    fn sd_command(&mut self, index: u32, arg: u32) -> Ss<u32> {
        // Identification commands only. No block writes, erase or card lock.
        if !matches!(index, 0 | 8 | 13 | 41 | 55) {
            return Err(SsResult::Unsupported);
        }
        self.io.write(SD + 0x38, 0x7ff);
        self.io.write(SD + 8, arg);
        self.io.write(
            SD + 12,
            index | (1 << 10) | if index == 0 { 0 } else { 1 << 6 },
        );
        for _ in 0..POLLS {
            let sr = self.io.read(SD + 0x34);
            if sr & 4 != 0 {
                return Err(SsResult::Timeout);
            }
            if sr & 1 != 0 && index != 41 {
                return Err(SsResult::Io);
            }
            if sr & 0xc0 != 0 || (index == 41 && sr & 1 != 0) {
                return Ok(if index == 0 {
                    0
                } else {
                    self.io.read(SD + 0x14)
                });
            }
        }
        Err(SsResult::Timeout)
    }
    /// Only a trusted staging buffer in DMA-visible SRAM is accepted.
    pub fn dma_start(&mut self, source: u32, len: u32) -> Ss {
        if !(1..=64).contains(&len) || source < 0x2000_0000 || source > 0x2002_0000 - len {
            return Err(SsResult::Invalid);
        }
        if self.io.read(STREAM6) & 1 != 0 {
            return Err(SsResult::Busy);
        }
        self.io.write(DMA1 + 12, DMA_MASK);
        self.io.write(STREAM6 + 4, len);
        self.io.write(STREAM6 + 8, UART + 4);
        self.io.write(STREAM6 + 12, source);
        self.io.write(STREAM6 + 20, 0);
        let config = (4 << 25) | (1 << 10) | (1 << 6) | (1 << 4) | (1 << 2) | (1 << 1);
        self.io.write(STREAM6, config);
        self.io.fence();
        self.io.write(STREAM6, config | 1);
        self.io.fence();
        self.io.update(UART + 0x14, 0, 1 << 7);
        Ok(())
    }
    pub fn dma_irq(&mut self) -> Option<Ss> {
        let flags = self.io.read(DMA1 + 4) & DMA_MASK;
        // RM0090 section 10.3. Direct-mode TX can assert FEIF on a
        // transient underrun. The request remains pending until served.
        // FEIE is disabled. FEIF alone must never complete a transaction.
        let errors = flags & (0x0c << 16);
        let complete = flags & (1 << 21) != 0;
        if !complete && errors == 0 {
            return None;
        }
        let remaining = self.io.read(STREAM6 + 4);
        self.io.write(DMA1 + 12, flags);
        Some(if errors != 0 || !complete || remaining != 0 {
            Err(SsResult::Io)
        } else {
            Ok(())
        })
    }
    pub fn dma_stop(&mut self) -> Ss {
        self.io.update(UART + 0x14, 1 << 7, 0);
        self.io.update(STREAM6, 1, 0);
        self.wait(STREAM6, 1, 0)?;
        self.io.write(DMA1 + 12, DMA_MASK);
        self.io.fence();
        Ok(())
    }
}

impl<R: Registers> Backend for F407<'_, R> {
    fn transfer(&mut self, r: Request) -> Ss<u32> {
        let d = *self
            .devices
            .get(r.device as usize)
            .ok_or(SsResult::Invalid)?;
        if !d.enabled {
            return Err(SsResult::State);
        }
        let x = r.endpoint;
        let v = r.value;
        use Operation::*;
        match (d.kind, r.op) {
            (Kind::Gpio(bank), PinRead | PinWrite) if bank <= 8 => {
                return ip::gpio(
                    &mut self.io,
                    GPIO + 0x400 * u32::from(bank),
                    0x10,
                    0x18,
                    d,
                    r,
                )
            }
            (Kind::Usart1, UartTx | UartRx) => return ip::uart_v1(&mut self.io, UART1, r),
            (Kind::Usart2, UartTx | UartRx) => return ip::uart_v1(&mut self.io, UART, r),
            (Kind::Spi1, SpiByte) if x == 0 && v <= 255 => return self.spi(v, 1),
            (Kind::Spi1, SpiWord) if x == 0 && v <= 65535 => return self.spi(v, 2),
            (Kind::I2c1, I2cRead) if v <= 255 => {
                return self.i2c(I2C, d.parameter == 1, x, v, true)
            }
            (Kind::I2c1, I2cWrite) if v <= 65535 => {
                return self.i2c(I2C, d.parameter == 1, x, v, false)
            }
            (Kind::I2c2, I2cRead) if v <= 255 => {
                return self.i2c(I2C2, d.parameter == 1, x, v, true)
            }
            (Kind::I2c2, I2cWrite) if v <= 65535 => {
                return self.i2c(I2C2, d.parameter == 1, x, v, false)
            }
            (Kind::Can1, CanSend) if x <= 0x7ff => {
                if self.io.read(CAN + 8) & (1 << 26) == 0 {
                    return Err(SsResult::WouldBlock);
                }
                self.io.write(CAN + 0x184, 4);
                self.io.write(CAN + 0x188, v);
                self.io.write(CAN + 0x180, (x << 21) | 1);
            }
            (Kind::Can1, CanReceive) if x <= 0x7ff => {
                if self.io.read(CAN + 12) & 3 == 0 {
                    return Err(SsResult::WouldBlock);
                }
                let header = self.io.read(CAN + 0x1b0);
                // Never consume a frame assigned to a different client.
                if header >> 21 != x || header & 6 != 0 {
                    return Err(SsResult::WouldBlock);
                }
                let dlc = self.io.read(CAN + 0x1b4) & 15;
                let word = self.io.read(CAN + 0x1b8);
                self.io.write(CAN + 12, 1 << 5);
                return if dlc == 4 {
                    Ok(word)
                } else {
                    Err(SsResult::Io)
                };
            }
            (Kind::Tim2, Timer) => return Ok(self.io.read(TIM + 0x24)),
            #[cfg(any(test, feature = "timer-control"))]
            (Kind::Tim2, Pwm) if x == 1 && d.mask == 1 && d.outputs == 0 => {
                return super::timer::write_pulse(&mut self.io, TIM, d.parameter, false, v);
            }
            (Kind::Tim2, Pwm) if x == 1 && d.outputs & 1 != 0 && v <= d.parameter => {
                self.io.write(TIM + 0x34, v)
            }
            (Kind::Adc1, Adc)
                if (x < 10 && d.mask & (1 << x) != 0) || (x == 17 && d.parameter == 17) =>
            {
                // A previous request can time out before hardware finishes.
                // Never reprogram SQR3 while its conversion is in flight.
                if self.io.read(ADC) & 0x12 == 0x10 {
                    return Err(SsResult::Busy);
                }
                self.io.write(ADC + 0x34, x);
                self.io.write(ADC, 0);
                self.io.update(ADC + 8, 0, 1 << 30);
                self.wait(ADC, 2, 2)?;
                let overrun = self.io.read(ADC) & (1 << 5) != 0;
                let sample = self.io.read(ADC + 0x4c) & 0xfff;
                self.io.write(ADC, 0); // clear STRT and any overrun
                return if overrun {
                    Err(SsResult::Overflow)
                } else {
                    Ok(sample)
                };
            }
            (Kind::Dac, Dac) if x == 1 && v <= 4095 => self.io.write(DAC + 8, v),
            (Kind::Flash, FlashRead) if (0x0800_0000..=0x080f_fffc).contains(&x) && x & 3 == 0 => {
                return Ok(self.io.read(x))
            }
            (Kind::Sdio, SdCommand) => return self.sd_command(x, v),
            _ => return Err(SsResult::Invalid),
        }
        Ok(0)
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    use crate::model::*;
    #[test]
    fn gpio_brr_baud_error_and_unconfigured() {
        let mut b = F407 {
            io: Model::default(),
            devices: &[D],
        };
        b.init(Device {
            enabled: false,
            ..D
        })
        .unwrap();
        assert_eq!(b.io.writes, 0);
        b.init(D).unwrap();
        assert_eq!(b.io.read(UART + 8), 139);
        assert_eq!(
            b.transfer(req(Operation::UartTx, 0, 12)),
            Err(SsResult::WouldBlock)
        );
        b.io.write(UART, 128);
        b.transfer(req(Operation::UartTx, 0, 97)).unwrap();
        assert_eq!(b.io.read(UART + 4), 97);
        b.io.write(UART, 8);
        assert_eq!(b.transfer(req(Operation::UartRx, 0, 0)), Err(SsResult::Io));
        let gpio = [Device {
            kind: Kind::Gpio(3),
            ..D
        }];
        b.devices = &gpio;
        b.transfer(req(Operation::PinWrite, 0, 0)).unwrap();
        assert_eq!(b.io.read(GPIO + 0xc18), 1 << 16);
        assert_eq!(
            b.transfer(req(Operation::PinWrite, 1, 1)),
            Err(SsResult::Invalid)
        );
    }
    #[test]
    fn spi_fault_releases_select_and_i2c_nack() {
        let mut b = F407 {
            io: Model::default(),
            devices: &[Device {
                kind: Kind::Spi1,
                ..D
            }],
        };
        assert_eq!(
            b.transfer(req(Operation::SpiWord, 0, 0)),
            Err(SsResult::Timeout)
        );
        assert_eq!(b.io.reads, POLLS);
        assert_eq!(b.io.read(GPIO + 0x18), 16);
        b.io.write(SPI + 8, 3);
        assert_eq!(b.transfer(req(Operation::SpiWord, 0, 0x1234)), Ok(0x1234));
        b.io.write(I2C + 0x14, 1 << 10);
        assert_eq!(b.i2c(I2C, false, 0x42, 1, true), Err(SsResult::Io));
        assert_eq!(b.io.read(I2C + 0x14), 0);
        assert_eq!(b.i2c(I2C, false, 0x7f, 1, true), Err(SsResult::Invalid));
    }
    #[test]
    fn i2c2_only_selected_bus_off_bytes_and_status() {
        let devices = [Device {
            kind: Kind::I2c2,
            ..D
        }];
        let mut b = F407 {
            io: Model::default(),
            devices: &devices,
        };
        b.init(devices[0]).unwrap();
        assert_eq!(b.io.read(APB1), 1 << 22);
        assert_eq!(b.io.read(I2C2 + 0x1c), 80);
        assert_eq!(b.io.read(I2C2 + 0x20), 17);
        assert_eq!(b.io.read(I2C), 0);
        let off = req(Operation::I2cWrite, 0x3c, 0xae00);
        b.io.sequence
            .insert(I2C2 + 0x14, [1, 2, 128, 128, 4, 0].into());
        assert_eq!(b.transfer(off), Ok(0));
        let mut bytes =
            b.io.trace
                .iter()
                .filter(|(a, _)| *a == I2C2 + 0x10)
                .map(|(_, v)| *v);
        assert!(bytes.by_ref().eq([0x78, 0, 0xae]));
        b.io.sequence.insert(I2C2 + 0x14, [1, 1 << 10].into());
        assert_eq!(b.transfer(off), Err(SsResult::Io));
        b.io.sequence
            .insert(I2C2 + 0x14, [1, 2, 128, 128, 4, 1 << 10].into());
        assert_eq!(b.transfer(off), Err(SsResult::Io));
        b.io.write(I2C2 + 0x18, 2);
        let n = b.io.writes;
        assert_eq!(b.transfer(off), Err(SsResult::Timeout));
        assert_eq!(b.io.writes, n);
    }
    #[test]
    fn single_master_releases_sda_and_bounds_a_stuck_bus() {
        let mut b = F407 {
            io: Model::default(),
            devices: &[],
        };
        let gpio = GPIO + 0x400;
        let idr = gpio + 0x10;
        let bsrr = gpio + 0x18;
        assert_eq!(b.i2c_clear(I2C2), Err(SsResult::State));
        b.io.write(gpio, 0x00a0_0280);
        b.io.write(gpio + 4, 0xc00);
        b.io.write(idr, 0xc00);
        b.io.sequence.insert(idr, [0x400, 0x400].into());
        b.i2c_clear(I2C2).unwrap();
        assert_eq!(b.io.read(gpio), 0x00a0_0280);
        assert_eq!(b.io.read(I2C2), 1);
        assert_eq!(
            b.io.trace
                .iter()
                .filter(|p| **p == (bsrr, 0x400 << 16))
                .count(),
            2
        );
        b.io.trace.clear();
        b.io.write(idr, 0x400);
        assert_eq!(b.i2c_clear(I2C2), Err(SsResult::Busy));
        assert_eq!(
            b.io.trace
                .iter()
                .filter(|p| **p == (bsrr, 0x400 << 16))
                .count(),
            9
        );
        assert_eq!(b.io.read(gpio), 0x00a0_0280);
        b.io.write(idr, 0);
        assert_eq!(b.i2c_clear(I2C2), Err(SsResult::Timeout));
        assert_eq!(b.io.read(I2C2), 1);
    }
    #[test]
    fn dma_source_and_irq_flags() {
        let mut b = F407 {
            io: Model::default(),
            devices: &[D],
        };
        assert_eq!(b.dma_start(0x1000_0000, 16), Err(SsResult::Invalid));
        b.dma_start(0x2000_0400, 64).unwrap();
        assert_eq!(b.io.read(STREAM6 + 8), UART + 4);
        assert_eq!(b.dma_start(0x2000_0400, 2), Err(SsResult::Busy));
        b.io.write(DMA1 + 4, 1 << 5);
        assert_eq!(b.dma_irq(), None);
        b.io.write(DMA1 + 4, 1 << 19);
        assert_eq!(b.dma_irq(), Some(Err(SsResult::Io)));
        b.io.write(DMA1 + 4, 1 << 16);
        assert_eq!(b.dma_irq(), None);
        b.io.write(DMA1 + 4, 1 << 21);
        assert_eq!(b.dma_irq(), Some(Err(SsResult::Io)));
        b.io.write(DMA1 + 4, 0x31 << 16);
        assert_eq!(b.dma_irq(), Some(Err(SsResult::Io)));
        b.io.write(STREAM6 + 4, 0);
        assert_eq!(b.dma_irq(), Some(Ok(())));
        for flags in [0x24, 0x28, 0x29, 0x35] {
            b.io.write(DMA1 + 4, flags << 16);
            assert_eq!(b.dma_irq(), Some(Err(SsResult::Io)));
        }
        b.io.write(DMA1 + 4, 1 << 21);
        assert_eq!(b.dma_irq(), Some(Ok(())));
        b.dma_stop().unwrap();
        assert_eq!(b.io.read(STREAM6) & 1, 0);
    }
    #[test]
    fn reference_is_opt_in_and_uses_channel_seventeen() {
        let d = Device {
            kind: Kind::Adc1,
            parameter: 17,
            mask: 0,
            outputs: 0,
            ..D
        };
        let mut b = F407 {
            io: Model::default(),
            devices: &[d],
        };
        b.init(d).unwrap();
        assert_eq!(b.io.map[&(ADC + 0x304)], 1 << 23);
        assert_eq!(b.io.map[&(ADC + 0x0c)], 7 << 21);
        assert_eq!(
            b.transfer(req(Operation::Adc, 16, 0)),
            Err(SsResult::Invalid)
        );
        b.io.sequence.insert(ADC, [0, 2].into());
        b.io.map.insert(ADC + 0x4c, 0xf596);
        assert_eq!(b.transfer(req(Operation::Adc, 17, 0)), Ok(0x596));
        assert_eq!(b.io.map[&(ADC + 0x34)], 17);
        b.io.sequence.insert(ADC, [0x10].into());
        assert_eq!(b.transfer(req(Operation::Adc, 17, 0)), Err(SsResult::Busy));
        b.io.sequence.insert(ADC, [0x12, 0x32, 0x32].into());
        assert_eq!(
            b.transfer(req(Operation::Adc, 17, 0)),
            Err(SsResult::Overflow)
        );
        assert_eq!(b.io.map[&ADC], 0);
        let disabled = [Device { parameter: 0, ..d }];
        b.devices = &disabled;
        assert_eq!(
            b.transfer(req(Operation::Adc, 17, 0)),
            Err(SsResult::Invalid)
        );
    }
    #[test]
    fn can_adc_timer_sdio_and_flash_limits() {
        let mut b = F407 {
            io: Model::default(),
            devices: &[Device {
                kind: Kind::Can1,
                ..D
            }],
        };
        b.io.write(CAN + 8, 1 << 26);
        b.transfer(req(Operation::CanSend, 0x120, 0xabcdef))
            .unwrap();
        assert_eq!(b.io.read(CAN + 0x180), 0x120 << 21 | 1);
        assert_eq!(
            b.transfer(req(Operation::CanSend, 0x800, 0)),
            Err(SsResult::Invalid)
        );
        b.devices = &[Device {
            kind: Kind::Adc1,
            ..D
        }];
        assert_eq!(
            b.transfer(req(Operation::Adc, 0, 0)),
            Err(SsResult::Timeout)
        );
        b.devices = &[Device {
            kind: Kind::Tim2,
            parameter: 1000,
            ..D
        }];
        assert_eq!(
            b.transfer(req(Operation::Pwm, 1, 1001)),
            Err(SsResult::Invalid)
        );
        b.transfer(req(Operation::Pwm, 1, 500)).unwrap();
        assert_eq!(b.io.read(TIM + 0x34), 500);
        assert_eq!(b.sd_command(24, 0), Err(SsResult::Unsupported));
        b.devices = &[Device {
            kind: Kind::Flash,
            ..D
        }];
        assert_eq!(
            b.transfer(req(Operation::FlashRead, 0x080f_fffe, 0)),
            Err(SsResult::Invalid)
        );
    }
}

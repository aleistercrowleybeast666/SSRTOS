//! STM32F407VG reference profile. Reset HSI = 16 MHz, APB1/2 undivided.
//! Bounded register polling. No pad, clock or DMA changes for disabled devices.
use super::Registers;
use ss_core::{Ss, SsResult};
use ss_driver::{Backend, Operation, Request};
const RCC: u32 = 0x4002_3800;
const AHB1: u32 = RCC + 0x30;
const APB1: u32 = RCC + 0x40;
const APB2: u32 = RCC + 0x44;
const GPIO: u32 = 0x4002_0000;
const UART: u32 = 0x4000_4400;
const SPI: u32 = 0x4001_3000;
const I2C: u32 = 0x4000_5400;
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

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[repr(u8)]
pub enum Kind {
    Gpio(u8),
    Usart2,
    Spi1,
    I2c1,
    Can1,
    Tim2,
    Adc1,
    Dac,
    Flash,
    Sdio,
}
#[derive(Clone, Copy, Debug)]
#[repr(C)]
pub struct Device {
    pub kind: Kind,
    pub enabled: bool,
    pub parameter: u32,
    pub mask: u16,
    pub outputs: u16,
    pub dma: bool,
}
#[derive(Clone, Copy, Debug)]
#[repr(C)]
pub struct Pin {
    pub bank: u8,
    pub index: u8,
    pub mode: u8,
    pub af: u8,
    pub open_drain: bool,
    pub high: bool,
}

pub struct F407<'a, R: Registers> {
    pub io: R,
    pub devices: &'a [Device],
}
impl<R: Registers> F407<'_, R> {
    fn clock(&mut self, reg: u32, bit: u8) {
        self.io.update(reg, 0, 1 << bit);
        let _ = self.io.read(reg);
        self.io.fence();
    }
    fn wait(&mut self, address: u32, mask: u32, expected: u32) -> Ss {
        for _ in 0..POLLS {
            if self.io.read(address) & mask == expected {
                return Ok(());
            }
        }
        Err(SsResult::Timeout)
    }
    pub fn configure_pin(&mut self, p: Pin) -> Ss {
        if p.bank > 8 || p.index >= 16 || p.mode > 3 || p.af >= 16 {
            return Err(SsResult::Invalid);
        }
        let base = GPIO + 0x400 * u32::from(p.bank);
        let pin = p.index;
        self.clock(AHB1, p.bank);
        if p.mode == 1 {
            self.io
                .write(base + 0x18, 1 << (if p.high { pin } else { pin + 16 }));
        }
        self.io
            .update(base + 4, 1 << pin, u32::from(p.open_drain) << pin);
        self.io.update(base + 8, 3 << (pin * 2), 2 << (pin * 2));
        self.io.update(base + 12, 3 << (pin * 2), 0);
        if p.mode == 2 {
            let af = base + 0x20 + u32::from(pin / 8) * 4;
            let shift = (pin % 8) * 4;
            self.io.update(af, 15 << shift, u32::from(p.af) << shift);
        }
        self.io
            .update(base, 3 << (pin * 2), u32::from(p.mode) << (pin * 2));
        Ok(())
    }
    pub fn init(&mut self, d: Device) -> Ss {
        if !d.enabled {
            return Ok(());
        }
        match d.kind {
            Kind::Gpio(bank) if bank <= 8 => self.clock(AHB1, bank),
            Kind::Gpio(_) => return Err(SsResult::Invalid),
            Kind::Usart2 => {
                if !(1200..=1_000_000).contains(&d.parameter) {
                    return Err(SsResult::Invalid);
                }
                self.clock(APB1, 17);
                self.io.write(UART + 12, 0);
                self.io
                    .write(UART + 8, (HSI + d.parameter / 2) / d.parameter);
                self.io.write(UART + 12, (1 << 13) | (1 << 3) | (1 << 2));
                if d.dma {
                    self.clock(AHB1, 21);
                    self.io.update(0xe000_e410, 255 << 8, 0xa0 << 8);
                    self.io.write(0xe000_e100, 1 << 17);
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
            Kind::I2c1 => {
                self.clock(APB1, 21);
                self.io.write(I2C, 0);
                self.io.write(I2C + 4, 16);
                self.io.write(I2C + 0x1c, 80);
                self.io.write(I2C + 0x20, 17);
                self.io.write(I2C, 1);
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
                self.io.write(TIM, 0);
                self.io.write(TIM + 0x28, 15);
                self.io.write(TIM + 0x2c, d.parameter - 1);
                if d.outputs & 1 != 0 {
                    self.io.write(TIM + 0x34, 0);
                    self.io.write(TIM + 0x18, 0x68);
                    self.io.write(TIM + 0x20, 1);
                }
                self.io.write(TIM + 0x14, 1);
                self.io.write(TIM, 0x81);
            }
            Kind::Adc1 => {
                self.clock(APB2, 8);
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
        }
        Ok(())
    }
    fn uart_rx(&mut self) -> Ss<u32> {
        let sr = self.io.read(UART);
        if sr & 15 != 0 {
            let _ = self.io.read(UART + 4);
            return Err(SsResult::Io);
        }
        if sr & (1 << 5) == 0 {
            return Err(SsResult::WouldBlock);
        }
        Ok(self.io.read(UART + 4) & 255)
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
    fn i2c_flag(&mut self, mask: u32) -> Ss {
        for _ in 0..POLLS {
            let sr = self.io.read(I2C + 0x14);
            if sr & 0x0f00 != 0 {
                return Err(SsResult::Io);
            }
            if sr & mask == mask {
                return Ok(());
            }
        }
        Err(SsResult::Timeout)
    }
    fn i2c_address(&mut self, address: u32, read: bool) -> Ss {
        self.io.update(I2C, 0, 1 << 8);
        self.i2c_flag(1)?;
        self.io.write(I2C + 0x10, address << 1 | u32::from(read));
        self.i2c_flag(2)?;
        if read {
            self.io.update(I2C, (1 << 10) | (1 << 11), 0);
        }
        // The preceding SR1 read followed by SR2 clears ADDR.
        let _ = self.io.read(I2C + 0x18);
        Ok(())
    }
    fn i2c(&mut self, address: u32, value: u32, read: bool) -> Ss<u32> {
        if !(8..=119).contains(&address) {
            return Err(SsResult::Invalid);
        }
        self.wait(I2C + 0x18, 2, 0)?;
        let result = (|| {
            self.i2c_address(address, false)?;
            self.i2c_flag(1 << 7)?;
            self.io.write(I2C + 0x10, value & 255);
            if read {
                self.i2c_flag(4)?;
                self.i2c_address(address, true)?;
                self.io.update(I2C, 0, 1 << 9);
                self.i2c_flag(1 << 6)?;
                Ok(self.io.read(I2C + 0x10) & 255)
            } else {
                self.i2c_flag(1 << 7)?;
                self.io.write(I2C + 0x10, value >> 8 & 255);
                self.i2c_flag(4)?;
                self.io.update(I2C, 0, 1 << 9);
                Ok(0)
            }
        })();
        if result.is_err() {
            if self.io.read(I2C + 0x18) & 1 != 0 {
                self.io.update(I2C, 0, 1 << 9);
            }
            self.io.write(I2C + 0x14, 0);
        }
        result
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
        self.io.update(UART + 0x14, 0, 1 << 7);
        Ok(())
    }
    pub fn dma_irq(&mut self) -> Option<Ss> {
        let flags = self.io.read(DMA1 + 4) & DMA_MASK;
        if flags & 0x2d0000 == 0 {
            return None;
        }
        self.io.write(DMA1 + 12, flags);
        Some(if flags & 0x0d0000 != 0 {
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
            (Kind::Gpio(bank), PinRead | PinWrite)
                if bank <= 8 && x < 16 && d.mask & (1 << x) != 0 =>
            {
                let base = GPIO + 0x400 * u32::from(bank);
                if r.op == PinRead {
                    return Ok((self.io.read(base + 0x10) >> x) & 1);
                }
                if d.outputs & (1 << x) == 0 {
                    return Err(SsResult::Denied);
                }
                if v > 1 {
                    return Err(SsResult::Invalid);
                }
                self.io
                    .write(base + 0x18, 1 << (x + if v == 0 { 16 } else { 0 }));
            }
            (Kind::Usart2, UartTx) if v <= 255 => {
                if self.io.read(UART) & (1 << 7) == 0 {
                    return Err(SsResult::WouldBlock);
                }
                self.io.write(UART + 4, v);
            }
            (Kind::Usart2, UartRx) => return self.uart_rx(),
            (Kind::Spi1, SpiByte) if x == 0 && v <= 255 => return self.spi(v, 1),
            (Kind::Spi1, SpiWord) if x == 0 && v <= 65535 => return self.spi(v, 2),
            (Kind::I2c1, I2cRead) if v <= 255 => return self.i2c(x, v, true),
            (Kind::I2c1, I2cWrite) if v <= 65535 => return self.i2c(x, v, false),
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
            (Kind::Tim2, Pwm) if x == 1 && d.outputs & 1 != 0 && v <= d.parameter => {
                self.io.write(TIM + 0x34, v)
            }
            (Kind::Adc1, Adc) if x < 10 && d.mask & (1 << x) != 0 => {
                self.io.write(ADC + 0x34, x);
                self.io.write(ADC, 0);
                self.io.update(ADC + 8, 0, 1 << 30);
                self.wait(ADC, 2, 2)?;
                return Ok(self.io.read(ADC + 0x4c) & 0xfff);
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
    extern crate std;
    use super::*;
    use std::collections::BTreeMap;
    #[derive(Default)]
    struct Model {
        map: BTreeMap<u32, u32>,
        writes: usize,
        reads: usize,
    }
    impl Registers for Model {
        fn read(&mut self, a: u32) -> u32 {
            self.reads += 1;
            *self.map.get(&a).unwrap_or(&0)
        }
        fn write(&mut self, a: u32, v: u32) {
            self.writes += 1;
            self.map.insert(a, v);
        }
        fn read_byte(&mut self, a: u32) -> u8 {
            self.read(a) as u8
        }
        fn write_byte(&mut self, a: u32, v: u8) {
            self.write(a, u32::from(v))
        }
        fn fence(&mut self) {}
    }
    const D: Device = Device {
        kind: Kind::Usart2,
        enabled: true,
        parameter: 115200,
        mask: 1,
        outputs: 1,
        dma: false,
    };
    fn req(op: Operation, x: u32, v: u32) -> Request {
        Request {
            device: 0,
            op,
            endpoint: x,
            value: v,
        }
    }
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
        assert_eq!(b.i2c(0x42, 1, true), Err(SsResult::Io));
        assert_eq!(b.io.read(I2C + 0x14), 0);
        assert_eq!(b.i2c(0x7f, 1, true), Err(SsResult::Invalid));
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
        b.io.write(DMA1 + 4, 1 << 21);
        assert_eq!(b.dma_irq(), Some(Ok(())));
        b.dma_stop().unwrap();
        assert_eq!(b.io.read(STREAM6) & 1, 0);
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

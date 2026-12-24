//! STM32F103C8 reference. Reset HSI and undivided APB1/2.
//! GPIO uses CRL/CRH, not the MODER/AFR layout of newer STM32 parts.
use super::{bus_v1, ip, Device, Kind, Pin, Registers};
use super::{selected, silicon::f103 as chip};
use ss_core::{Ss, SsResult};
use ss_driver::{Backend, Operation, Request};

const HSI: u32 = chip::HSI;
const APB1: u32 = chip::USART2.enable;
const APB2: u32 = chip::USART1.enable;
const GPIO: u32 = chip::GPIOA;
const UART: u32 = chip::USART2.base;
const UART1: u32 = chip::USART1.base;
const SPI: u32 = chip::SPI1.base;
const I2C: u32 = chip::I2C1.base;
const I2C2: u32 = chip::I2C2.base;
pub(super) const ADC: u32 = chip::ADC1.base;
const TIM: u32 = chip::TIM2.base;

pub struct F103<'a, R: Registers> {
    pub io: R,
    pub devices: &'a [Device],
}
impl<R: Registers> F103<'_, R> {
    const RATES: [u32; 4] = match R::BUS_HZ {
        Some(v) => v,
        None => [HSI; 4],
    };
    /// Install the reviewed MAPR projection before switching the GPIO pins.
    /// SWJ_CFG is write-only. Use the no-change encoding rather than feeding
    /// a readback of the debug field back to the peripheral.
    pub fn remap(&mut self, bits: u32) -> Ss {
        const MAPR: u32 = chip::AFIO + 4;
        const ROUTES: u32 = 0x7fff;
        const SWJ_KEEP: u32 = 7 << 24;
        if bits == 0
            || bits & !0x5efe != 0
            || bits & 0x30 == 0x20
            || bits & 0xc0 == 0x80
            || bits & 0xc00 == 0x400
        {
            return Err(SsResult::Invalid);
        }
        ip::clock(&mut self.io, APB2, 0);
        let prior = self.io.read(MAPR);
        self.io.write(MAPR, prior & !ROUTES | SWJ_KEEP | bits);
        self.io.fence();
        if self.io.read(MAPR) & ROUTES != bits {
            return Err(SsResult::Fault);
        }
        Ok(())
    }
    pub fn configure_pin(&mut self, p: Pin) -> Ss {
        self.configure_bonded_pin(p, &[0x1fff, 0xffe3, 0x2000])
    }

    /// Startup supplies the selected package, while the original entry
    /// retains the small C8 pin set. Keep SWJ, BOOT1 and clocks untouched.
    pub fn configure_bonded_pin(&mut self, p: Pin, pads: &[u16]) -> Ss {
        if p.index >= 16
            || p.bank > 4
            || p.af != 0
            || p.pull > 2
            || p.speed > 2
            || (p.pull != 0 && p.mode != 0)
            || [0x1fffu16, 0xffe3, 0x3fff, 0xfffc, 0xffff][p.bank as usize] & (1 << p.index) == 0
            || pads.get(p.bank as usize).copied().unwrap_or(0) & (1 << p.index) == 0
        {
            return Err(SsResult::Invalid);
        }
        let bits = match (p.mode, p.bank, p.index, p.open_drain) {
            (4, _, _, true) => 0b1110, // routed single-wire USART TX
            (4, _, _, false) => 0b1010, // validated AF push-pull output
            (0, _, _, false) if p.pull != 0 => 0b1000,
            (0, _, _, false) | (2, 0, 3 | 6 | 10, false) => 0b0100, // RX and MISO
            (1, _, _, drain) => [2, 1, 3][p.speed as usize] | (u32::from(drain) << 2),
            (2, 0, 0 | 2 | 5 | 7 | 9, false)
            | (2, 0, 4, false)
            | (2, 1, 10 | 12 | 13 | 15, false) => 0b1010,
            (2, 1, 11 | 14, false) => 0b0100,
            (2, 1, 6..=11, true) => 0b1110, // AF open drain
            (3, 0, 0..=7, false) | (3, 1, 0..=1, false) | (3, 2, 0..=5, false) => 0, // analog
            _ => return Err(SsResult::Invalid),
        };
        let base = GPIO + 0x400 * u32::from(p.bank);
        ip::clock(&mut self.io, APB2, p.bank + 2);
        if p.mode == 1 || p.pull != 0 {
            self.io.write(
                base + 0x10,
                1 << (if p.high || p.pull == 1 {
                    p.index
                } else {
                    p.index + 16
                }),
            );
        }
        let shift = (p.index % 8) * 4;
        self.io.update(
            base + 4 * u32::from(p.index / 8),
            15 << shift,
            bits << shift,
        );
        Ok(())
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
    fn adc_init(&mut self, reference: u32) -> Ss {
        if !matches!(reference, 0 | 17) {
            return Err(SsResult::Invalid);
        }
        ip::clock(&mut self.io, APB2, 9);
        // RM0008, regular sequence of one conversion. ADCPRE is set by the startup plan.
        // Allow the longest acquisition window (239.5 ADC clocks).
        self.io.write(ADC + 4, 0);
        self.io
            .write(ADC + 0x0c, if reference == 17 { 7 << 21 } else { 0 });
        self.io.write(ADC + 0x10, 0x3fff_ffff);
        self.io.write(ADC + 0x2c, 0);
        let cr2 = (u32::from(reference == 17) << 23) | (1 << 20) | (7 << 17) | 1;
        self.io.write(ADC + 8, cr2);
        // At 8 MHz, 128 volatile reads allow >= 16 us for power-up and
        // TSVREFE stabilization before requesting a calibration reset.
        for _ in 0..128 {
            let _ = self.io.read(ADC);
        }
        for action in [1 << 3, 1 << 2] {
            self.io.write(ADC + 8, cr2 | action);
            if let Err(e) = ip::wait(&mut self.io, ADC + 8, action, 0) {
                self.io.write(ADC + 8, 0);
                return Err(e);
            }
        }
        self.io.write(ADC, 0);
        Ok(())
    }

    fn adc_read(&mut self, channel: u32) -> Ss<u32> {
        let cr2 = self.io.read(ADC + 8);
        if cr2 & 1 == 0 {
            return Err(SsResult::State);
        }
        if cr2 & ((1 << 22) | 12) != 0 || self.io.read(ADC) & 0x12 == 0x10 {
            return Err(SsResult::Busy);
        }
        // A late EOC after a timeout belongs to the previous request.
        self.io.write(ADC + 0x34, channel);
        self.io.write(ADC, 0);
        self.io.write(ADC + 8, cr2 | (1 << 22));
        ip::wait(&mut self.io, ADC, 2, 2)?;
        let raw = self.io.read(ADC + 0x4c) & 0xfff;
        self.io.write(ADC, 0);
        Ok(raw)
    }

    fn i2c_clear(&mut self, base: u32) -> Ss {
        let first = if base == I2C { 6 } else { 10 };
        let gpio = GPIO + 0x400;
        let cfg = gpio + 4 * (first / 8);
        let shift = (first % 8) * 4;
        let mode = self.io.read(cfg);
        if (mode >> shift) & 0xff != 0xee {
            // Only switch known AF open-drain pins to GPIO open drain.
            return Err(SsResult::State);
        }
        let bsrr = gpio + 0x10;
        let mask = 3 << first;
        let odr = self.io.read(gpio + 12);
        self.io.write(base, 0);
        self.io.write(bsrr, mask);
        self.io
            .write(cfg, (mode & !(0xff << shift)) | (0x66 << shift));
        let result = bus_v1::i2c_pulses(&mut self.io, gpio + 8, bsrr, 1 << first);
        self.io.write(bsrr, mask);
        self.io.write(cfg, mode);
        self.io.write(bsrr, (odr & mask) | ((!odr & mask) << 16));
        self.io.write(base, 1 << 15);
        bus_v1::i2c_init(&mut self.io, base, Self::RATES[0] / 1_000_000);
        result
    }

    pub fn init(&mut self, d: Device) -> Ss {
        if !d.enabled {
            return Ok(());
        }
        if d.dma {
            return Err(SsResult::Unsupported);
        }
        match d.kind {
            Kind::Gpio(b) if selected::GPIO && b <= 4 => ip::clock(&mut self.io, APB2, b + 2),
            Kind::Usart1 if selected::UART => {
                ip::clock(&mut self.io, APB2, 14);
                ip::uart_v1_init(&mut self.io, UART1, Self::RATES[1], d.parameter)?;
            }
            Kind::Spi1 if selected::SPI => {
                if d.parameter > 3 {
                    return Err(SsResult::Invalid);
                }
                ip::clock(&mut self.io, APB2, 12);
                bus_v1::spi_init(&mut self.io, SPI, d.parameter);
            }
            Kind::I2c1 | Kind::I2c2 if selected::I2C => {
                if d.parameter > 1 {
                    return Err(SsResult::Invalid);
                }
                let (base, gate) = if d.kind == Kind::I2c1 {
                    (I2C, 21)
                } else {
                    (I2C2, 22)
                };
                ip::clock(&mut self.io, APB1, gate);
                bus_v1::i2c_init(&mut self.io, base, Self::RATES[0] / 1_000_000);
            }
            Kind::Adc1 if selected::ADC => self.adc_init(d.parameter)?,
            Kind::Usart2 if selected::UART => {
                ip::clock(&mut self.io, APB1, 17);
                ip::uart_v1_init(&mut self.io, UART, Self::RATES[0], d.parameter)?;
            }
            Kind::Tim2 if selected::TIMER && (1..=65535).contains(&d.parameter) => {
                ip::clock(&mut self.io, APB1, 0);
                ip::timer_init(&mut self.io, TIM, Self::RATES[2], d, false)?;
            }
            Kind::Flash if selected::FLASH => {}
            _ => return Err(SsResult::Unsupported),
        }
        Ok(())
    }
}
impl<R: Registers> Backend for F103<'_, R> {
    fn transfer(&mut self, r: Request) -> Ss<u32> {
        let d = *self
            .devices
            .get(r.device as usize)
            .ok_or(SsResult::Invalid)?;
        if !d.enabled {
            return Err(SsResult::State);
        }
        if matches!(d.kind, Kind::Spi1 | Kind::I2c1 | Kind::I2c2) && d.mask != 0 {
            return Err(SsResult::Unsupported);
        }
        if matches!(d.kind, Kind::Adc1 | Kind::Adc3) && d.outputs != 0 {
            return Err(SsResult::Unsupported);
        }
        use Operation::*;
        match (d.kind, r.op) {
            (Kind::Gpio(b), PinRead | PinWrite) if selected::GPIO && b <= 4 => {
                ip::gpio(&mut self.io, GPIO + 0x400 * u32::from(b), 8, 0x10, d, r)
            }
            (Kind::Usart1, UartTx | UartRx) if selected::UART => {
                ip::uart_v1(&mut self.io, UART1, r)
            }
            (Kind::Spi1, SpiByte | SpiWord) if selected::SCALAR_SPI && r.endpoint == 0 => {
                let n = if r.op == SpiByte { 1 } else { 2 };
                if r.value >= 1 << (8 * n) {
                    return Err(SsResult::Invalid);
                }
                bus_v1::spi(&mut self.io, SPI, GPIO + 0x10, r.value, n)
            }
            (Kind::I2c1 | Kind::I2c2, I2cRead | I2cWrite)
                if selected::SCALAR_I2C
                    && (8..=119).contains(&r.endpoint)
                    && r.value <= if r.op == I2cRead { 255 } else { 65535 } =>
            {
                let base = if d.kind == Kind::I2c1 { I2C } else { I2C2 };
                if d.parameter == 1 && self.io.read(base + 0x18) & 2 != 0 {
                    self.i2c_clear(base)?;
                }
                bus_v1::i2c(&mut self.io, base, r.endpoint, r.value, r.op == I2cRead)
            }
            (Kind::Adc1, Adc)
                if selected::SCALAR_ADC
                    && ((r.endpoint < 10 && d.mask & (1 << r.endpoint) != 0)
                        || (r.endpoint == 17 && d.parameter == 17)) =>
            {
                self.adc_read(r.endpoint)
            }
            (Kind::Usart2, UartTx | UartRx) if selected::UART => ip::uart_v1(&mut self.io, UART, r),
            (Kind::Tim2, Timer) if selected::TIMER => Ok(self.io.read(TIM + 0x24) & 0xffff),
            #[cfg(any(test, feature = "timer-control"))]
            (Kind::Tim2, Pwm)
                if selected::TIMER && r.endpoint == 1 && d.mask == 1 && d.outputs == 0 =>
            {
                super::timer::write_pulse(&mut self.io, TIM, d.parameter, false, r.value)
            }
            (Kind::Tim2, Pwm)
                if selected::TIMER
                    && r.endpoint == 1
                    && d.outputs & 1 != 0
                    && r.value <= d.parameter =>
            {
                self.io.write(TIM + 0x34, r.value);
                Ok(0)
            }
            (Kind::Flash, FlashRead)
                if selected::FLASH && ip::flash_word(r.endpoint, d.parameter, 128 * 1024) =>
            {
                Ok(self.io.read(r.endpoint))
            }
            _ => Err(SsResult::Invalid),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::model::*;
    const PIN: Pin = Pin {
        bank: 0,
        index: 2,
        mode: 2,
        af: 0,
        open_drain: false,
        high: false,
        pull: 0,
        speed: 0,
    };
    #[test]
    fn afio_group_projection_keeps_debug_and_reports_mismatched_readback() {
        let mut board = F103 {
            io: Model::default(),
            devices: &[],
        };
        const MAPR: u32 = chip::AFIO + 4;
        for bad in [0, 1, 0x20, 0x80, 0x100, 0x400, 0x2000, 0x8000, 0x0200_0000] {
            assert_eq!(board.remap(bad), Err(SsResult::Invalid));
        }
        assert_eq!(board.io.writes, 0);
        for selection in [
            2, 4, 8, 16, 48, 64, 192, 512, 2048, 3072, 4096, 16384, 0x5efe,
        ] {
            let prior = 1 << 17 | 2 << 24;
            board
                .io
                .sequence
                .insert(MAPR, [prior, (1 << 17) | selection].into());
            board.remap(selection).unwrap();
            assert_eq!(board.io.map[&MAPR], 1 << 17 | 7 << 24 | selection);
            assert_ne!(board.io.map[&APB2] & 1, 0);
        }
        board.io.sequence.insert(MAPR, [0, 0].into());
        assert_eq!(board.remap(4), Err(SsResult::Fault));
    }
    #[test]
    fn extra_analog_and_remapped_open_drain_require_bonded_pads() {
        let mut board = F103 {
            io: Model::default(),
            devices: &[],
        };
        let banks = [0x1fff, 0xffe3, 0x3fff, 4, 0];
        for index in 0..6 {
            let pad = Pin {
                bank: 2,
                index,
                mode: 3,
                ..PIN
            };
            assert_eq!(board.configure_pin(pad), Err(SsResult::Invalid));
            board.configure_bonded_pin(pad, &banks).unwrap();
        }
        assert_eq!(
            board.configure_bonded_pin(
                Pin {
                    bank: 2,
                    index: 6,
                    mode: 3,
                    ..PIN
                },
                &banks
            ),
            Err(SsResult::Invalid)
        );
        for index in [8, 9] {
            board
                .configure_bonded_pin(
                    Pin {
                        bank: 1,
                        index,
                        mode: 2,
                        open_drain: true,
                        ..PIN
                    },
                    &banks,
                )
                .unwrap();
        }
        assert_eq!(board.io.map[&(GPIO + 0x404)] & 255, 0xee);
    }
    #[test]
    fn gpio_nibbles_default_mux_and_reserved_pads() {
        let d = Device {
            kind: Kind::Gpio(2),
            mask: 1 << 13,
            outputs: 1 << 13,
            ..D
        };
        let mut b = F103 {
            io: Model::default(),
            devices: &[d],
        };
        b.io.map.insert(GPIO, 0x44444444);
        b.configure_pin(PIN).unwrap();
        b.configure_pin(Pin { index: 3, ..PIN }).unwrap();
        assert_eq!(b.io.map[&GPIO], 0x44444a44);
        b.configure_pin(Pin {
            bank: 2,
            index: 13,
            mode: 1,
            ..PIN
        })
        .unwrap();
        assert_eq!(b.io.map[&(GPIO + 0x804)], 2 << 20);
        assert_eq!(b.io.map[&(GPIO + 0x810)], 1 << 29);
        assert_eq!(b.transfer(req(Operation::PinWrite, 13, 1)), Ok(0));
        assert_eq!(b.io.map[&(GPIO + 0x810)], 1 << 13);
        let writes = b.io.writes;
        for (bank, index) in [(0, 13), (0, 14), (1, 3), (2, 14), (2, 12), (3, 0), (0, 16)] {
            assert!(b
                .configure_pin(Pin {
                    bank,
                    index,
                    mode: 1,
                    ..PIN
                })
                .is_err());
        }
        assert_eq!(writes, b.io.writes);
    }
    #[test]
    fn reset_clock_uart_timer_and_flash_limits() {
        let mut b = F103 {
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
        assert_eq!(b.io.map[&(UART + 8)], 69);
        assert_eq!(
            b.transfer(req(Operation::UartRx, 0, 0)),
            Err(SsResult::WouldBlock)
        );
        b.io.map.insert(UART, 1 << 7);
        b.transfer(req(Operation::UartTx, 0, 0x43)).unwrap();
        assert_eq!(b.io.map[&(UART + 4)], 0x43);
        assert_eq!(
            b.init(Device {
                parameter: 1_000_000,
                ..D
            }),
            Err(SsResult::Invalid)
        );
        let timer = Device {
            kind: Kind::Tim2,
            parameter: 20000,
            ..D
        };
        b.init(timer).unwrap();
        assert_eq!(b.io.map[&(TIM + 0x28)], 7);
        assert_eq!(b.io.map[&(TIM + 0x2c)], 19999);
        assert!(b
            .init(Device {
                parameter: 65536,
                ..timer
            })
            .is_err());
        let mut b = F103 {
            io: Model::default(),
            devices: &[Device {
                kind: Kind::Flash,
                parameter: 64 * 1024,
                ..D
            }],
        };
        assert!(b
            .transfer(req(Operation::FlashRead, 0x0800_fffc, 0))
            .is_ok());
        assert!(b
            .transfer(req(Operation::FlashRead, 0x0801_0000, 0))
            .is_err());
    }

    #[test]
    fn spi1_default_mux_cs_levels_fault_release_and_word_order() {
        let spi = Device {
            kind: Kind::Spi1,
            mask: 0,
            parameter: 3,
            ..D
        };
        let mut b = F103 {
            io: Model::default(),
            devices: &[spi],
        };
        b.io.map.insert(GPIO, 0x4444_4444);
        b.configure_pin(Pin {
            index: 4,
            mode: 1,
            high: true,
            ..PIN
        })
        .unwrap();
        assert_eq!(b.io.map[&(GPIO + 0x10)], 0x10);
        let latch = b.io.trace.iter().position(|w| w.0 == GPIO + 0x10).unwrap();
        let mux = b.io.trace.iter().position(|w| w.0 == GPIO).unwrap();
        assert!(latch < mux);
        for index in [5, 6, 7] {
            b.configure_pin(Pin { index, ..PIN }).unwrap();
        }
        assert_eq!(b.io.map[&GPIO], 0xa4a2_4444);
        b.init(spi).unwrap();
        assert_eq!(b.io.map[&SPI], 0x35f);
        assert_eq!(b.io.map[&APB2] & (1 << 12), 1 << 12);
        let writes = b.io.writes;
        for r in [
            req(Operation::SpiByte, 0, 256),
            req(Operation::SpiWord, 0, 65536),
            req(Operation::SpiWord, 1, 0),
        ] {
            assert_eq!(b.transfer(r), Err(SsResult::Invalid));
        }
        assert_eq!(b.io.writes, writes);
        assert_eq!(
            b.transfer(req(Operation::SpiByte, 0, 0)),
            Err(SsResult::Timeout)
        );
        assert_eq!(b.io.trace.last(), Some(&(GPIO + 0x10, 16)));
        b.io.map.insert(SPI + 8, 3);
        b.io.sequence.insert(SPI + 12, [0x12, 0x34].into());
        assert_eq!(b.transfer(req(Operation::SpiWord, 0, 0xabcd)), Ok(0x1234));
        assert!(b.io.trace.ends_with(&[
            (GPIO + 0x10, 1 << 20),
            (SPI + 12, 0xab),
            (SPI + 12, 0xcd),
            (GPIO + 0x10, 16)
        ]));
        b.io.map.insert(SPI + 8, 0x43);
        assert_eq!(
            b.transfer(req(Operation::SpiByte, 0, 0x23)),
            Err(SsResult::Io)
        );
        assert_eq!(b.io.trace.last(), Some(&(GPIO + 0x10, 16)));
    }

    #[test]
    fn usart1_apb2_default_pins_and_analog_only_valid_inputs() {
        let uart = Device {
            kind: Kind::Usart1,
            ..D
        };
        let mut b = F103 {
            io: Model::default(),
            devices: &[uart],
        };
        b.init(uart).unwrap();
        assert_eq!(b.io.map[&APB2], 1 << 14);
        assert_eq!(b.io.map[&(UART1 + 8)], 69);
        for index in [9, 10] {
            b.configure_pin(Pin { index, ..PIN }).unwrap();
        }
        assert_eq!(b.io.map[&(GPIO + 4)], 0x4a0);
        b.io.map.insert(UART1, (1 << 7) | (1 << 5));
        b.transfer(req(Operation::UartTx, 0, 0x6d)).unwrap();
        assert_eq!(b.transfer(req(Operation::UartRx, 0, 0)), Ok(0x6d));
        assert!(!b.io.map.contains_key(&UART));
        for (bank, index) in [(0, 7), (1, 1)] {
            let addr = GPIO + 0x400 * u32::from(bank);
            b.io.map.insert(addr, u32::MAX);
            b.configure_pin(Pin {
                bank,
                index,
                mode: 3,
                ..PIN
            })
            .unwrap();
            assert_eq!(b.io.map[&addr], !(15 << (4 * index)));
        }
        let writes = b.io.writes;
        for (bank, index, mode, open_drain) in [
            (0, 8, 3, false),
            (1, 5, 3, false),
            (0, 5, 2, true),
            (1, 6, 2, false),
            (1, 5, 2, true),
            (1, 7, 3, true),
        ] {
            assert_eq!(
                b.configure_pin(Pin {
                    bank,
                    index,
                    mode,
                    open_drain,
                    ..PIN
                }),
                Err(SsResult::Invalid)
            );
        }
        assert_eq!(b.io.writes, writes);
    }

    #[test]
    fn adc_calibration_reset_timeouts_and_late_completion() {
        let adc = Device {
            kind: Kind::Adc1,
            parameter: 17,
            mask: 1 << 9,
            outputs: 0,
            ..D
        };
        let mut b = F103 {
            io: Model::default(),
            devices: &[adc],
        };
        assert_eq!(
            b.init(Device {
                parameter: 18,
                ..adc
            }),
            Err(SsResult::Invalid)
        );
        assert_eq!(b.io.writes, 0);
        for ack in [false, true] {
            if ack {
                b.io.sequence.insert(ADC + 8, [0].into());
            }
            let reads = b.io.reads;
            assert_eq!(b.init(adc), Err(SsResult::Timeout));
            assert!(b.io.reads - reads <= 2180);
            assert_eq!(b.io.map[&(ADC + 8)], 0);
        }
        b.io.sequence.insert(ADC + 8, [8, 0, 4, 0].into());
        b.init(adc).unwrap();
        assert_eq!(b.io.map[&APB2], 1 << 9);
        let cr2 = 0x009e_0001;
        assert!(b.io.trace.ends_with(&[
            (ADC + 8, cr2),
            (ADC + 8, cr2 | 8),
            (ADC + 8, cr2 | 4),
            (ADC, 0)
        ]));
        assert_eq!(b.io.map[&(ADC + 12)], 7 << 21);
        assert_eq!(b.io.map[&(ADC + 16)], 0x3fff_ffff);
        let writes = b.io.writes;
        for x in [0, 8, 10, 16, 18, u32::MAX] {
            assert_eq!(
                b.transfer(req(Operation::Adc, x, 0)),
                Err(SsResult::Invalid)
            );
        }
        assert_eq!(b.io.writes, writes);
        let get = req(Operation::Adc, 17, 0);
        b.io.map.insert(ADC + 8, cr2);
        assert_eq!(b.transfer(get), Err(SsResult::Timeout));
        let writes = b.io.writes;
        assert_eq!(b.transfer(get), Err(SsResult::Busy));
        b.io.map.insert(ADC + 8, cr2);
        b.io.map.insert(ADC, 0x10);
        assert_eq!(b.transfer(get), Err(SsResult::Busy));
        assert_eq!(b.io.writes, writes);
        for x in [9, 17] {
            b.io.map.insert(ADC + 8, cr2);
            b.io.sequence.insert(ADC, [0x12, 0x10, 0x12].into());
            b.io.map.insert(ADC + 0x4c, 0xaaa0_05ec);
            assert_eq!(b.transfer(req(Operation::Adc, x, 0)), Ok(1516));
            assert!(b.io.trace.ends_with(&[
                (ADC + 0x34, x),
                (ADC, 0),
                (ADC + 8, cr2 | (1 << 22)),
                (ADC, 0)
            ]));
        }
    }

    #[test]
    fn i2c_open_drain_recovery_restores_crl_or_crh_even_on_timeout() {
        let gpio = GPIO + 0x400;
        for (kind, base, first, gate) in [(Kind::I2c1, I2C, 6u8, 21), (Kind::I2c2, I2C2, 10, 22)] {
            let d = Device {
                kind,
                mask: 0,
                parameter: 1,
                ..D
            };
            let mut b = F103 {
                io: Model::default(),
                devices: &[d],
            };
            b.init(d).unwrap();
            assert_eq!(b.io.map[&APB1], 1 << gate);
            assert_eq!(b.io.map[&(base + 4)], 8);
            assert_eq!(b.io.map[&(base + 0x1c)], 40);
            assert_eq!(b.io.map[&(base + 0x20)], 9);
            assert_eq!(b.i2c_clear(base), Err(SsResult::State));
            let cfg = gpio + 4 * u32::from(first / 8);
            b.io.map.insert(cfg, 0x4444_4444);
            for index in first..=first + 1 {
                b.configure_pin(Pin {
                    bank: 1,
                    index,
                    open_drain: true,
                    ..PIN
                })
                .unwrap();
            }
            let mode = 0x4444_4444 | (0xaa << (4 * (first % 8)));
            assert_eq!(b.io.map[&cfg], mode);
            b.io.map.insert(gpio + 12, 1 << first);
            b.io.map.insert(base + 0x18, 2);
            let writes = b.io.writes;
            for r in [
                req(Operation::I2cRead, 7, 0),
                req(Operation::I2cWrite, 120, 0),
                req(Operation::I2cRead, 8, 256),
                req(Operation::I2cWrite, 8, 65536),
            ] {
                assert_eq!(b.transfer(r), Err(SsResult::Invalid));
            }
            assert_eq!(b.io.writes, writes);
            for (level, error) in [(0, SsResult::Timeout), (1 << first, SsResult::Busy)] {
                b.io.map.insert(gpio + 8, level);
                assert_eq!(b.transfer(req(Operation::I2cRead, 0x3c, 5)), Err(error));
                assert_eq!(b.io.map[&cfg], mode);
                assert_eq!(b.io.map[&(gpio + 0x10)], (1 << first) | (2 << (first + 16)));
                assert_eq!(b.io.map[&base], 1);
            }
            b.io.map.insert(gpio + 8, 3 << first);
            b.io.sequence.insert(base + 0x18, [2, 0, 1, 1, 0].into());
            b.io.map.insert(base + 0x14, 0xc7);
            b.io.sequence.insert(base + 0x10, [0xa5].into());
            assert_eq!(b.transfer(req(Operation::I2cRead, 0x3c, 5)), Ok(0xa5));
            assert_eq!(b.io.map[&cfg], mode);
            assert!(b.io.trace.contains(&(base + 0x10, 0x79)));
        }
    }
}

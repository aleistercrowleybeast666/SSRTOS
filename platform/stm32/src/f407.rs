//! STM32F407VG reference profile. Reset HSI = 16 MHz, APB1/2 undivided.
//! Bounded register polling. No pad, clock or DMA changes for disabled devices.
use super::{bus_v1, ip, Registers};
use super::{selected, silicon::f407 as chip};
pub use super::{Device, Kind, Pin};
use ss_core::{Ss, SsResult};
use ss_driver::{Backend, Operation, Request};
pub(super) const RCC: u32 = chip::RCC;
const AHB1: u32 = RCC + 0x30;
const APB1: u32 = RCC + 0x40;
const APB2: u32 = RCC + 0x44;
const GPIO: u32 = chip::GPIOA;
const UART1: u32 = chip::USART1.base;
const UART: u32 = chip::USART2.base;
const SPI: u32 = chip::SPI1.base;
const I2C: u32 = chip::I2C1.base;
const I2C2: u32 = chip::I2C2.base;
const CAN: u32 = chip::CAN1.base;
const TIM: u32 = chip::TIM2.base;
pub(super) const ADC: u32 = chip::ADC1.base;
const DAC: u32 = chip::DAC.base;
pub(super) const SD: u32 = chip::SDIO;
const DMA1: u32 = chip::DMA1;
const STREAM6: u32 = DMA1 + 0xa0;
const DMA_MASK: u32 = 0x3d << 16;
// The PIO storage service has bounded, preemptible polling gaps at -O0.
// Use its own PLLQ = 12.8 MHz with 100 kHz identification then 50 kHz
// data. The legacy one-block reader retains its 48 MHz / 240 profile.
pub(super) const SD_NAMED: bool = cfg!(feature = "sd-media");
pub(super) const SD_START: u32 = (1 << 8) | if SD_NAMED { 126 } else { 238 };
const HSI: u32 = chip::HSI;

// bxCAN: 1 sync + 13 BS1 + 2 BS2 = 16 time quanta. BRP is divider - 1.
// Check before enabling this peripheral, even for a hand-built descriptor.
fn can_500k_btr(apb1: u32) -> Ss<u32> {
    match apb1 {
        16_000_000 => Ok(0x001c_0001),
        24_000_000 => Ok(0x001c_0002),
        _ => Err(SsResult::Unsupported),
    }
}
const POLLS: usize = 2048;

pub struct F407<'a, R: Registers> {
    pub io: R,
    pub devices: &'a [Device],
}
impl<R: Registers> F407<'_, R> {
    // Constants are specialized per compiled board. The model uses reset rates.
    const RATES: [u32; 4] = match R::BUS_HZ {
        Some(rates) => rates,
        None => [HSI; 4],
    };
    pub const DMA_IRQ: u32 = 17;
    const TX: super::dma::TxRoute = super::dma::TxRoute {
        request: UART + 0x14,
        control: STREAM6,
        status: DMA1 + 4,
        clear: DMA1 + 12,
        flags: DMA_MASK,
        interrupts: 0x1e,
        irq: Self::DMA_IRQ,
    };
    pub fn dma_idle(&mut self) -> bool {
        Self::TX.idle(&mut self.io)
    }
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
            Kind::Gpio(bank) if selected::GPIO && bank <= 8 => self.clock(AHB1, bank),
            Kind::Gpio(_) if selected::GPIO => return Err(SsResult::Invalid),
            Kind::Usart1 if selected::UART => {
                self.clock(APB2, 4);
                ip::uart_v1_init(&mut self.io, UART1, Self::RATES[1], d.parameter)?;
            }
            Kind::Usart2 if selected::UART => {
                if !(1200..=1_000_000).contains(&d.parameter) {
                    return Err(SsResult::Invalid);
                }
                self.clock(APB1, 17);
                ip::uart_v1_init(&mut self.io, UART, Self::RATES[0], d.parameter)?;
                if d.dma {
                    self.clock(AHB1, 21);
                    ip::enable_irq(&mut self.io, Self::DMA_IRQ);
                }
            }
            Kind::Spi1 if selected::SPI => {
                if d.parameter > 3 {
                    return Err(SsResult::Invalid);
                }
                self.clock(APB2, 12);
                bus_v1::spi_init(&mut self.io, SPI, d.parameter);
            }
            Kind::I2c1 | Kind::I2c2 if selected::I2C => {
                let (base, gate) = if d.kind == Kind::I2c1 {
                    (I2C, 21)
                } else {
                    (I2C2, 22)
                };
                self.clock(APB1, gate);
                bus_v1::i2c_init(&mut self.io, base, Self::RATES[0] / 1_000_000);
            }
            Kind::Can1 if selected::CAN => {
                let timing = can_500k_btr(Self::RATES[0])?;
                self.clock(APB1, 25);
                self.io.write(CAN, 1);
                self.wait(CAN + 4, 1, 1)?;
                // Default is silent internal loopback.
                self.io.write(
                    CAN + 0x1c,
                    timing | if d.parameter == 0 { 3 << 30 } else { 0 },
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
            Kind::Tim2 if selected::TIMER => {
                if d.parameter == 0 {
                    return Err(SsResult::Invalid);
                }
                self.clock(APB1, 0);
                ip::timer_init(&mut self.io, TIM, Self::RATES[2], d, false)?;
            }
            Kind::Adc1 if selected::ADC => {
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
            Kind::Dac if selected::DAC => {
                self.clock(APB1, 29);
                self.io.write(DAC + 8, 0);
                self.io.write(DAC, 1);
            }
            Kind::Sdio if selected::SD && d.parameter <= 2 => {
                if R::BUS_HZ.is_none() {
                    // Dedicated PLLQ. SYSCLK remains HSI throughout.
                    if self.io.read(RCC) & (1 << 24) != 0 {
                        return Err(SsResult::Busy);
                    }
                    let card = d.parameter != 0 && SD_NAMED;
                    let pll = if card {
                        (15 << 24) | (192 << 6)
                    } else {
                        (7 << 24) | (336 << 6)
                    };
                    self.io.write(RCC + 4, pll | 16);
                    self.io.update(RCC, 0, 1 << 24);
                    self.wait(RCC, 1 << 25, 1 << 25)?;
                } else if self.io.read(RCC) & (3 << 24) != 3 << 24 {
                    return Err(SsResult::State);
                }
                self.clock(APB2, 11);
                self.io.write(SD, 3);
                self.io.write(
                    SD + 4,
                    if d.parameter != 0 {
                        SD_START
                    } else {
                        (1 << 8) | 118
                    },
                );
            }
            #[cfg(any(test, feature="usb-otg"))]
            Kind::Usb if selected::USB && !d.dma => super::usb::otg::prepare::<false>(&mut self.io,d.parameter)?,
            Kind::Flash if selected::FLASH => {}
            _ => return Err(SsResult::Unsupported),
        }
        Ok(())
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
        let result = bus_v1::i2c_pulses(&mut self.io, idr, bsrr, scl);
        self.io.write(bsrr, mask);
        self.io.write(gpio, mode);
        self.io.write(bsrr, (odr & mask) | ((!odr & mask) << 16));
        self.io.write(base, 1 << 15);
        bus_v1::i2c_init(&mut self.io, base, Self::RATES[0] / 1_000_000);
        result
    }
    fn i2c(&mut self, base: u32, clear: bool, address: u32, value: u32, read: bool) -> Ss<u32> {
        if !(8..=119).contains(&address) {
            return Err(SsResult::Invalid);
        }
        if clear && self.io.read(base + 0x18) & 2 != 0 {
            self.i2c_clear(base)?;
        }
        bus_v1::i2c(&mut self.io, base, address, value, read)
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
        if !self.dma_idle() {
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
        Self::TX.stop(&mut self.io)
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
        if matches!(d.kind, Kind::Spi1 | Kind::I2c1 | Kind::I2c2) && d.mask != 0 {
            return Err(SsResult::Unsupported);
        }
        if matches!(d.kind, Kind::Adc1 | Kind::Adc3) && d.outputs != 0 {
            return Err(SsResult::Unsupported);
        }
        use Operation::*;
        match (d.kind, r.op) {
            (Kind::Gpio(bank), PinRead | PinWrite) if selected::GPIO && bank <= 8 => {
                return ip::gpio(
                    &mut self.io,
                    GPIO + 0x400 * u32::from(bank),
                    0x10,
                    0x18,
                    d,
                    r,
                )
            }
            (Kind::Usart1, UartTx | UartRx) if selected::UART => {
                return ip::uart_v1(&mut self.io, UART1, r)
            }
            (Kind::Usart2, UartTx | UartRx) if selected::UART => {
                return ip::uart_v1(&mut self.io, UART, r)
            }
            (Kind::Spi1, SpiByte) if selected::SCALAR_SPI && x == 0 && v <= 255 => {
                return bus_v1::spi(&mut self.io, SPI, GPIO + 0x18, v, 1)
            }
            (Kind::Spi1, SpiWord) if selected::SCALAR_SPI && x == 0 && v <= 65535 => {
                return bus_v1::spi(&mut self.io, SPI, GPIO + 0x18, v, 2)
            }
            (Kind::I2c1, I2cRead) if selected::SCALAR_I2C && v <= 255 => {
                return self.i2c(I2C, d.parameter == 1, x, v, true)
            }
            (Kind::I2c1, I2cWrite) if selected::SCALAR_I2C && v <= 65535 => {
                return self.i2c(I2C, d.parameter == 1, x, v, false)
            }
            (Kind::I2c2, I2cRead) if selected::SCALAR_I2C && v <= 255 => {
                return self.i2c(I2C2, d.parameter == 1, x, v, true)
            }
            (Kind::I2c2, I2cWrite) if selected::SCALAR_I2C && v <= 65535 => {
                return self.i2c(I2C2, d.parameter == 1, x, v, false)
            }
            (Kind::Can1, CanSend) if selected::CAN && x <= 0x7ff => {
                if self.io.read(CAN + 8) & (1 << 26) == 0 {
                    return Err(SsResult::WouldBlock);
                }
                self.io.write(CAN + 0x184, 4);
                self.io.write(CAN + 0x188, v);
                self.io.write(CAN + 0x180, (x << 21) | 1);
            }
            (Kind::Can1, CanReceive) if selected::CAN && x <= 0x7ff => {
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
            (Kind::Tim2, Timer) if selected::TIMER => return Ok(self.io.read(TIM + 0x24)),
            #[cfg(any(test, feature = "timer-control"))]
            (Kind::Tim2, Pwm) if selected::TIMER && x == 1 && d.mask == 1 && d.outputs == 0 => {
                return super::timer::write_pulse(&mut self.io, TIM, d.parameter, false, v);
            }
            (Kind::Tim2, Pwm)
                if selected::TIMER && x == 1 && d.outputs & 1 != 0 && v <= d.parameter =>
            {
                self.io.write(TIM + 0x34, v)
            }
            (Kind::Adc1, Adc)
                if selected::SCALAR_ADC
                    && ((x < 10 && d.mask & (1 << x) != 0) || (x == 17 && d.parameter == 17)) =>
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
            (Kind::Dac, Dac) if selected::DAC && x == 1 && v <= 4095 => self.io.write(DAC + 8, v),
            (Kind::Flash, FlashRead)
                if selected::FLASH && ip::flash_word(x,d.parameter,1024*1024) =>
            {
                return Ok(self.io.read(x))
            }
            (Kind::Sdio, SdCommand) if selected::SD && d.parameter == 0 => {
                return self.sd_command(x, v)
            }
            _ => return Err(SsResult::Invalid),
        }
        Ok(0)
    }
}
#[cfg(any(test, feature = "ip-can"))]
impl<R: Registers> F407<'_, R> {
    /// The private silent loopback uses TX mailbox 0 and FIFO 0 only.
    /// Never reset the shared filter bank, CAN2 or a shared NVIC line.
    pub fn retire_loopback(&mut self, id: u16) -> Ss {
        const LIMIT: usize = 128;
        const TME0: u32 = 1 << 26;
        let d = self.devices.get(id as usize).ok_or(SsResult::Invalid)?;
        if !d.enabled || d.kind != Kind::Can1 || d.parameter != 0 {
            return Err(SsResult::Unsupported);
        }
        let io = &mut self.io;
        if io.read(CAN + 0x1c) >> 30 != 3 || io.read(CAN + 0x14) != 0 {
            return Err(SsResult::State);
        }
        if io.read(CAN + 8) & TME0 == 0 {
            io.write(CAN + 8, 1 << 7); // ABRQ0, not an RMW of W1C bits
            ip::wait_samples::<LIMIT>(io, CAN + 8, TME0, TME0)?;
        }
        io.update(CAN, 0, 1);
        ip::wait_samples::<LIMIT>(io, CAN + 4, 1, 1)?;
        Self::clear_loopback(io)?;
        io.update(CAN, 1, 0);
        ip::wait_samples::<LIMIT>(io, CAN + 4, 1, 0)?;
        Self::check_loopback(io)
    }

    fn clear_loopback(io: &mut R) -> Ss {
        // RM0090: at most three pending frames. Release one at a time
        // before acknowledging overflow and full (write one to clear).
        for _ in 0..3 {
            if io.read(CAN + 12) & 3 == 0 {
                break;
            }
            io.write(CAN + 12, 1 << 5);
        }
        io.write(CAN + 12, 0x18);
        io.write(CAN + 8, 1); // RQCP0 also clears TXOK0, ALST0, TERR0
        io.write(CAN + 0x18, 0); // LEC
        io.write(CAN + 4, 1 << 2); // ERRI
        io.fence();
        Self::check_loopback(io)
    }

    fn check_loopback(io: &mut R) -> Ss {
        if io.read(CAN + 8) & (0xf | (1 << 26)) != 1 << 26
            || io.read(CAN + 12) & 0x3b != 0
            || io.read(CAN + 0x18) & 0x77 != 0
            || io.read(CAN + 4) & (1 << 2) != 0
        {
            return Err(SsResult::State);
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::model::*;
    fn loopback_board(devices: &[Device]) -> F407<'_, Model> {
        let mut io = Model::default();
        io.map.insert(CAN + 0x1c, 3 << 30);
        io.map.insert(CAN + 8, (1 << 26) | 1);
        io.map.insert(CAN + 12, 0x18);
        for r in [4, 8, 12] {
            io.w1c.insert(CAN + r, CAN + r);
        }
        io.sequence.entry(CAN + 4).or_default().push_back(1);
        F407 { io, devices }
    }

    #[test]
    fn retire_aborts_mailbox_then_drains_three_frames_without_global_reset() {
        const LOCAL: Device = Device {
            kind: Kind::Can1,
            parameter: 0,
            ..D
        };
        let mut board = loopback_board(&[LOCAL]);
        board
            .io
            .sequence
            .entry(CAN + 8)
            .or_default()
            .extend([0, 1 << 26]);
        board
            .io
            .sequence
            .entry(CAN + 12)
            .or_default()
            .extend([3, 2, 1]);
        board.retire_loopback(0).unwrap();
        let trace = board.io.trace;
        assert_eq!(trace[0], (CAN + 8, 1 << 7));
        assert_eq!(trace.iter().filter(|w| **w == (CAN + 12, 32)).count(), 3);
        assert!(trace.iter().all(|(a, _)| (CAN..=CAN + 0x18).contains(a)));
        assert_eq!(trace.last(), Some(&(CAN, 0)));
    }

    #[test]
    fn retire_does_not_enable_a_stuck_mailbox_or_fifo() {
        const LOCAL: Device = Device {
            kind: Kind::Can1,
            parameter: 0,
            ..D
        };
        let mut board = loopback_board(&[LOCAL]);
        board.io.map.insert(CAN + 8, 0);
        assert_eq!(board.retire_loopback(0), Err(SsResult::Timeout));
        assert_eq!(board.io.trace, [(CAN + 8, 1 << 7)]);
        assert!(board.io.reads <= 132);
        let mut board = loopback_board(&[LOCAL]);
        board.io.map.insert(CAN + 12, 1);
        assert_eq!(board.retire_loopback(0), Err(SsResult::State));
        assert_eq!(board.io.map[&CAN] & 1, 1);
        let mut board = loopback_board(&[LOCAL]);
        board.io.map.insert(CAN + 0x14, 1);
        assert_eq!(board.retire_loopback(0), Err(SsResult::State));
        assert!(board.io.trace.is_empty());
    }

    #[test]
    fn can_timing_has_exact_rate_or_rejects_unknown_bus() {
        for hz in [16_000_000, 24_000_000] {
            let btr = can_500k_btr(hz).unwrap();
            let quanta = 3 + ((btr >> 16) & 15) + ((btr >> 20) & 7);
            assert_eq!(hz, 500_000 * quanta * ((btr & 1023) + 1));
            assert_eq!(btr >> 24, 0);
        }
        for hz in [0, 12_000_000, 23_999_999, 24_000_001, 42_000_000] {
            assert_eq!(can_500k_btr(hz), Err(SsResult::Unsupported));
        }
    }

    #[test]
    fn refuse_external_or_unassigned_can_before_mmio() {
        let devices = [
            Device {
                kind: Kind::Can1,
                parameter: 1,
                ..D
            },
            D,
        ];
        let mut board = loopback_board(&devices);
        assert_eq!(board.retire_loopback(0), Err(SsResult::Unsupported));
        assert_eq!(board.retire_loopback(1), Err(SsResult::Unsupported));
        assert_eq!(board.retire_loopback(2), Err(SsResult::Invalid));
        assert_eq!((board.io.writes, board.io.reads), (0, 0));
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
                mask: 0,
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
            mask: 0,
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
        b.io.w1c.insert(DMA1 + 12, DMA1 + 4);
        b.dma_stop().unwrap();
        assert!(b.dma_idle());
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
            outputs: 0,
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

//! STM32H743ZI. The default HSI64 path owns PLL1Q for FDCAN and SDMMC.
//! Explicit clock plans are validated separately before peripheral startup.
use super::{fdcan::Controller, h7_memory, ip, Device, Kind, Pin, Registers};
use super::{selected, silicon::h743 as chip};
use ss_arm::cache::{Direction, Transfer};
use ss_core::{Ss, SsResult};
use ss_driver::{Backend, Operation, Request};

const HSI: u32 = chip::HSI;
pub(super) const RCC: u32 = chip::RCC;
const AHB3: u32 = RCC + 0xd4;
const AHB1: u32 = RCC + 0xd8;
const AHB4: u32 = RCC + 0xe0;
const APB1L: u32 = RCC + 0xe8;
const APB1H: u32 = RCC + 0xec;
const APB2: u32 = RCC + 0xf0;
const GPIO: u32 = chip::GPIOA;
const UART1: u32 = chip::USART1.base;
const UART: u32 = chip::USART2.base;
const DMA: u32 = chip::DMA1;
const STREAM: u32 = DMA + 0x10;
// Memory increment, memory-to-peripheral, TCIE, TEIE and DMEIE. Byte-wide
// single transfers, normal mode, direct FIFO configuration (FCR=0).
const TX_CONTROL: u32 = (1 << 10) | (1 << 6) | (1 << 4) | (1 << 2) | (1 << 1);
const TX_TERMINAL: u32 = (1 << 5) | (1 << 3) | (1 << 2);
const MUX: u32 = chip::DMAMUX1;
const TIM: u32 = chip::TIM1.base;
pub(super) const ADC3: u32 = chip::ADC3.base;
const DBGMCU_IDCODE: u32 = 0x5C00_1000;
const QSPI: u32 = chip::QUADSPI;
const Q_SR: u32 = QSPI + 8;
const Q_FCR: u32 = QSPI + 12;
const Q_DR: u32 = QSPI + 0x20;
const Q_BUSY: u32 = 1 << 5;
const Q_COUNT: u32 = 0x3f << 8;
pub(super) const SD: u32 = chip::SDMMC1;

const CAN: Controller = Controller {
    base: chip::FDCAN1.base,
    ram: 0x4000_ac00,
    hz: 32_000_000,
    configurable: true,
};
const PLL_ON: u32 = 1 << 24;
const PLL_READY: u32 = 1 << 25;
const PLL_CFG: u32 = (2 << 2) | (1 << 17);
const PLL_MASK: u32 = 15 | (7 << 16);
const DIVIDERS: u32 = 49 | (1 << 9) | (9 << 16) | (1 << 24);

pub struct H743<'a, R: Registers> {
    pub io: R,
    pub devices: &'a [Device],
}
impl<R: Registers> H743<'_, R> {
    // Constants are specialized per compiled board. The model uses reset rates.
    const RATES: [u32; 4] = match R::BUS_HZ {
        Some(rates) => rates,
        None => [HSI; 4],
    };
    pub const DMA_IRQ: u32 = 11;
    const TX: super::dma::TxRoute = super::dma::TxRoute {
        request: UART + 8,
        control: STREAM,
        status: DMA,
        clear: DMA + 8,
        flags: 0x3d,
        interrupts: 0x1e,
        irq: Self::DMA_IRQ,
    };
    pub fn dma_idle(&mut self) -> bool {
        Self::TX.idle(&mut self.io)
    }
    /// Recheck the static plan applied by ss_arch_init before any device
    /// register is touched. No fallback to reset clocks on failure.
    pub fn configured_tree(&mut self, checks: &[[u32; 3]]) -> Ss {
        if super::clock::matches(&mut self.io, checks) {
            Ok(())
        } else {
            Err(SsResult::State)
        }
    }
    /// Reject clocks from a loader. This BSP does not own other PLL users.
    pub fn reset_tree(&mut self) -> Ss {
        let io = &mut self.io;
        if io.read(RCC) & ((1 << 2) | (3 << 3)) != 1 << 2
            || io.read(RCC + 0x10) & (7 << 3) != 0
            || io.read(RCC + 0x18) & 0xf0f != 0
            || io.read(RCC + 0x1c) & 0x770 != 0
        {
            return Err(SsResult::State);
        }
        Ok(())
    }
    pub fn serial_source(&mut self, hw: super::silicon::Instance) -> Ss {
        use super::silicon::Ip;
        let (offset, mask) = match hw.ip {
            Ip::Spi3 if hw.base == chip::SPI6.base => (0x58, 7 << 28),
            Ip::Spi3 if hw.base == chip::SPI4.base || hw.base == chip::SPI5.base => (0x50, 7 << 16),
            Ip::Spi3 => {
                self.ensure_pll()?;
                (0x50, 7 << 12)
            }
            Ip::I2C2 if hw.base == chip::I2C4.base => (0x58, 3 << 8),
            Ip::I2C2 => (0x54, 3 << 12),
            _ => return Ok(()),
        };
        if self.io.read(RCC + offset) & mask != 0 {
            return Err(SsResult::State);
        }
        Ok(())
    }
    pub fn can_source(&mut self) -> Ss {
        self.ensure_pll()?;
        self.io.update(RCC + 0x50, 3 << 28, 1 << 28);
        Ok(())
    }
    fn ensure_pll(&mut self) -> Ss {
        let io = &mut self.io;
        let cr = io.read(RCC);
        if cr & PLL_ON != 0 {
            // The second consumer must find exactly the same active PLL.
            return if cr & PLL_READY != 0
                && io.read(RCC + 0x28) & 0x3f3 == 10 << 4
                && io.read(RCC + 0x2c) & PLL_MASK == PLL_CFG
                && io.read(RCC + 0x30) == DIVIDERS
            {
                Ok(())
            } else {
                Err(SsResult::Busy)
            };
        }
        if cr & ((1 << 26) | (1 << 28) | PLL_READY) != 0 {
            return Err(SsResult::Busy);
        }
        // M=10, N=50, Q=10, 6.4 MHz input, 320 MHz wide VCO.
        io.update(RCC + 0x28, 0x3f3, 10 << 4);
        io.update(RCC + 0x2c, PLL_MASK, PLL_CFG);
        io.write(RCC + 0x30, DIVIDERS);
        io.update(RCC, 0, PLL_ON);
        for _ in 0..32768 {
            if io.read(RCC) & PLL_READY != 0 {
                return Ok(());
            }
        }
        io.update(RCC, PLL_ON, 0);
        Err(SsResult::Timeout)
    }
    pub fn configure_pin(&mut self, p: Pin) -> Ss {
        if !matches!((p.bank, p.index), (0..=4, _) | (5, 3..=14) | (6, 6)) {
            return Err(SsResult::Invalid);
        }
        ip::pin_v2(&mut self.io, AHB4, GPIO, p)
    }
    #[cfg(any(test, feature = "timer-control"))]
    /// Only internal compare mode can be reconfigured dynamically.
    pub fn timer_command(&mut self, id: u16, command: ss_driver::TimerCommand) -> Ss<u32> {
        let d = *self.devices.get(id as usize).ok_or(SsResult::Invalid)?;
        if !d.enabled || d.kind != Kind::Tim1 || d.mask != 1 || d.outputs != 0 {
            return Err(SsResult::Unsupported);
        }
        super::timer::command(&mut self.io, TIM, d.parameter, true, command)
    }
    pub fn init(&mut self, d: Device) -> Ss {
        if !d.enabled {
            return Ok(());
        }
        match d.kind {
            Kind::Gpio(bank) if selected::GPIO && bank <= 6 => ip::clock(&mut self.io, AHB4, bank),
            Kind::Usart1 if selected::UART => {
                ip::clock(&mut self.io, APB2, 4);
                ip::uart_v2_init(
                    &mut self.io,
                    UART1,
                    R::SERIAL_HZ.map_or(Self::RATES[1], |v| v[0]),
                    d.parameter,
                    false,
                )?;
            }
            Kind::Usart2 if selected::UART => {
                let io = &mut self.io;
                ip::clock(io, APB1L, 17);
                ip::uart_v2_init(
                    io,
                    UART,
                    R::SERIAL_HZ.map_or(Self::RATES[0], |v| v[1]),
                    d.parameter,
                    d.mask == 3 && d.dma,
                )?;
                if d.dma {
                    ip::clock(io, AHB1, 0);
                    if io.read(STREAM) & 1 != 0 {
                        return Err(SsResult::Busy);
                    }
                    io.write(MUX, 44);
                    io.write(DMA + 8, 0x3d);
                    ip::enable_irq(io, Self::DMA_IRQ);
                }
            }
            Kind::Tim1 if selected::TIMER && (1..=65535).contains(&d.parameter) => {
                ip::clock(&mut self.io, APB2, 0);
                ip::timer_init(&mut self.io, TIM, Self::RATES[3], d, true)?;
            }
            Kind::Fdcan1 if selected::CAN => {
                self.ensure_pll()?;
                self.io.update(RCC + 0x50, 3 << 28, 1 << 28);
                ip::clock(&mut self.io, APB1H, 8);
                CAN.init(&mut self.io, d.parameter >> 1, d.parameter & 1 != 0)?;
            }
            Kind::Sdmmc1 if selected::SD && d.parameter <= 2 => {
                use super::media_clock::Fixed;
                let start=if d.parameter==0 {Fixed::<R>::SDMMC_RAW} else {Fixed::<R>::SDMMC.startup};
                if start==0 {return Err(SsResult::State);}
                if R::BUS_HZ.is_none() {
                    self.ensure_pll()?;
                    self.io.update(RCC + 0x4c, 1 << 16, 0);
                }
                ip::clock(&mut self.io, AHB3, 16);
                self.io.write(SD, 0);
                self.io.write(SD + 4, start);
                if self.io.read(SD+4) != start {return Err(SsResult::Io)}
                self.io.write(SD, 3);
                // Boot-only guard before commands. Board must supply the card
                // and its external pull-ups before entering the application.
                for _ in 0..65536 {
                    let _ = self.io.read(SD);
                }
            }
            Kind::QuadSpi if selected::QSPI => {
                let io = &mut self.io;
                let control=super::media_clock::Fixed::<R>::QUAD;
                if control==0 {return Err(SsResult::State);}
                if R::SERIAL_HZ.is_none() {
                    io.update(RCC + 0x4c, 3 << 4, 0);
                }
                ip::clock(io, AHB3, 14);
                if io.read(Q_SR) & Q_BUSY != 0 {
                    return Err(SsResult::Busy);
                }
                io.write(QSPI, control & !1);
                io.write(QSPI + 4, (22 << 16) | (7 << 8));
                io.write(Q_FCR, 0x1b);
                io.write(QSPI, control);
                if io.read(QSPI) != control || io.read(QSPI+4) != (22<<16 | 7<<8) {
                    return Err(SsResult::Io);
                }
            }
            Kind::Adc3 if selected::ADC && d.parameter == 19 && d.mask == 0 => {
                self.reference_init()?
            }
            #[cfg(any(test, feature="usb-otg"))]
            Kind::Usb if selected::USB && !d.dma => super::usb::otg::prepare::<true>(&mut self.io,d.parameter)?,
            Kind::Flash if selected::FLASH => {}
            _ => return Err(SsResult::Unsupported),
        }
        Ok(())
    }
    // H743 VREFINT is internal to ADC3. Use only HCLK4 and no GPIO.
    fn reference_init(&mut self) -> Ss {
        let io = &mut self.io;
        ip::clock(io, AHB4, 24);
        let cr = ADC3 + 8;
        if io.read(cr) & (1 | 4 | (1 << 31)) != 0 {
            return Err(SsResult::Busy);
        }
        // Synchronous HCLK/4 = 16 MHz. After rev Y the converter has
        // another /2 divider and uses BOOST=01 for its 8 MHz clock.
        let boost = if io.read(DBGMCU_IDCODE) >> 16 > 0x1003 {
            1 << 8
        } else {
            0
        };
        io.update(ADC3 + 0x308, 3 << 16, (3 << 16) | (1 << 22));
        io.update(cr, 1 << 29, 0);
        io.update(cr, 3 << 8, (1 << 28) | boost);
        for _ in 0..2048 {
            let _ = io.read(ADC3 + 0x308);
        }
        ip::wait(io, ADC3, 1 << 12, 1 << 12)?;
        // Single-ended offset calibration with ADEN clear.
        io.update(cr, (1 << 30) | (1 << 16), 1 << 31);
        ip::wait(io, cr, 1 << 31, 0)?;
        for _ in 0..64 {
            let _ = io.read(ADC3 + 0x308);
        }
        io.update(ADC3 + 0x0c, 7 << 2, 2 << 2); // RES = 12 bits
        io.write(ADC3 + 0x1c, 1 << 19); // preselect channel 19
        io.update(ADC3 + 0x18, 7 << 27, 7 << 27); // 810.5 cycles
        io.write(ADC3, 1);
        io.update(cr, 0, 1);
        ip::wait(io, ADC3, 1, 1)
    }
    // RM0433 indirect read, single-bit SDR, bank 1. No application-supplied
    // opcode and no memory-array access. Never read DR with an empty FIFO.
    fn qspi_identify(&mut self, index: u32) -> Ss<u32> {
        let (count, ccr) = match index {
            0 => (3, 0x9f),
            1..=64 => (4, 0x5a | (1 << 10) | (2 << 12) | (8 << 18)),
            _ => return Err(SsResult::Invalid),
        };
        let io = &mut self.io;
        if io.read(Q_SR) & (Q_BUSY | Q_COUNT) != 0 {
            return Err(SsResult::Busy);
        }
        io.write(Q_FCR, 0x1b);
        io.write(QSPI + 0x10, count - 1);
        io.write(QSPI + 0x14, ccr | (1 << 8) | (1 << 24) | (1 << 26));
        if index != 0 {
            io.write(QSPI + 0x18, (index - 1) * 4);
        }
        let result = (|| {
            for _ in 0..2048 {
                let sr = io.read(Q_SR);
                if sr & 1 != 0 {
                    return Err(SsResult::Io);
                }
                if sr & 2 == 0 {
                    continue;
                }
                if sr & Q_COUNT != count << 8 {
                    return Err(SsResult::Io);
                }
                let mut data = [0u8; 4];
                for b in &mut data[..count as usize] {
                    *b = io.read_byte(Q_DR);
                }
                ip::wait(io, Q_SR, Q_BUSY | Q_COUNT, 0)?;
                return Ok(if index == 0 {
                    u32::from_be_bytes(data) >> 8
                } else {
                    u32::from_le_bytes(data)
                });
            }
            Err(SsResult::Timeout)
        })();
        if result.is_err() {
            io.update(QSPI, 0, 2);
            ip::wait(io, Q_SR, Q_BUSY | Q_COUNT, 0)?;
        }
        io.write(Q_FCR, 0x1b);
        result
    }
    fn sd_command(&mut self, index: u32, arg: u32) -> Ss<u32> {
        // Identification/status only. No data path, writes or card lock.
        if !matches!(index, 0 | 8 | 13 | 41 | 55) {
            return Err(SsResult::Unsupported);
        }
        let io = &mut self.io;
        if io.read(SD + 0x34) & (1 << 13) != 0 {
            return Err(SsResult::Busy);
        }
        io.write(SD + 0x38, 0xc5);
        io.write(SD + 8, arg);
        let response = u32::from(index != 0);
        io.write(SD + 12, (1 << 12) | (response << 8) | index);
        for _ in 0..65536 {
            let status = io.read(SD + 0x34);
            if status & 4 != 0 {
                return Err(SsResult::Timeout);
            }
            if status & 1 != 0 && index != 41 {
                return Err(SsResult::Io);
            }
            if index == 0 && status & 0x80 != 0 {
                return Ok(0);
            }
            if index != 0 && (status & 0x40 != 0 || (index == 41 && status & 1 != 0)) {
                return Ok(io.read(SD + 0x14));
            }
        }
        Err(SsResult::Timeout)
    }
    /// CM7 in D1, DMA1 in D2. A whole aligned allocation in AXI SRAM is
    /// cleaned to the point of coherency before the stream can read it.
    pub fn dma_start(&mut self, source: u32, len: u32) -> Ss<Transfer> {
        h7_memory::check_tx(source, len)?;
        let io = &mut self.io;
        if !Self::TX.idle(io) {
            return Err(SsResult::Busy);
        }
        if io.read(MUX) != 44 {
            return Err(SsResult::Fault);
        }
        let memory = Transfer::begin(io, source, 64, Direction::ToDevice)?;
        io.write(DMA + 8, 0x3d);
        io.write(STREAM + 4, len);
        io.write(STREAM + 8, UART + 0x28);
        io.write(STREAM + 12, source);
        io.write(STREAM + 20, 0);
        io.write(STREAM, TX_CONTROL);
        io.fence();
        io.write(STREAM, TX_CONTROL | 1);
        io.update(UART + 8, 0, 1 << 7);
        Ok(memory)
    }
    pub fn dma_irq(&mut self) -> Option<Ss> {
        let flags = self.io.read(DMA) & 0x3d;
        // RM0433 rev 6 §14.3.20. Direct-mode memory-to-peripheral
        // requests can wait for the bus with FEIF set. FEIE is disabled.
        // FEIF/HTIF alone cannot retire a lease. Require TCIF, NDTR=0,
        // no TEIF/DMEIF and a read-back of the exact direct TX route.
        if flags & TX_TERMINAL == 0 {
            return None;
        }
        let complete = flags & TX_TERMINAL == (1 << 5)
            && self.io.read(STREAM + 4) == 0
            && self.io.read(STREAM) & !1 == TX_CONTROL
            && self.io.read(STREAM + 20) & 0x87 == 0
            && self.io.read(STREAM + 8) == UART + 0x28
            && self.io.read(MUX) == 44;
        self.io.write(DMA + 8, flags);
        Some(if complete { Ok(()) } else { Err(SsResult::Io) })
    }
    pub fn dma_stop(&mut self) -> Ss {
        Self::TX.stop(&mut self.io)
    }
    pub fn fd_send(&mut self, id: u32, payload: &[u8]) -> Ss {
        CAN.send(&mut self.io, id, payload, true)
    }
    pub fn fd_receive(&mut self, id: u32, bytes: &mut [u8; 64]) -> Ss<usize> {
        CAN.receive(&mut self.io, id, true, bytes)
    }
}

impl<R: Registers> Backend for H743<'_, R> {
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
        if matches!(d.kind, Kind::Adc1 | Kind::Adc3) && d.outputs != 0 {
            return Err(SsResult::Unsupported);
        }
        use Operation::*;
        match (d.kind, r.op) {
            (Kind::Gpio(b), PinRead | PinWrite) if selected::GPIO && b <= 6 => {
                ip::gpio(&mut self.io, GPIO + 0x400 * u32::from(b), 0x10, 0x18, d, r)
            }
            (Kind::Usart1, UartTx | UartRx) if selected::UART => {
                ip::uart_v2(&mut self.io, UART1, r)
            }
            (Kind::Usart2, UartTx | UartRx) if selected::UART => ip::uart_v2(&mut self.io, UART, r),
            (Kind::Tim1, Timer) if selected::TIMER => Ok(self.io.read(TIM + 0x24) & 0xffff),
            #[cfg(any(test, feature = "timer-control"))]
            (Kind::Tim1, Pwm) if selected::TIMER && x == 1 && d.mask == 1 && d.outputs == 0 => {
                super::timer::write_pulse(&mut self.io, TIM, d.parameter, true, v)
            }
            (Kind::Tim1, Pwm)
                if selected::TIMER && x == 1 && d.outputs & 1 != 0 && v <= d.parameter =>
            {
                self.io.write(TIM + 0x34, v);
                Ok(0)
            }
            (Kind::Fdcan1, CanSend) if selected::CAN => {
                CAN.send(&mut self.io, x, &v.to_le_bytes(), false)?;
                Ok(0)
            }
            (Kind::Fdcan1, CanReceive) if selected::CAN => {
                let mut data = [0; 64];
                if CAN.receive(&mut self.io, x, false, &mut data)? != 4 {
                    return Err(SsResult::Io);
                }
                Ok(u32::from_le_bytes([data[0], data[1], data[2], data[3]]))
            }
            (Kind::Flash, FlashRead)
                if selected::FLASH && ip::flash_word(x,d.parameter,2048*1024) =>
            {
                Ok(self.io.read(x))
            }
            (Kind::Adc3, Adc)
                if selected::SCALAR_ADC && x == 19 && d.parameter == 19 && d.mask == 0 =>
            {
                ip::adc_single(&mut self.io, ADC3, x)
            }
            (Kind::QuadSpi, QspiIdentify) if selected::QSPI_IDENTIFY && d.parameter == 0 => {
                self.qspi_identify(x)
            }
            (Kind::Sdmmc1, SdCommand) if selected::SD_COMMAND && d.parameter == 0 => self.sd_command(x, v),
            _ => Err(SsResult::Invalid),
        }
    }
}

#[cfg(any(test, feature = "ip-can"))]
impl<R: Registers> H743<'_, R> {
    pub fn retire_loopback(&mut self, id: u16) -> Ss {
        let d = self.devices.get(id as usize).ok_or(SsResult::Invalid)?;
        if !d.enabled || d.kind != Kind::Fdcan1 || d.parameter & 1 != 0 {
            return Err(SsResult::Unsupported);
        }
        CAN.retire_loopback(&mut self.io)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::model::*;
    #[test]
    fn spi6_never_enables_an_unrelated_pll_or_reads_the_spi123_selector() {
        let mut board=H743{io:Model::default(),devices:&[]};
        board.io.map.insert(RCC+0x50,7<<12);
        board.serial_source(chip::SPI6).unwrap();
        board.io.map.insert(RCC+0x58,1<<28);
        assert_eq!(board.serial_source(chip::SPI6),Err(SsResult::State));
        assert_eq!(board.io.writes,0);
    }
    #[test]
    fn configured_peripherals_recheck_the_selected_tree_before_enabling_clocks() {
        let mut board = H743 {
            io: Model::default(),
            devices: &[],
        };
        // Captured D1/D2 prescalers and PLL1 output on the H743 TIM1 case.
        let checks = [
            [RCC, 0x0300_001d, 0x0300_0005],
            [RCC + 0x10, 0x803f, 0x1b],
            [RCC + 0x18, 0xf7f, 0x48],
            [RCC + 0x1c, 0x770, 0x440],
        ];
        for [addr, _, value] in checks {
            board.io.map.insert(addr, value);
        }
        assert_eq!(board.reset_tree(), Err(SsResult::State));
        board.configured_tree(&checks).unwrap();
        assert_eq!(board.configured_tree(&[]), Err(SsResult::State));
        for [addr, mask, value] in checks {
            board.io.map.insert(addr, value ^ mask);
            assert_eq!(board.configured_tree(&checks), Err(SsResult::State));
            board.io.map.insert(addr, value);
        }
        assert_eq!(board.io.writes, 0);
    }

    #[test]
    fn reference_calibration_clock_revision_and_permissions() {
        let d = Device {
            kind: Kind::Adc3,
            parameter: 19,
            mask: 0,
            outputs: 0,
            ..D
        };
        let mut b = H743 {
            io: Model::default(),
            devices: &[d],
        };
        assert_eq!(b.init(d), Err(SsResult::Timeout)); // regulator is not ready
        b.io.map.insert(ADC3 + 8, 1);
        assert_eq!(b.init(d), Err(SsResult::Busy));
        for rev in [0x1003u32, 0x2003] {
            b.io = Model::default();
            b.io.map.insert(DBGMCU_IDCODE, (rev << 16) | 0x450);
            b.io.map.insert(ADC3, 1 << 12);
            assert_eq!(b.init(d), Err(SsResult::Timeout)); // calibration never clears
            let boost = if rev == 0x1003 { 0 } else { 1 << 8 };
            let ready = (1 << 28) | boost;
            b.io.sequence
                .insert(ADC3 + 8, [0, 1 << 29, 0, ready, ready, ready].into());
            b.init(d).unwrap();
            assert_eq!(b.io.map[&AHB4], 1 << 24);
            assert_eq!(b.io.map[&(ADC3 + 0x308)], (3 << 16) | (1 << 22));
            assert_eq!(b.io.map[&(ADC3 + 0x0c)] & 0x1c, 8);
            assert_eq!(b.io.map[&(ADC3 + 0x1c)], 1 << 19);
            assert_eq!(b.io.map[&(ADC3 + 0x18)], 7 << 27);
            assert_eq!(b.io.map[&(ADC3 + 8)], ready | 1);
            assert_eq!(
                b.transfer(req(Operation::Adc, 18, 0)),
                Err(SsResult::Invalid)
            );
            b.io.map.insert(ADC3 + 0x40, 0x4567);
            b.io.sequence.insert(ADC3, [0, 4, 4].into());
            assert_eq!(b.transfer(req(Operation::Adc, 19, 0)), Ok(0x567));
            assert_eq!(b.io.map[&(ADC3 + 0x30)], 19 << 6);
            assert_eq!(b.transfer(req(Operation::Adc, 19, 0)), Err(SsResult::Busy));
            b.io.map.insert(ADC3 + 8, ready | 1);
            b.io.sequence.insert(ADC3, [4, 20].into());
            assert_eq!(
                b.transfer(req(Operation::Adc, 19, 0)),
                Err(SsResult::Overflow)
            );
        }
    }
    #[test]
    fn hsi_pll_cold_lock_reuse_timeout_and_foreign_clock() {
        let mut b = H743 {
            io: Model::default(),
            devices: &[],
        };
        assert!(b.reset_tree().is_err());
        b.io.map.insert(RCC, 4);
        b.reset_tree().unwrap();
        assert_eq!(b.ensure_pll(), Err(SsResult::Timeout));
        assert_eq!(b.io.map[&RCC] & PLL_ON, 0);
        b.io.sequence
            .insert(RCC, [4, 4, 4 | PLL_ON | PLL_READY].into());
        b.ensure_pll().unwrap();
        assert_eq!(b.io.map[&(RCC + 0x28)] & 0x3f3, 160);
        assert_eq!(b.io.map[&(RCC + 0x30)], 0x01090231);
        b.io.map.insert(RCC, 4 | PLL_ON | PLL_READY);
        b.init(Device {
            kind: Kind::Fdcan1,
            parameter: 0x123 << 1,
            ..D
        })
        .unwrap();
        assert_eq!(b.io.map[&(RCC + 0x50)], 1 << 28);
        b.init(Device {
            kind: Kind::Sdmmc1,
            parameter: 0,
            ..D
        })
        .unwrap();
        assert_eq!(b.io.map[&(SD + 4)], 80);
        b.io.map.insert(RCC + 0x30, 0);
        assert_eq!(b.ensure_pll(), Err(SsResult::Busy));
    }
    #[test]
    fn qspi_id_sfdp_bounds_busy_and_recovery() {
        let devices = [Device {
            kind: Kind::QuadSpi,
            parameter: 0,
            ..D
        }];
        let mut b = H743 {
            io: Model::default(),
            devices: &devices,
        };
        b.init(devices[0]).unwrap();
        assert_eq!(b.io.map[&AHB3], 1 << 14);
        assert_eq!(b.io.map[&QSPI], (63 << 24) | 1);
        let read = |n| req(Operation::QspiIdentify, n, 0);
        b.io.sequence.insert(Q_SR, [0, 0x302, 0].into());
        b.io.sequence.insert(Q_DR, [0xef, 0x40, 0x17].into());
        assert_eq!(b.transfer(read(0)), Ok(0xef4017));
        assert_eq!(b.io.map[&(QSPI + 0x14)], 0x0500_019f);
        assert!(!b.io.map.contains_key(&(QSPI + 0x18)));
        b.io.sequence.insert(Q_SR, [0, 0x402, 0].into());
        b.io.sequence.insert(Q_DR, [0x53, 0x46, 0x44, 0x50].into());
        assert_eq!(b.transfer(read(1)), Ok(0x5044_4653));
        assert_eq!(b.io.map[&(QSPI + 0x14)], 0x0520_255a);
        assert_eq!(b.io.map[&(QSPI + 0x18)], 0);
        b.io.sequence.insert(Q_SR, [0, 0x402, 0].into());
        assert_eq!(b.transfer(read(64)), Ok(0));
        assert_eq!(b.io.map[&(QSPI + 0x18)], 252);
        let writes = b.io.writes;
        assert_eq!(b.transfer(read(65)), Err(SsResult::Invalid));
        assert_eq!(
            b.transfer(req(Operation::FlashRead, 0, 0)),
            Err(SsResult::Invalid)
        );
        b.io.sequence.insert(Q_SR, [Q_BUSY].into());
        assert_eq!(b.transfer(read(0)), Err(SsResult::Busy));
        assert_eq!(b.io.writes, writes);
        for sr in [1, 0x202] {
            b.io.sequence.insert(Q_SR, [0, sr, 0].into());
            assert_eq!(b.transfer(read(0)), Err(SsResult::Io));
        }
        assert_eq!(b.transfer(read(0)), Err(SsResult::Timeout));
        assert!(!b.io.map.contains_key(&Q_DR));
    }
    #[test]
    fn sdmmc_id_only_busy_crc_and_timeout() {
        let d = Device {
            kind: Kind::Sdmmc1,
            parameter: 0,
            ..D
        };
        let mut b = H743 {
            io: Model::default(),
            devices: &[d],
        };
        for index in [17, 24, 25, 32, 33, 38, 42] {
            assert_eq!(
                b.transfer(req(Operation::SdCommand, index, 0)),
                Err(SsResult::Unsupported)
            );
        }
        assert_eq!(b.io.writes, 0);
        b.io.map.insert(SD + 0x34, 1 << 13);
        assert_eq!(b.sd_command(8, 0x1aa), Err(SsResult::Busy));
        b.io.map.insert(SD + 0x34, 1);
        assert_eq!(b.sd_command(8, 0x1aa), Err(SsResult::Io));
        b.io.map.insert(SD + 0x14, 0x80ff8000);
        assert_eq!(b.sd_command(41, 0), Ok(0x80ff8000));
        b.io.map.insert(SD + 0x34, 4);
        assert_eq!(b.sd_command(55, 0), Err(SsResult::Timeout));
        b.io.map.insert(SD + 0x34, 0x80);
        assert_eq!(b.sd_command(0, 0), Ok(0));
        assert_eq!(b.io.map[&(SD + 12)], 1 << 12);
    }
    #[test]
    fn direct_tx_needs_a_clean_completion_even_when_feif_is_set() {
        let mut b = H743 {
            io: Model::default(),
            devices: &[D],
        };
        b.io.w1c.insert(DMA + 8, DMA);
        b.io.map.insert(STREAM, 0x456);
        b.io.map.insert(STREAM + 8, UART + 0x28);
        b.io.map.insert(STREAM + 20, 0x20);
        b.io.map.insert(MUX, 44);
        for flags in 0..64 {
            for left in [0, 1] {
                b.io.map.insert(DMA, flags | 0x400);
                b.io.map.insert(STREAM + 4, left);
                let wanted = if flags & 0x0c != 0 {
                    Some(Err(SsResult::Io))
                } else if flags & 0x20 == 0 {
                    None
                } else if left == 0 {
                    Some(Ok(()))
                } else {
                    Some(Err(SsResult::Io))
                };
                assert_eq!(b.dma_irq(), wanted, "flags {flags:#04x} left {left}");
                assert_ne!(b.io.map[&DMA] & 0x400, 0);
            }
        }
        // H743 hardware witness: TCIF + HTIF + FEIF, zero NDTR. Check
        // that the same combination cannot authorize a different mode.
        b.io.map.insert(STREAM + 4, 0);
        for (addr, mask) in [
            (STREAM, 1 << 6),
            (STREAM, 1 << 23),
            (STREAM + 20, 4),
            (STREAM + 20, 0x80),
            (STREAM + 8, 4),
            (MUX, 1),
        ] {
            let value = b.io.map[&addr];
            b.io.map.insert(addr, value ^ mask);
            b.io.map.insert(DMA, 0x31);
            assert_eq!(b.dma_irq(), Some(Err(SsResult::Io)));
            b.io.map.insert(addr, value);
        }
        b.io.map.insert(DMA, 0x31);
        assert_eq!(b.dma_irq(), Some(Ok(())));
    }

    #[test]
    fn dma_cache_clean_before_enable_and_no_tcm() {
        let mut b = H743 {
            io: Model::default(),
            devices: &[D],
        };
        b.io.map.insert(UART + 0x1c, 3 << 21);
        b.io.map.insert(0xe000_ed14, 1 << 16);
        b.init(Device { dma: true, ..D }).unwrap();
        assert_eq!(b.io.map[&MUX], 44);
        assert_eq!(b.io.map[&(UART + 12)], 556);
        assert!(b.dma_start(0x20000000, 64).is_err());
        let tx = b.dma_start(0x2400_2000, 3).unwrap();
        assert_eq!(b.io.map[&(STREAM + 8)], UART + 0x28);
        let line1 =
            b.io.trace
                .iter()
                .position(|item| *item == (0xe000ef68, 0x24002000))
                .unwrap();
        let line2 =
            b.io.trace
                .iter()
                .position(|item| *item == (0xe000ef68, 0x24002020))
                .unwrap();
        let enabled =
            b.io.trace
                .iter()
                .position(|(r, v)| *r == STREAM && v & 1 != 0)
                .unwrap();
        assert!(line1 < line2 && line2 < enabled);
        b.io.map.insert(DMA, 1 << 5);
        assert_eq!(b.dma_irq(), Some(Err(SsResult::Io)));
        b.io.map.insert(STREAM + 4, 0);
        b.io.map.insert(DMA, 1 << 5);
        assert_eq!(b.dma_irq(), Some(Ok(())));
        b.io.w1c.insert(DMA + 8, DMA);
        b.dma_stop().unwrap();
        assert!(b.dma_idle());
        tx.complete(&mut b.io);
        b.io.map.insert(DMA, 0x2d);
        assert_eq!(b.dma_irq(), Some(Err(SsResult::Io)));
        b.io.map.insert(MUX, 27);
        assert!(matches!(b.dma_start(0x2400_2000, 64), Err(SsResult::Fault)));
    }
}

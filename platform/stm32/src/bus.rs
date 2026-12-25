//! Legacy and routed STM32 SPI and I2C transfers. Each service step
//! advances a single hardware event. No wait loops or application pointers.
use super::{bus_v1, native::Route, selected, silicon::Ip, Device, Kind, Registers};
#[cfg(any(test, feature = "ip-burst"))]
pub mod burst;
#[cfg(any(test, feature = "ip-events"))]
mod events;
#[cfg(any(test, feature = "ip-recover"))]
mod recovery;
mod routed;
#[cfg(any(test,feature="ip-dma2d"))]
pub mod raster;
#[cfg(any(test, feature = "uart-events"))]
mod uart_events;
#[cfg(any(test, feature = "ip-scan"))]
mod scan;
#[cfg(any(test,feature="ip-frames"))]
pub mod frame;
pub trait FrameIo: Registers {
    #[cfg(any(test,feature="ip-frames"))]
    fn frame_window(&self, _device:u16)->Option<frame::Window>{None}
    #[cfg(any(test,feature="ip-dma2d"))]
    fn raster_surface(&self) -> Option<(u32,u32)>{None}
    /// A checked index into the kernel's fixed 64-byte DMA allocations.
    fn dma_buffer(&self, _index: u8) -> Option<u32> {
        None
    }
    fn read_half(&mut self, address: u32) -> u16;
    fn write_half(&mut self, address: u32, value: u16);
}
use ss_core::{Ss, SsResult};
use ss_driver::bus::{Bus, Port, Transfer, CAPACITY};

const SPI: u32 = 0x4001_3000;
const I2C1: u32 = 0x4000_5400;
const I2C2: u32 = 0x4000_5800;

const SPI_RXNE: u32 = 1;
const SPI_TXE: u32 = 2;
const SPI_BUSY: u32 = 1 << 7;
const SPI_ERROR: u32 = 0x70;
const CS: u32 = 1 << 4;
const START: u32 = 1 << 8;
const STOP: u32 = 1 << 9;
const ACK: u32 = 1 << 10;
const POS: u32 = 1 << 11;
const SB: u32 = 1;
const ADDR: u32 = 2;
const BTF: u32 = 4;
const RXNE: u32 = 1 << 6;
const TXE: u32 = 1 << 7;
const ERROR: u32 = 0xdf00;
const MASTER: u32 = 1;
const BUSY: u32 = 2;

#[derive(Clone, Copy, PartialEq, Eq)]
pub enum Host {
    F103,
    F407,
    Routed,
}

impl Host {
    const fn gpio(self) -> (u32, u32) {
        // PA4 active-low select. BSRR and ODR differ on the legacy GPIO.
        match self {
            Self::Routed => unreachable!(),
            Self::F103 => (0x4001_0810, 0x4001_080c),
            Self::F407 => (0x4002_0018, 0x4002_0014),
        }
    }
    const fn reset(self, spi: bool) -> u32 {
        match (self, spi) {
            (Self::Routed, _) => unreachable!(),
            (Self::F103, true) => 0x4002_100c,
            (Self::F103, false) => 0x4002_1010,
            (Self::F407, true) => 0x4002_3824,
            (Self::F407, false) => 0x4002_3820,
        }
    }
    const fn mhz(self) -> u32 {
        match self {
            Self::Routed => unreachable!(),
            Self::F103 => 8,
            Self::F407 => 16,
        }
    }
}

#[derive(PartialEq, Eq, Clone, Copy)]
enum Phase {
    Idle,
    #[cfg(any(test,feature="ip-dma2d"))]
    Raster,
    ShiftOut,
    ShiftIn,
    Drain,
    Guard,
    Lost,
    Start,
    Address,
    #[cfg(any(test, feature = "ip-i2c10"))]
    TenHeader,
    #[cfg(any(test, feature = "ip-i2c10"))]
    TenLow,
    #[cfg(any(test, feature = "ip-i2c10"))]
    TenAck,
    Transmit,
    Transmitted,
    Receive,
    Stop,
}

pub struct Controller<'a, R> {
    pub(crate) io: R,
    host: Host,
    devices: &'a [Device],
    routes: &'a [Route],
    route: Option<&'a Route>,
    #[cfg(any(test, feature = "ip-burst"))]
    burst: burst::State<'a>,
    #[cfg(any(test, feature = "ip-events"))]
    events: events::State,
    #[cfg(any(test, feature = "ip-recover"))]
    recovery: recovery::Clear,
    phase: Phase,
    #[cfg(any(test,feature="ip-dma2d"))]
    surface_owner:Option<u16>,
    internal: bool,
    base: u32,
    mode: u32,
    address: u32,
    tx_len: usize,
    rx_len: usize,
    sent: usize,
    received: usize,
    // Both protocols permit in-place reuse. SPI clocks one byte at a time;
    // a repeated START follows the final transmit handshake on I2C.
    data: [u8; CAPACITY],
    #[cfg(any(test,feature="ip-frames"))]
    stream:frame::Stream,
}

impl<'a, R: FrameIo> Controller<'a, R> {
    pub const fn new(host: Host, io: R, devices: &'a [Device]) -> Self {
        Self {
            io,
            host,
            devices,
            routes: &[],
            route: None,
            #[cfg(any(test, feature = "ip-burst"))]
            burst: burst::State::empty(),
            #[cfg(any(test, feature = "ip-events"))]
            events: events::State::Off,
            #[cfg(any(test, feature = "ip-recover"))]
            recovery: recovery::Clear::new(),
            phase: Phase::Idle,
            #[cfg(any(test,feature="ip-dma2d"))]
            surface_owner:None,
            internal: false,
            base: 0,
            mode: 0,
            address: 0,
            tx_len: 0,
            rx_len: 0,
            sent: 0,
            received: 0,
            data: [0; CAPACITY],
            #[cfg(any(test,feature="ip-frames"))]
            stream:frame::Stream::EMPTY,
        }
    }

    pub const fn with_routes(mut self, routes: &'a [Route]) -> Self {
        self.routes = routes;
        self
    }
    /// Primary route indices stay stable for IRQ/DMA. The low byte of the
    /// SPI parameter counts optional targets and the high bytes point to a
    /// contiguous suffix of reviewed routes. No new RAM per controller.
    fn select_plan(&mut self, p: &'a Route, parameter: u32, cs: u32) -> Ss<&'a Route> {
        if parameter == 0 {
            return if cs == 0 {
                Ok(p)
            } else {
                Err(SsResult::Invalid)
            };
        }
        #[cfg(not(any(test, feature = "ip-multics")))]
        return Err(SsResult::Unsupported);
        #[cfg(any(test, feature = "ip-multics"))]
        {
            let count = parameter & 255;
            if count == 0 || count > 7 || cs > count {
                return Err(SsResult::Invalid);
            }
            let first = (parameter >> 8) as usize;
            let others = self
                .routes
                .get(first..first + count as usize)
                .ok_or(SsResult::State)?;
            let mut selected = p;
            // Always check every output latch before switching formats. An
            // application can supply a CS number but never an output address.
            for (n, r) in core::iter::once(p).chain(others.iter()).enumerate() {
                if r.hw != p.hw
                    || r.words[3] == 0
                    || !r.words[4].is_power_of_two()
                    || r.words[4] > 0x8000
                {
                    return Err(SsResult::State);
                }
                if self.io.read(r.words[3] - 4) & r.words[4] == 0 {
                    return Err(SsResult::Busy);
                }
                if cs as usize == n {
                    selected = r
                }
            }
            let spe = if p.hw.ip == Ip::Spi3 { 1 } else { 64 };
            if self.io.read(p.hw.base) & spe != 0 {
                return Err(SsResult::Busy);
            }
            // No transfer, DMA request or clock edge is started by spi_init.
            selected.spi_init(&mut self.io)?;
            Ok(selected)
        }
    }
    #[inline(always)]
    fn extended(&self)->bool{
        #[cfg(any(test,feature="ip-frames"))]
        return self.stream.active();
        #[cfg(not(any(test,feature="ip-frames")))]
        false
    }
    #[inline(always)]
    fn tx_byte(&mut self,index:usize)->u8{
        #[cfg(any(test,feature="ip-frames"))]
        if self.stream.active(){
            debug_assert!(index<self.tx_len && index<self.stream.window.capacity);
            return self.io.read_byte(self.stream.window.tx+index as u32)
        }
        self.data[index]
    }
    #[inline(always)]
    fn rx_byte(&mut self,index:usize,value:u8){
        #[cfg(any(test,feature="ip-frames"))]
        if self.stream.active(){
            debug_assert!(index<self.rx_len && index<self.stream.window.capacity);
            self.io.write_byte(self.stream.window.rx+index as u32,value);
            return
        }
        self.data[index]=value;
    }
    fn resolve(&mut self, op: Transfer, tx: usize, capacity:usize) -> Ss {
        if tx > capacity || op.receive > capacity || tx + op.receive == 0 && op.bus != Bus::Recover
        {
            return Err(SsResult::Invalid);
        }
        let d = self
            .devices
            .get(op.device as usize)
            .ok_or(SsResult::Invalid)?;
        let internal = self.host == Host::F407 && d.kind == Kind::Spi1 && d.mask == 3;
        if !d.enabled
            || (d.mask != 1 && !internal)
            || d.dma && !(cfg!(any(test, feature = "ip-burst")) && matches!(d.kind, Kind::Route(_)))
        {
            return Err(SsResult::Unsupported);
        }
        self.route = None;
        if let Kind::Route(i) = d.kind {
            let mut plan = self.routes.get(i as usize).ok_or(SsResult::State)?;
            match (op.bus, plan.hw.ip) {
                #[cfg(any(test, feature = "ip-scan"))]
                (Bus::Adc, _)
                    if plan.adc_channels().is_some_and(|m| {
                        tx == 0 && op.endpoint == 0 && op.receive == 2 * m.count_ones() as usize
                    }) && (plan.words[5] & 8 != 0) == d.dma => {}
                #[cfg(any(test, feature = "uart-events"))]
                (Bus::UartIrq, Ip::Uart1 | Ip::Uart2)
                    if !d.dma && plan.events() && op.endpoint == 0 => {}
                (Bus::Uart, Ip::Uart1 | Ip::Uart2)
                    if d.dma && selected::UART && op.endpoint == 0 => {}
                (Bus::Spi, Ip::Spi1 | Ip::Spi2 | Ip::Spi3) if selected::STEP_SPI => {
                    plan = self.select_plan(plan, d.parameter, op.endpoint)?;
                }
                #[cfg(any(test, feature = "ip-recover"))]
                (Bus::Recover, Ip::I2C1 | Ip::I2C2)
                    if selected::STEP_I2C
                        && plan.words[5] & (1 << 23) != 0
                        && tx + op.receive == 0
                        && op.endpoint == 0 => {}
                (Bus::I2c, Ip::I2C1 | Ip::I2C2)
                    if selected::STEP_I2C
                        && if plan.ten_bit() {
                            op.endpoint < 1024
                        } else {
                            (8..=119).contains(&op.endpoint)
                        } => {}
                _ => return Err(SsResult::Invalid),
            }
            #[cfg(any(test, feature = "ip-i2c-target"))]
            if plan.i2c_target() && (op.endpoint != (plan.words[4]&127) || op.bus != Bus::I2c || d.dma) {
                return Err(SsResult::Denied);
            }
            self.base = plan.hw.base;
            self.route = Some(plan);
            return Ok(());
        }
        if self.host == Host::Routed {
            return Err(SsResult::Unsupported);
        }
        self.internal = internal;
        self.mode = d.parameter;
        self.base = match (op.bus, d.kind) {
            (Bus::Spi, Kind::Spi1)
                if selected::STEP_SPI
                    && op.endpoint == 0
                    && tx == op.receive
                    && d.parameter <= 3 =>
            {
                SPI
            }
            (Bus::I2c, Kind::I2c1 | Kind::I2c2)
                if selected::STEP_I2C && (8..=119).contains(&op.endpoint) && d.parameter == 0 =>
            {
                if d.kind == Kind::I2c1 {
                    I2C1
                } else {
                    I2C2
                }
            }
            _ => return Err(SsResult::Invalid),
        };
        Ok(())
    }

    fn select(&mut self) -> Ss {
        let (bsrr, odr) = self.host.gpio();
        let status = self.io.read(SPI + 8);
        if status & SPI_BUSY != 0 || (!self.internal && self.io.read(odr) & CS == 0) {
            return Err(SsResult::Busy);
        }
        if status & (SPI_ERROR | SPI_RXNE) != 0 || self.io.read(SPI) & 0x44 != 0x44 {
            return Err(SsResult::Io);
        }
        if !self.internal {
            self.io.write(bsrr, CS << 16);
            self.io.fence();
        }
        self.phase = Phase::ShiftOut;
        Ok(())
    }

    fn deselect(&mut self) -> Ss {
        if self.internal {
            return Ok(());
        }
        let (bsrr, odr) = self.host.gpio();
        self.io.write(bsrr, CS);
        self.io.fence();
        if self.io.read(odr) & CS == 0 {
            return Err(SsResult::Io);
        }
        Ok(())
    }

    fn selected(&mut self) -> Ss {
        if !self.internal && self.io.read(self.host.gpio().1) & CS != 0 {
            return Err(SsResult::Io);
        }
        Ok(())
    }

    fn spi(&mut self) -> Ss {
        let sr = self.io.read(SPI + 8);
        if sr & SPI_ERROR != 0 {
            return Err(SsResult::Io);
        }
        match self.phase {
            Phase::ShiftOut if sr & SPI_TXE != 0 => {
                self.selected()?;
                self.io.write_byte(SPI + 12, self.data[self.sent]);
                self.sent += 1;
                self.phase = Phase::ShiftIn;
            }
            Phase::ShiftIn if sr & SPI_RXNE != 0 => {
                self.data[self.received] = self.io.read_byte(SPI + 12);
                self.received += 1;
                self.phase = if self.sent == self.tx_len {
                    Phase::Drain
                } else {
                    Phase::ShiftOut
                };
            }
            Phase::Drain if sr & (SPI_BUSY | SPI_TXE) == SPI_TXE => {
                self.selected()?;
                self.deselect()?;
                self.phase = Phase::Idle;
            }
            _ => {}
        }
        Ok(())
    }

    fn request_start(&mut self) {
        let ack = if self.sent == self.tx_len { ACK } else { 0 };
        self.io.update(self.base, POS | ACK, START | ack);
        self.phase = Phase::Start;
    }

    fn clear_address(&mut self) {
        // SR1 was sampled in this same masked call. Keep the matching SR2
        // read adjacent to the family-specific ACK/POS and STOP sequence.
        let r = self.base;
        if self.sent != self.tx_len {
            let _ = self.io.read(r + 0x18);
            self.phase = Phase::Transmit;
            return;
        }
        match self.rx_len {
            1 => {
                self.io.update(r, ACK, 0);
                let _ = self.io.read(r + 0x18);
                self.io.update(r, 0, STOP);
            }
            2 if self.host == Host::F103 => {
                self.io.update(r, 0, POS);
                let _ = self.io.read(r + 0x18);
                self.io.update(r, ACK, 0);
            }
            2 => {
                self.io.update(r, ACK, POS);
                let _ = self.io.read(r + 0x18);
            }
            _ => {
                let _ = self.io.read(r + 0x18);
            }
        }
        self.phase = Phase::Receive;
    }

    fn take(&mut self) {
        let byte=self.io.read(self.base+0x10) as u8;
        self.rx_byte(self.received,byte);
        self.received += 1;
    }

    fn receive(&mut self, sr: u32) {
        let remaining = self.rx_len - self.received;
        if remaining == 1 {
            if sr & RXNE != 0 {
                self.take();
                self.phase = Phase::Stop;
            }
            return;
        }
        // BTF holds the bus until DR is read. With three bytes left
        // withdraw ACK for the final byte before releasing that hold.
        if sr & BTF == 0 {
            return;
        }
        if remaining == 3 {
            self.io.update(self.base, ACK, 0);
        }
        if remaining == 2 {
            self.io.update(self.base, 0, STOP);
            self.take();
            self.phase = Phase::Stop;
        }
        self.take();
    }

    fn transmitted(&mut self) {
        if self.rx_len == 0 {
            self.io.update(self.base, 0, STOP);
            self.phase = Phase::Stop;
        } else {
            self.request_start();
        }
    }

    fn i2c(&mut self) -> Ss {
        let sr = self.io.read(self.base + 0x14);
        self.i2c_event(sr)
    }

    fn i2c_event(&mut self, sr: u32) -> Ss {
        let r = self.base;
        if sr & ERROR != 0 {
            return Err(SsResult::Io);
        }
        match self.phase {
            // On v1 a 10-bit read always starts with the two-byte write
            // address. A read after that exchange repeats only the header.
            #[cfg(any(test, feature = "ip-i2c10"))]
            Phase::TenHeader if sr & SB != 0 => {
                self.io.write(r + 0x10, 0xf0 | ((self.address >> 7) & 6));
                self.phase = Phase::TenLow;
            }
            #[cfg(any(test, feature = "ip-i2c10"))]
            Phase::TenLow if sr & 8 != 0 => {
                self.io.write(r + 0x10, self.address & 255);
                self.phase = Phase::TenAck;
            }
            #[cfg(any(test, feature = "ip-i2c10"))]
            Phase::TenAck if sr & ADDR != 0 => {
                let _ = self.io.read(r + 0x18);
                if self.tx_len == 0 {
                    self.request_start()
                } else {
                    self.phase = Phase::Transmit
                }
            }
            Phase::Start if sr & SB != 0 => {
                let header = if cfg!(any(test, feature = "ip-i2c10"))
                    && self.route.is_some_and(Route::ten_bit)
                {
                    0xf1 | ((self.address >> 7) & 6)
                } else {
                    self.address << 1 | u32::from(self.sent == self.tx_len)
                };
                self.io.write(r + 0x10, header);
                self.phase = Phase::Address;
            }
            Phase::Address if sr & ADDR != 0 => self.clear_address(),
            Phase::Transmit if sr & TXE != 0 => {
                let value=self.tx_byte(self.sent);
                self.io.write(r+0x10,u32::from(value));
                self.sent += 1;
                if self.sent == self.tx_len {
                    self.phase = Phase::Transmitted;
                }
            }
            Phase::Transmitted if sr & BTF != 0 => self.transmitted(),
            Phase::Receive => self.receive(sr),
            Phase::Stop
                if self.io.read(r + 0x18) & (BUSY | MASTER) == 0 && self.io.read(r) & STOP == 0 =>
            {
                if self.io.read(r + 0x14) & ERROR != 0 {
                    return Err(SsResult::Io);
                }
                self.io.update(r, ACK | POS, 0);
                self.phase = Phase::Idle;
            }
            _ => {}
        }
        Ok(())
    }

    fn reset(&mut self, bit: u32) -> Ss {
        let reset = self.host.reset(self.base == SPI);
        self.io.update(reset, 0, bit);
        let asserted = self.io.read(reset) & bit != 0;
        self.io.update(reset, bit, 0);
        self.io.fence();
        if !asserted || self.io.read(reset) & bit != 0 {
            return Err(SsResult::Fault);
        }
        Ok(())
    }

    fn abort_i2c(&mut self) -> Ss {
        let r = self.base;
        if self.io.read(r + 0x18) & MASTER != 0 {
            self.io.update(r, 0, STOP);
            self.io.fence();
        }
        // Do not clock out an unknown slave while interrupts are masked.
        // Reset only this controller. External lines may still be busy.
        self.reset(if r == I2C1 { 1 << 21 } else { 1 << 22 })?;
        bus_v1::i2c_init(&mut self.io, r, self.host.mhz());
        if self.io.read(r) != 1 || self.io.read(r + 0x18) & MASTER != 0 {
            return Err(SsResult::Fault);
        }
        Ok(())
    }

    fn abort_spi(&mut self) -> Ss {
        let release = self.deselect();
        self.reset(1 << 12)?;
        bus_v1::spi_init(&mut self.io, SPI, self.mode);
        if self.io.read(SPI) & 0x44 != 0x44
            || self.io.read(SPI + 8) & (SPI_BUSY | SPI_RXNE | SPI_ERROR) != 0
        {
            return Err(SsResult::Fault);
        }
        release
    }
}

impl<R: FrameIo> Port for Controller<'_, R> {
    #[cfg(any(test,feature="ip-frames"))]
    fn framed(&self)->bool {self.stream.active()}
    #[cfg(any(test, feature = "ip-dma2d"))]
    fn forget_owner(&mut self, owner:u16) {
        if self.surface_owner==Some(owner){self.surface_owner=None;}
    }
    #[cfg(any(test, feature = "ip-burst"))]
    fn dma_for(&self, device: u16) -> bool {
        self.devices
            .get(device as usize)
            .is_some_and(|dev| dev.dma && matches!(dev.kind, Kind::Route(_)))
    }
    #[cfg(any(test, feature = "ip-burst",feature="uart-event-idle"))]
    fn idle_prefix(&self) -> bool {
        let Some(p) = self.route else {return false};
        if !matches!(p.hw.ip, Ip::Uart1 | Ip::Uart2) || p.words[5]&crate::native::IDLE==0 {
            return false
        }
        #[cfg(any(test,feature="ip-frames"))]
        if self.stream.draining() {return true}
        #[cfg(any(test,feature="uart-event-idle"))]
        if p.events() {
            return self.events==events::State::Ready
        }
        #[cfg(any(test,feature="ip-burst"))]
        return self.burst.active();
        #[cfg(not(any(test,feature="ip-burst")))]
        false
    }
    #[cfg(any(test, feature = "ip-i2c10"))]
    fn ten_bit(&self, device: u16) -> bool {
        let Some(Kind::Route(i)) = self.devices.get(device as usize).map(|d| d.kind) else {
            return false;
        };
        self.routes.get(i as usize).is_some_and(Route::ten_bit)
    }
    #[cfg(any(test, feature = "ip-scan"))]
    fn scan_channels(&self, device: u16) -> Option<u32> {
        let Kind::Route(i) = self.devices.get(device as usize)?.kind else {
            return None;
        };
        self.routes.get(i as usize)?.adc_channels()
    }
    fn armed(&self) -> bool {
        #[cfg(any(test, feature = "ip-recover"))]
        if self.recovery.active() {
            return true;
        }
        #[cfg(any(test, feature = "ip-events"))]
        if self.events != events::State::Off {
            return true;
        }
        // A chip-select readback failure can leave SPE enabled before
        // DMA or event mode is armed. Force the same checked abort path.
        self.phase != Phase::Idle
    }
    fn start(&mut self, op: Transfer, bytes: &[u8]) -> Ss {
        if self.phase != Phase::Idle || self.armed() || self.extended() {
            return Err(SsResult::Busy);
        }
        #[cfg(any(test,feature="ip-dma2d"))]
        if op.bus==Bus::Raster {
            return self.begin_raster(op,bytes);
        }
        self.resolve(op, bytes.len(),CAPACITY)?;
        self.tx_len = bytes.len();
        self.rx_len = op.receive;
        self.sent = 0;
        self.received = 0;
        self.address = op.endpoint;
        self.data[..bytes.len()].copy_from_slice(bytes);
        if let Some(plan) = self.route {
            #[cfg(any(test, feature = "ip-burst"))]
            if !matches!(op.bus, Bus::Adc | Bus::Recover) && self.dma_for(op.device) {
                return self.start_dma(plan, op);
            }
            #[cfg(any(test, feature = "ip-scan"))]
            if op.bus == Bus::Adc {
                return self.begin_scan(plan, op);
            }
            #[cfg(any(test, feature = "ip-recover"))]
            if op.bus == Bus::Recover {
                return self.clear_start(plan);
            }
            self.begin_routed(plan)?;
            #[cfg(any(test, feature = "ip-events"))]
            if plan.events() {
                return self.arm_events(plan);
            }
            return Ok(());
        }
        if selected::STEP_SPI && self.base == SPI {
            return self.select();
        }
        if !selected::STEP_I2C || !matches!(self.base, I2C1 | I2C2) {
            return Err(SsResult::State);
        }
        if self.io.read(self.base + 0x18) & (BUSY | MASTER) != 0
            || self.io.read(self.base) & (STOP | START | 1) != 1
        {
            return Err(SsResult::Busy);
        }
        self.request_start();
        Ok(())
    }

    #[cfg(any(test, feature = "ip-recover"))]
    fn step_at(&mut self, now: u32) -> Ss<Option<&[u8]>> {
        if self.recovery.active() {
            let p = self.route.ok_or(SsResult::State)?;
            return if self.clear_step(p, now)? {
                Ok(Some(&[]))
            } else {
                Ok(None)
            };
        }
        self.step()
    }
    fn step(&mut self) -> Ss<Option<&[u8]>> {
        if self.extended(){return Err(SsResult::Invalid)}
        #[cfg(any(test,feature="ip-dma2d"))]
        if self.phase==Phase::Raster {return self.poll_raster();}
        #[cfg(any(test, feature = "ip-events"))]
        if let Some(p) = self.route.filter(|p| p.events()) {
            return if self.event_poll(p)? {
                Ok(Some(&self.data[..self.received]))
            } else {
                Ok(None)
            };
        }
        #[cfg(any(test, feature = "ip-scan"))]
        if let Some(p) = self.route.filter(|p| p.adc_channels().is_some()) {
            return if self.step_scan(p)? {
                Ok(Some(&self.data[..self.received]))
            } else {
                Ok(None)
            };
        }
        #[cfg(any(test, feature = "ip-burst"))]
        if self.burst.active() {
            let plan = self.route.ok_or(SsResult::State)?;
            return if self.step_dma(plan)? {
                Ok(Some(&self.data[..self.received]))
            } else {
                Ok(None)
            };
        }
        if self.phase == Phase::Idle {
            return Err(SsResult::State);
        }
        if let Some(plan) = self.route {
            self.advance_routed(plan)?;
        } else if selected::STEP_SPI && self.base == SPI {
            self.spi()?;
        } else if selected::STEP_I2C && matches!(self.base, I2C1 | I2C2) {
            self.i2c()?;
        } else {
            return Err(SsResult::State);
        }
        if self.phase == Phase::Idle {
            Ok(Some(&self.data[..self.received]))
        } else {
            Ok(None)
        }
    }

    fn abort(&mut self) -> Ss {
        #[cfg(any(test,feature="ip-frames"))]
        if self.stream.active(){
            // No route has been armed while loading. Draining starts only
            // after release. Do not touch another channel on either path.
            if self.stream.running(){self.stop_transfer()?;}
            self.stream=frame::Stream::EMPTY;
            return Ok(())
        }
        self.stop_transfer()
    }
}

impl<R: FrameIo> Controller<'_,R>{
    fn stop_transfer(&mut self)->Ss{
        #[cfg(any(test,feature="ip-dma2d"))]
        if self.phase==Phase::Raster {return self.abort_raster();}
        #[cfg(any(test, feature = "ip-recover"))]
        if self.recovery.active() {
            return self.clear_finish(self.route.ok_or(SsResult::State)?);
        }
        #[cfg(any(test, feature = "ip-events"))]
        if self.events != events::State::Off {
            return self.cancel_event(self.route.ok_or(SsResult::State)?);
        }
        #[cfg(any(test, feature = "ip-scan"))]
        if let Some(p) = self.route.filter(|p| p.adc_channels().is_some()) {
            return self.abort_scan(p);
        }
        #[cfg(any(test, feature = "ip-burst"))]
        if self.burst.active() {
            return self.abort_dma(self.route.ok_or(SsResult::State)?);
        }
        if self.phase == Phase::Idle {
            return Ok(());
        }
        if let Some(plan) = self.route {
            self.abort_routed(plan)?;
        } else if selected::STEP_SPI && self.base == SPI {
            self.abort_spi()?;
        } else if selected::STEP_I2C && matches!(self.base, I2C1 | I2C2) {
            self.abort_i2c()?;
        } else {
            return Err(SsResult::State);
        }
        self.phase = Phase::Idle;
        Ok(())
    }
}

#[cfg(test)]
mod tests;

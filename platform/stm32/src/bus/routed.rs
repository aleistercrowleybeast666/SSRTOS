//! Version-specific event handling. No operation retains a caller pointer.
//! All control words are copied from audited, linked read-only tables.
use super::*;
use crate::silicon::layout::spi3 as v3reg;
#[cfg(any(test, feature = "ip-spi-target"))]
mod target;
#[cfg(any(test, feature = "ip-i2c-target"))]
mod target_i2c;
const V2_ERROR: u32 = 0x3f10; // NACK, BERR, ARLO, OVR, PECERR, TIMEOUT, ALERT
const V2_BUSY: u32 = 1 << 15;
const V2_STOP: u32 = 1 << 5;
const V2_START: u32 = 1 << 13;
const V2_LAST: u32 = 1 << 25;
const V3_ERROR: u32 = 0x3e0;
const V3_EOT: u32 = 1 << 3;
const V3_TXC: u32 = 1 << 12;
const V3_CSTART: u32 = 1 << 9;
const V3_HDDIR: u32 = 1 << 11;
const V3_SSM: u32 = 1 << 26;
const V3_SSI: u32 = 1 << 12;
const V3_CLEAR: u32 = 0xff8;
const HALF: u32 = 1 << 6;
const BITS: u32 = 63;

impl Route {
    pub(super) fn ten_bit(&self) -> bool {
        cfg!(any(test, feature = "ip-i2c10"))
            && matches!(self.hw.ip, Ip::I2C1 | Ip::I2C2)
            && self.words[5] & crate::native::I2C_TEN != 0
    }
    // Active-low master with software NSS. Both GPIO CS and a board with
    // no CS use SSM. The presence of a GPIO address cannot distinguish it.
    fn v3_select(&self) -> u32 {
        if self.words[2] & V3_SSM != 0 {
            V3_SSI
        } else {
            0
        }
    }
    pub(crate) fn spi_init(&self, io: &mut impl Registers) -> Ss {
        let b = self.hw.base;
        let [_, a, c, bsrr, mask, flags] = self.words;
        if !(4..=32).contains(&(flags & BITS)) || bsrr != 0 && !mask.is_power_of_two() {
            return Err(SsResult::Invalid);
        }
        self.reset(io)?;
        if self.hw.ip == Ip::Spi3 {
            io.write(b, self.v3_select());
            io.write(b + 8, a);
            io.write(b + 12, c);
            io.write(b + v3reg::IFCR, V3_CLEAR);
            if io.read(b + 8) != a
                || io.read(b + 12) != c
                || io.read(b) & (1 | V3_SSI) != self.v3_select()
            {
                return Err(SsResult::Fault);
            }
        } else {
            // Keep SPE clear outside a transaction to release hardware NSS.
            io.write(b + 4, c);
            io.write(b, a);
            if io.read(b) != a || io.read(b + 4) != c {
                return Err(SsResult::Fault);
            }
        }
        Ok(())
    }
    // words[5] carries the FMP bank, controller index and DNF setting.
    // Change only the peripheral-specific bit. A GPIO-wide override could
    // affect an unrelated alternate function on PB6..PB9.
    #[cfg(any(test, feature = "ip-fmp"))]
    fn fast_plus(&self, io: &mut impl Registers) -> Ss<u32> {
        use crate::silicon::{c031, g474, h743};
        let flags = self.words[5];
        let index = (flags >> 4) & 3;
        let depth = flags & 15;
        let configured = cfg!(any(test, feature = "ip-i2c-filter"))
            && self.words[4] & crate::native::I2C_FILTER != 0;
        let valid = if configured {
            depth == (self.words[4] >> 24) & 15
        } else {
            depth != 0 && depth == self.words[0] / 20_000_000 + 1
        };
        if !valid || self.words[2] > 1_000_000 {
            return Err(SsResult::Invalid);
        }
        let (gate, bit, config, shift) = match (flags >> 6) & 3 {
            1 if index < 2 => (c031::USART1.enable, 0, c031::SYSCFG, 20),
            2 => (g474::USART1.enable, 0, g474::SYSCFG + 4, 20),
            3 => (h743::I2C4.enable, 1, h743::SYSCFG + 4, 0),
            _ => return Err(SsResult::Unsupported),
        };
        crate::ip::clock(io, gate, bit);
        if io.read(gate) & (1 << bit) == 0 {
            return Err(SsResult::Fault);
        }
        let fmp = 1 << (index + shift);
        io.update(config, 0, fmp);
        io.fence();
        if io.read(config) & fmp == 0 {
            return Err(SsResult::Fault);
        }
        Ok((1 << 12) | (depth << 8))
    }
    pub(crate) fn i2c_init(&self, io: &mut impl Registers) -> Ss {
        let b = self.hw.base;
        let [_, a, c, d, ..] = self.words;
        self.reset(io)?;
        io.write(b, 0);
        if self.hw.ip == Ip::I2C2 {
            io.write(b + 16, a);
            io.write(b + 28, V2_ERROR | V2_STOP);
            if io.read(b + 16) != a {
                return Err(SsResult::Fault);
            }
        } else {
            io.write(b + 4, a);
            io.write(b + 28, c);
            io.write(b + 32, d);
            if io.read(b + 4) != a || io.read(b + 28) != c || io.read(b + 32) != d {
                return Err(SsResult::Fault);
            }
        }
        #[cfg(any(test, feature = "ip-fmp"))]
        let filter = if self.hw.ip == Ip::I2C2 && c > 400_000 {
            self.fast_plus(io)?
        } else {
            0
        };
        #[cfg(not(any(test, feature = "ip-fmp")))]
        let filter = 0;
        #[cfg(any(test, feature = "ip-i2c-filter"))]
        let filter = if self.words[4] & crate::native::I2C_FILTER != 0 {
            let value = (self.words[4] >> 24) & 31;
            if self.hw.ip == Ip::I2C1 {
                // The F401/F411 I2C_FLTR register is absent from other
                // v1 targets. Its presence is checked on the host.
                io.write(b + 36, value);
                if io.read(b + 36) & 31 != value {
                    return Err(SsResult::Fault);
                }
                0
            } else {
                value << 8
            }
        } else {
            filter
        };
        let explicit = cfg!(any(test, feature = "ip-i2c-filter"))
            && self.words[4] & crate::native::I2C_FILTER != 0
            && self.hw.ip == Ip::I2C2;
        if filter != 0 || explicit {
            // ANFOFF and DNF are writable only with PE clear.
            io.write(b, filter);
            if io.read(b) & 0x1f01 != filter {
                return Err(SsResult::Fault);
            }
        }
        #[cfg(any(test, feature = "ip-i2c-target"))]
        if self.i2c_target() {
            return self.park_i2c(io);
        }
        io.write(b, 1 | filter);
        let check = if cfg!(any(test, feature = "ip-i2c-filter")) && self.hw.ip == Ip::I2C2 {
            0x1f01
        } else {
            1 | filter
        };
        if io.read(b) & check != (1 | filter) {
            io.write(b, 0);
            return Err(SsResult::Fault);
        }
        Ok(())
    }
    pub(super) fn width(&self) -> usize {
        match self.words[5] & BITS {
            0..=8 => 1,
            9..=16 => 2,
            _ => 4,
        }
    }
}

impl<R: FrameIo> Controller<'_, R> {
    pub(super) fn begin_routed(&mut self, p: &Route) -> Ss {
        #[cfg(any(test, feature = "ip-i2c-target"))]
        if p.i2c_target() {
            return self.listen_i2c(p);
        }
        let b = self.base;
        match p.hw.ip {
            #[cfg(any(test, feature = "uart-events"))]
            Ip::Uart1 | Ip::Uart2 if p.events() => self.begin_serial(p),
            Ip::Spi1 | Ip::Spi2 | Ip::Spi3 if selected::STEP_SPI => self.start_spi(p),
            Ip::I2C1 if selected::STEP_I2C => {
                if self.io.read(b + 0x18) & (BUSY | MASTER) != 0
                    || self.io.read(b) & (STOP | START | 1) != 1
                {
                    return Err(SsResult::Busy);
                }
                self.request_start();
                #[cfg(any(test, feature = "ip-i2c10"))]
                if p.ten_bit() {
                    self.phase = Phase::TenHeader;
                }
                Ok(())
            }
            Ip::I2C2 if selected::STEP_I2C => {
                let status = self.io.read(b + 24);
                if status & (V2_BUSY | 4) != 0 || self.io.read(b) & 1 == 0 {
                    return Err(SsResult::Busy);
                }
                self.io.write(b + 28, V2_ERROR | V2_STOP);
                self.start_i2c2(self.tx_len == 0);
                Ok(())
            }
            _ => Err(SsResult::State),
        }
    }
    pub(super) fn advance_routed(&mut self, p: &Route) -> Ss {
        #[cfg(any(test, feature = "ip-i2c-target"))]
        if p.i2c_target() {
            return self.serve_i2c(p);
        }
        match p.hw.ip {
            #[cfg(any(test, feature = "uart-events"))]
            Ip::Uart1 | Ip::Uart2 if p.events() => self.shift_serial(p),
            Ip::Spi1 | Ip::Spi2 | Ip::Spi3 if selected::STEP_SPI => self.shift(p),
            Ip::I2C1 if selected::STEP_I2C => self.i2c(),
            Ip::I2C2 if selected::STEP_I2C => self.i2c2(),
            _ => Err(SsResult::State),
        }
    }

    pub(super) fn start_i2c2(&mut self, read: bool) {
        self.i2c2_segment(read,if read { self.rx_len } else {self.tx_len},V2_START)
    }
    fn i2c2_segment(&mut self,read:bool,remaining:usize,start:u32){
        #[cfg(any(test,feature="ip-frames"))]
        { self.stream.reload=remaining.saturating_sub(255); }
        let size=remaining.min(255);
        // NBYTES is eight bits. RELOAD pauses on TCR without issuing
        // STOP or changing direction. Only the final leg uses AUTOEND.
        let end=if remaining>255 {1<<24}else if read||self.rx_len==0 {V2_LAST}else{0};
        // SADD is unshifted for ADD10. HEAD10R is legal only on the
        // repeated read after a completed write to this same address.
        let address =
            if cfg!(any(test, feature = "ip-i2c10")) && self.route.is_some_and(Route::ten_bit) {
                self.address | (1 << 11) | (u32::from(read && self.tx_len != 0) << 12)
            } else {
                self.address << 1
            };
        self.io.write(
            self.base + 4,
            address | u32::from(read) << 10 | start | (size as u32) << 16 | end,
        );
        self.phase = if read {
            Phase::Receive
        } else {
            Phase::Transmit
        };
    }
    #[cfg(any(test,feature="ip-frames"))]
    pub(super) fn reload_i2c2(&mut self,status:u32,dma:bool)->Ss<bool>{
        let rem=self.stream.reload;
        if status & (1<<7)==0 {
            if rem!=0 && status&(V2_STOP|64)!=0 {return Err(SsResult::Io)}
            return Ok(false)
        }
        let (read,all,progress)=match self.phase{
            Phase::Transmit=>(false,self.tx_len,self.sent),
            Phase::Receive=>(true,self.rx_len,self.received),
            _=>return Err(SsResult::Io)
        };
        if status & (V2_STOP|64)!=0 || rem==0 || rem>=all || (!dma && progress!=all-rem) {
            return Err(SsResult::Io)
        }
        self.i2c2_segment(read,rem,0);
        Ok(true)
    }
    fn i2c2(&mut self) -> Ss {
        let b = self.base;
        let s = self.io.read(b + 24);
        if s & V2_ERROR != 0 {
            if s & (1 << 9) != 0 {
                self.phase = Phase::Lost;
            }
            self.io.write(b + 28, s & (V2_ERROR | V2_STOP));
            return Err(SsResult::Io);
        }
        if self.phase == Phase::Receive && s & 4 != 0 {
            let byte=self.io.read_byte(b+36);
            self.rx_byte(self.received,byte);
            self.received += 1;
            if self.received == self.rx_len {
                self.phase = Phase::Stop;
            }
            // A final RXNE can be sampled together with STOPF.
        }
        #[cfg(any(test,feature="ip-frames"))]
        if self.stream.active() && self.reload_i2c2(s,false)?{return Ok(())}
        if s & V2_STOP != 0 {
            if self.phase != Phase::Stop || self.received != self.rx_len || self.sent != self.tx_len
            {
                return Err(SsResult::Io);
            }
            self.io.write(b + 28, V2_STOP);
            self.io.write(b + 4, 0);
            self.phase = Phase::Idle;
        } else if self.phase == Phase::Transmit && s & 2 != 0 {
            let value=self.tx_byte(self.sent);
            self.io.write_byte(b+40,value);
            self.sent += 1;
            if self.sent == self.tx_len {
                self.phase = if self.rx_len == 0 {
                    Phase::Stop
                } else {
                    Phase::Transmitted
                };
            }
        } else if self.phase == Phase::Transmitted && s & 64 != 0 {
            self.start_i2c2(true);
        }
        Ok(())
    }

    fn frame(&mut self, offset: usize, width: usize) -> u32 {
        let mut bytes = [0; 4];
        #[cfg(any(test,feature="ip-frames"))]
        if self.stream.active(){
            for (i,v) in bytes[..width].iter_mut().enumerate(){*v=self.tx_byte(offset+i);}
            return u32::from_le_bytes(bytes)
        }
        bytes[..width].copy_from_slice(&self.data[offset..offset + width]);
        u32::from_le_bytes(bytes)
    }
    pub(super) fn start_spi(&mut self, p: &Route) -> Ss {
        let b = self.base;
        let [_, a, _, bsrr, mask, flags] = p.words;
        let width = p.width();
        let half = flags & HALF != 0;
        let v3 = p.hw.ip == Ip::Spi3;
        let count = self.tx_len.max(self.rx_len);
        if count == 0 || !count.is_multiple_of(width)
            || (!half && self.tx_len != self.rx_len)
            || (half && self.tx_len * self.rx_len != 0)
            || (self.tx_len == 0 && !v3)
        {
            return Err(SsResult::Invalid);
        }
        let bits = flags & BITS;
        if !self.extended() && bits < 32 && !(bits as usize).is_multiple_of(8 * width) {
            for offset in (0..self.tx_len).step_by(width) {
                if self.frame(offset, width) >> bits != 0 {
                    return Err(SsResult::Invalid);
                }
            }
        }
        #[cfg(any(test, feature = "ip-spi-target"))]
        if p.spi_target() {
            return self.listen_spi(p, count / width);
        }
        if bsrr != 0 && self.io.read(bsrr - 4) & mask == 0 {
            return Err(SsResult::Busy);
        }
        if v3 {
            if self.io.read(b) & 1 != 0 || self.io.read(b + v3reg::SR) & (V3_ERROR | 1) != 0 {
                return Err(SsResult::Busy);
            }
            self.io.write(b + v3reg::IFCR, V3_CLEAR);
            self.io.write(b + 4, (count / width) as u32);
            let direction = if half && self.tx_len != 0 {
                V3_HDDIR
            } else {
                0
            };
            // HDDIR and TSIZE are static at CSTART. A zero or stale TSIZE
            // could turn a bounded single-wire receive into free running SCK.
            if half {
                self.io.write(b, direction | p.v3_select());
                self.io.fence();
                if self.io.read(b) & (V3_HDDIR | 1) != direction
                    || self.io.read(b + 4) != (count / width) as u32
                {
                    return Err(SsResult::Fault);
                }
            }
            self.io.write(b, 1 | direction | p.v3_select());
        } else {
            if self.io.read(b) != a || self.io.read(b + 8) & (SPI_ERROR | SPI_RXNE | SPI_BUSY) != 0
            {
                return Err(SsResult::Busy);
            }
            self.io.write(b, a | 64);
        }
        if bsrr != 0 {
            self.io.write(bsrr, mask << 16);
            self.io.fence();
            if self.io.read(bsrr - 4) & mask != 0 {
                self.phase = Phase::Drain;
                return Err(SsResult::Io);
            }
        }
        if v3 {
            self.io.update(b, 0, V3_CSTART)
        }
        self.phase = if self.tx_len == 0 {
            Phase::ShiftIn
        } else {
            Phase::ShiftOut
        };
        Ok(())
    }
    fn write_frame(&mut self, addr: u32, width: usize) {
        let value = self.frame(self.sent, width);
        match width {
            1 => self.io.write_byte(addr, value as u8),
            2 => self.io.write_half(addr, value as u16),
            _ => self.io.write(addr, value),
        }
        self.sent += width;
    }
    fn read_frame(&mut self, addr: u32, p: &Route) {
        let width = p.width();
        let value = match width {
            1 => u32::from(self.io.read_byte(addr)),
            2 => u32::from(self.io.read_half(addr)),
            _ => self.io.read(addr),
        };
        let bytes = (value & (u32::MAX >> (32 - (p.words[5] & BITS)))).to_le_bytes();
        #[cfg(any(test,feature="ip-frames"))]
        if self.stream.active(){
            for (i,&v) in bytes[..width].iter().enumerate(){self.rx_byte(self.received+i,v);}
            self.received+=width;
            return
        }
        self.data[self.received..self.received + width].copy_from_slice(&bytes[..width]);
        self.received += width;
    }
    pub(super) fn shift(&mut self, p: &Route) -> Ss {
        #[cfg(any(test, feature = "ip-spi-target"))]
        if p.spi_target() {
            return self.shift_target(p);
        }
        let b = self.base;
        let v3 = p.hw.ip == Ip::Spi3;
        let sr = self.io.read(b + if v3 { v3reg::SR } else { 8 });
        if sr & if v3 { V3_ERROR } else { SPI_ERROR } != 0 {
            return Err(SsResult::Io);
        }
        if p.words[3] != 0 && self.io.read(p.words[3] - 4) & p.words[4] != 0 {
            return Err(SsResult::Io);
        }
        match self.phase {
            Phase::ShiftOut if sr & SPI_TXE != 0 => {
                self.write_frame(b + if v3 { v3reg::TXDR } else { 12 }, p.width());
                if self.rx_len != 0 {
                    self.phase = Phase::ShiftIn
                } else if self.sent == self.tx_len {
                    self.phase = Phase::Drain
                }
            }
            Phase::ShiftIn if sr & SPI_RXNE != 0 => {
                self.read_frame(b + if v3 { v3reg::RXDR } else { 12 }, p);
                if self.received == self.rx_len {
                    self.phase = Phase::Drain
                } else if self.tx_len != 0 {
                    self.phase = Phase::ShiftOut
                }
            }
            Phase::Drain if v3 && sr & (V3_EOT | V3_TXC) == V3_EOT | V3_TXC => {
                self.address = (p.words[5] >> 8) & 0xffff;
                self.phase = Phase::Guard;
            }
            Phase::Drain if !v3 && sr & (SPI_BUSY | SPI_TXE) == SPI_TXE => {
                if p.hw.ip == Ip::Spi2 && sr & (3 << 11) != 0 {
                    return Ok(());
                }
                self.io.write(b, p.words[1]);
                self.finish_spi(p)?;
            }
            Phase::Guard => {
                // ES0392 sections 2.22.2/6. Never run a long delay in an
                // exception. Each volatile peripheral sample consumes at
                // least a processor cycle; split the hold across calls.
                for _ in 0..self.address.min(8) {
                    let _ = self.io.read(b + v3reg::SR);
                }
                self.address = self.address.saturating_sub(8);
                if self.address == 0 {
                    self.io.write(b + v3reg::IFCR, V3_CLEAR);
                    self.io.write(b, p.v3_select());
                    self.finish_spi(p)?;
                }
            }
            _ => {}
        }
        Ok(())
    }
    fn release_spi(&mut self, p: &Route) -> Ss {
        let bsrr = p.words[3];
        if bsrr != 0 {
            self.io.write(bsrr, p.words[4]);
            self.io.fence();
            if self.io.read(bsrr - 4) & p.words[4] == 0 {
                return Err(SsResult::Io);
            }
        }
        Ok(())
    }
    fn finish_spi(&mut self, p: &Route) -> Ss {
        self.release_spi(p)?;
        let spe = if p.hw.ip == Ip::Spi3 { 1 } else { 64 };
        if self.io.read(self.base) & spe != 0 {
            return Err(SsResult::Io);
        }
        self.phase = Phase::Idle;
        Ok(())
    }
    pub(super) fn abort_routed(&mut self, p: &Route) -> Ss {
        #[cfg(any(test, feature = "ip-i2c-target"))]
        if p.i2c_target() {
            return p.i2c_init(&mut self.io);
        }
        let b = self.base;
        match p.hw.ip {
            #[cfg(any(test, feature = "uart-events"))]
            Ip::Uart1 | Ip::Uart2 if p.events() => p.init(&mut self.io),
            Ip::Spi1 | Ip::Spi2 | Ip::Spi3 if selected::STEP_SPI => {
                let cs = self.release_spi(p);
                p.spi_init(&mut self.io)?;
                let (offset, pending) = if p.hw.ip == Ip::Spi3 {
                    (v3reg::SR, V3_ERROR | 1)
                } else {
                    (8, SPI_ERROR | SPI_BUSY | 1)
                };
                if self.io.read(b + offset) & pending != 0 {
                    return Err(SsResult::Fault);
                }
                cs
            }
            Ip::I2C1 | Ip::I2C2 if selected::STEP_I2C => {
                let v2 = p.hw.ip == Ip::I2C2;
                let sr = self.io.read(b + 24);
                if v2 && self.phase != Phase::Lost && sr & V2_BUSY != 0 && sr & (1 << 9) == 0 {
                    self.io.write(b + 4, 1 << 14);
                } else if !v2 && self.phase != Phase::Lost && sr & MASTER != 0 {
                    self.io.update(b, 0, STOP);
                }
                self.io.fence();
                p.i2c_init(&mut self.io)?;
                if self.io.read(b + 24) & if v2 { V2_BUSY | 4 } else { BUSY | MASTER } != 0 {
                    return Err(SsResult::Busy);
                }
                Ok(())
            }
            _ => Err(SsResult::State),
        }
    }
}

//! Match application capabilities to the operations supported by this board.
//! Package requirements and explicit grants share the same endpoint rules.
use crate::{hardware::ResolvedDevice, DriverInterface, Permission, Right};

impl Permission {
    pub(super) fn validate_target(
        &self,
        d: &ResolvedDevice,
        flash: std::ops::Range<u32>,
        mpu: bool,
    ) -> Result<(), &'static str> {
        use DriverInterface::*;
        use Right::*;
        let (first, last) = (self.first, self.last);
        let has = |r| self.rights.contains(&r);
        let (read, write, dma) = (has(Read), has(Write), has(Dma));
        if !d.enabled {
            return Err("permissions require an active device (settings.init = 1)");
        }
        if first > last || self.rights.is_empty() {
            return Err("select at least one right and a nonempty inclusive range");
        }
        if self
            .rights
            .iter()
            .enumerate()
            .any(|(i, r)| self.rights[..i].contains(r))
        {
            return Err("do not grant the same right twice");
        }
        if crate::dac::instance(&self.device) && self.rights.iter().any(|r|*r!=Write) {
            return Err("synchronous DAC only accepts a write grant");
        }
        if crate::routing::uart(&self.device)&&d.route.as_ref().is_some_and(|r|r.words[5]&ss_stm32::native::LINE!=0)&&(!self.exclusive||self.rights.iter().any(|r|!matches!(r,Read|Write|Dma))){
            return Err("UART line modes need exclusive I/O and, for DMA, a DMA grant")
        }
        if write && !read && crate::routing::uart(&self.device) && d.route.as_ref().is_some_and(|r|
            r.words[3]&ss_stm32::native::HDSEL!=0 && r.words[1]&12==12) {
            return Err("bidirectional single_wire TX requires read so the owner can drain a pending byte. Select direction=1 for write only")
        }
        if self.device=="FLASH" && d.outputs!=0 && write {
            return if !mpu && self.exclusive && read && self.rights.len()==2 &&
                FlashProgramStart.supports(&self.device,d,first,last) {
                Ok(())
            }else{Err("internal flash data requires exclusive read and write over the exact declared area")}
        }
        if self.device=="DMA2D" {
            return if self.exclusive && read && write && dma && self.rights.len()==3 && first==0 && last==0 {
                Ok(())
            } else {Err("DMA2D requires exclusive read, write and DMA on endpoint 0")}
        }
        if self.device == "FMC" {
            return if !mpu && self.exclusive && (read||write) && self.rights.iter().all(|r|matches!(r,Read|Write))
                && first%4==0 && last%4==3 && last<d.parameter {
                Ok(())
            } else {
                Err("FMC requires an exclusive, word-aligned read or write range of SDRAM byte offsets in flat Standard")
            }
        }
        if crate::lptim::instance(&self.device) {
            return if self.exclusive && read && write && self.rights.len()==2 && first==0 && last==0 && d.route.is_some() {
                Ok(())
            } else {Err("LPTIM requires exclusive read and write on endpoint 0")}
        }
        if self.device == "USB" {
            return if self.exclusive && read && write && self.rights.len()==2 && first==0 && last==0 {
                Ok(())
            } else {
                Err("USB control and packets require exclusive read + write on endpoint 0 (entire device)")
            }
        }
        if self.device=="RTC"{
            return if first==0 && last==0 && self.rights.iter().all(|r|matches!(r,Read|Write))
                && (!write|| self.exclusive&&d.parameter>>31==1){
                Ok(())
            }else{Err("RTC supports read on endpoint 0, setting requires allow_set and exclusive write")}
        }
        if crate::watchdog::device(&self.device){
            return if first==0&&last==0&&self.rights.iter().all(|r|matches!(r,Read|Write))&&
                (!write|| self.exclusive&&d.parameter&ss_stm32::watchdog::APPLICATION!=0){
                Ok(())
            }else{Err("watchdog status is read-only on 0. Only a manual Standard watchdog accepts an exclusive write grant")}
        }
        if matches!(self.device.as_str(), "SDIO" | "SDMMC1" | "SDMMC2" | "QUADSPI") && d.parameter != 0 {
            return if self.exclusive
                && read
                && !dma
                && self.rights.iter().all(|r| matches!(r, Read | Write))
                && (!write || d.parameter == 2)
                && (self.device != "QUADSPI" || last < 2048)
            {
                Ok(())
            } else {
                Err("exclusive media ranges need read, optional enabled write, no DMA, admin or reset. W25Q64 uses sectors 0..2047")
            };
        }
        if crate::routing::timer(&self.device)&&d.route.is_some()&&has(Configure){
            return Err("routed timer period and masks are static")
        }
        if crate::routing::i2c(&self.device) && d.route.as_ref().is_some_and(|r|r.words[4]&ss_stm32::native::I2C_TARGET!=0) {
            return if self.exclusive && self.rights.iter().all(|r|matches!(r,Read|Write))
                && I2cStart.supports(&self.device,d,first,last) {
                Ok(())
            }else{
                Err("I2C slave requires exclusive read and/or write on its own unshifted address only")
            }
        }
        if has(Manage) || has(Reset) || has(Configure) {
            if !self.exclusive || first != 0 || last != 0 {
                return Err("controller rights require an exclusive grant at endpoint 0");
            }
            // Administrative authority is checked separately. It never implies I/O.
            if !read && !write && !dma {
                return Ok(());
            }
        }
        let name = self.device.as_str();
        let supports = |op: DriverInterface| op.supports(name, d, first, last);
        let burst = d.dma && d.route.is_some();
        if burst && !(dma && self.exclusive && (read||write)) {
            return Err("routed DMA requires exclusive access with DMA and at least one I/O direction")
        }
        if dma && !burst && (!write || !supports(UartTransmitAsync)) {
            return Err(
                "DMA requires write access to a configured USART2 TX DMA channel at endpoint 0",
            );
        }
        let (ok, reason) = match name {
            n if n.starts_with("GPIO") => (
                (!read || supports(GpioRead)) && (!write || supports(GpioWrite)),
                "each GPIO pin must be assigned to this bank, with GPIO_Output for write",
            ),
            kind if crate::routing::uart(kind) && burst => (supports(UartDmaStart),"UART DMA uses endpoint 0"),
            kind if crate::routing::uart(kind) => (
                (!read||supports(UartReceiveTry)) && (!write||supports(UartSendTry)),
                "UART read and write use endpoint 0",
            ),
            n if crate::routing::spi(n) && burst && d.route.as_ref().is_some_and(|r|r.words[5]&64!=0) => (
                (read || write) && supports(SpiStart),
                "single-line SPI DMA needs a direction and a configured chip-select range",
            ),
            n if crate::routing::spi(n) => (
                read && write && (supports(SpiTransfer)||supports(SpiStart)||(d.mask==3 && last==0)),
                "SPI needs read and write for a configured chip-select range",
            ),
            n if crate::routing::i2c(n) => (
                supports(I2cRead)||supports(I2cStart),
                "use unshifted I2C addresses in 0x08..0x77 or 0..0x3ff with address_bits=10",
            ),
            n if crate::can::instance(n) && d.can.is_some() => (
                self.exclusive && crate::can::interval(first,last),
                "use one exclusive application and separate standard and extended ID ranges",
            ),
            "CAN1" | "FDCAN1" => (
                (!read || supports(CanReceiveTry)) && (!write || supports(CanSend)),
                "CAN IDs must be standard (0..0x7ff), FDCAN read requires the exact rx_id",
            ),
            n if crate::routing::timer(n)&&d.route.is_some()=>(
                self.exclusive && (!read||supports(TimerRead)||supports(TimerCaptureTry))&&(!write||supports(PwmWrite)),
                "timer endpoint 0 is the counter. Use separate capture read or PWM/compare write ranges on 1..4"
            ),
            "TIM1" | "TIM2" => (
                (!read || supports(TimerRead)) && (!write || supports(PwmWrite)),
                "grant timer read on 0 and configured PWM CH1 write on 1 in separate entries",
            ),
            n if crate::scan::adc(n)&&d.route.is_some()=>(
                read&&!write&&supports(AdcScanStart),
                "ADC scan requires selected single-ended channels"
            ),
            "ADC1" | "ADC3" => (
                read && !write && supports(AdcRead),
                "ADC grants require read access to selected pad channels or the enabled internal reference",
            ),
            n if crate::dac::instance(n) => (write && !read && supports(DacWrite) && (d.parameter==0||self.exclusive), "DAC is write-only on selected channels 1..2. reset_on_stop requires an exclusive owner"),
            "FLASH" => (
                !mpu && read && !write && flash.contains(&first) && flash.contains(&last) && supports(FlashRead),
                "FLASH needs whole aligned read-only words within configured Flash in a flat image",
            ),
            "QUADSPI" => (
                read && !write && supports(QspiIdentify),
                "QUADSPI identification is read-only on indices 0..64",
            ),
            "SDIO" | "SDMMC1" | "SDMMC2" => (
                read && write && supports(SdioCommand),
                "grant read and write together for one identification command (0, 8, 13, 41 or 55)",
            ),
            _ => return Err("device has no supported driver operations"),
        };
        ok.then_some(()).ok_or(reason)
    }
}

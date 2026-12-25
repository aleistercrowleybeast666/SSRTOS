//! Trusted MMIO adapter. All application requests pass the device table first.
use super::io::Io;
use super::*;
use ss_driver::{Manager, Operation, Request};
#[cfg(ss_adc_step)]
mod adc;
#[cfg(ss_can_tx)]
mod can;
#[cfg(any(ss_bus, ss_uart_rx))]
mod serial;
#[cfg(ss_iflash)]
mod iflash;
#[cfg(ss_lptim)]
mod lptim;
#[cfg(ss_rtc)]
mod rtc;
#[cfg(ss_usb)]
mod usb;
#[cfg(ss_fmc)]
mod sdram;
#[cfg(ss_hw_watchdog)]
pub(crate) mod watchdog;
#[cfg(ss_compact_stm32)]
use ss_stm32::compact::Compact as Board;
#[cfg(ss_f103)]
use ss_stm32::f103::F103 as Board;
#[cfg(ss_f407)]
use ss_stm32::f407::F407 as Board;
#[cfg(ss_g474)]
use ss_stm32::g474::G474 as Board;
#[cfg(ss_h743)]
use ss_stm32::h743::H743 as Board;
pub(super) fn backend() -> Board<'static, Io> {
    Board {
        io: Io,
        devices: &DEVICES,
    }
}
pub(super) fn init() -> Ss {
    let mut board = backend();
    #[cfg(all(ss_h743, not(ss_clock_plan)))]
    board.reset_tree()?;
    #[cfg(all(ss_h743, ss_clock_plan))]
    board.configured_tree(&CLOCK_CHECKS)?;
    #[cfg(ss_afio)]
    board.remap(AFIO_PLAN[0])?;
    for pin in PINS {
        #[cfg(ss_f103)]
        board.configure_bonded_pin(pin, BONDED_PADS)?;
        #[cfg(not(ss_f103))]
        board.configure_pin(pin)?;
    }
    #[cfg(ss_exti)]
    EXTI_MAP.init(&mut board.io,&EDGE_PLAN)?;
    #[cfg(ss_can_tx)]
    {
        #[cfg(all(any(ss_g474,ss_h743),not(ss_clock_plan)))]
        board.can_source()?;
        ss_stm32::can::Controller::<_,CAN_MODEL>::boot(&mut board.io,&CAN_PLAN)?;
    }
    for d in DEVICES {
        #[cfg(ss_rtc)]
        if d.kind==Kind::Rtc{if d.enabled{rtc::init()?} continue}
        #[cfg(ss_hw_watchdog)]
        if matches!(d.kind,Kind::Iwdg|Kind::Wwdg){continue}
        #[cfg(ss_routes)]
        if let Kind::Route(index)=d.kind {
            if d.enabled {
                let route=IP_ROUTES.get(index as usize).ok_or(SsResult::State)?;
                #[cfg(all(ss_h743,ss_bus,not(ss_clock_plan)))]
                board.serial_source(route.hw)?;
                route.initial_setup(&mut board.io,cfg!(ss_clock_plan))?;
            }
            continue
        }
        #[cfg(ss_can_tx)]
        if matches!(d.kind,Kind::Can1|Kind::Fdcan1) && d.enabled {
            continue
        }
        #[cfg(ss_dma2d)]
        if d.kind==Kind::Dma2d {
            if d.enabled {ss_stm32::bus::raster::initialize(&mut board.io)?;}
            continue
        }
        #[cfg(ss_fmc)]
        if d.kind==Kind::Fmc {
            if d.enabled {ss_stm32::sdram::fmc::start(&mut board.io,&FMC_PLAN)?;}
            continue
        }
        board.init(d)?;
        #[cfg(all(ss_usb,any(ss_g474,ss_c071)))]
        if d.enabled && d.kind == Kind::Usb { ss_stm32::usb::prepare(&mut board.io)?; }
    }
    Ok(())
}

#[cfg(ss_dma)]
#[repr(C, align(32))]
struct Staging([u8; 64]);
#[cfg(ss_dma)]
#[used]
#[link_section = ".bss.ss_dma_staging"]
#[export_name = "ss_dma_staging"]
static DMA_BUFFER: SingleCore<Staging> = SingleCore(UnsafeCell::new(Staging([0; 64])));

#[cfg(all(any(ss_sd_read, ss_card), ss_f407))]
const SD_HOST: ss_stm32::sd::Host = ss_stm32::sd::Host::F407;
#[cfg(all(any(ss_sd_read, all(ss_card,not(ss_card_idma))), ss_h743,not(ss_sd_read_second)))]
const SD_HOST: ss_stm32::sd::Host = ss_stm32::sd::Host::H743;
#[cfg(ss_sd_read_second)]
const SD_HOST: ss_stm32::sd::Host = ss_stm32::sd::Host::H743Second;

#[cfg(all(ss_dma, ss_h743))]
type DmaLease = ss_arm::cache::Transfer;
#[cfg(all(ss_dma, not(ss_h743)))]
type DmaLease = ();

#[cfg(ss_dma)]
fn release_lease(_lease: DmaLease) {
    #[cfg(ss_h743)]
    _lease.complete(&mut Io);
}

pub(super) struct Devices {
    #[cfg(ss_lptim)]
    alarms: [ss_stm32::lptim::Alarm; LP_COUNT],
    #[cfg(ss_iflash)]
    iflash: ss_stm32::iflash::Session,
    #[cfg(ss_usb)]
    usb: usb::Active,
    #[cfg(ss_exti)]
    exti:ss_stm32::exti::Events,
    #[cfg(ss_can_tx)]
    can: [ss_driver::can::Engine<CAN_KEEP>; CAN_COUNT],
    #[cfg(ss_adc_step)]
    adc: ss_driver::adc::Sampler<THREAD_COUNT>,
    #[cfg(ss_bus)]
    buses: [serial::BusService; BUS_COUNT],
    #[cfg(ss_uart_ring)]
    rings:[ss_stm32::bus::burst::ring::Stream;RING_COUNT],
    #[cfg(ss_rx_irq)]
    rx: [ss_driver::uart::Receiver;RX_COUNT],
    #[cfg(any(ss_sd_read, ss_media))]
    storage: media::Ports,
    #[cfg(ss_rtc)]
    rtc:ss_stm32::rtc::Request,
    pub(super) manager: Manager<DEVICE_COUNT>,
    #[cfg(ss_dma)]
    tx: ss_driver::dma::Transmitter<DmaLease, THREAD_COUNT>,
}
impl Devices {
    pub(super) const fn new() -> Self {
        Self {
            manager: Manager::new(),
            #[cfg(ss_lptim)]
            alarms:[const{ss_stm32::lptim::Alarm::new()};LP_COUNT],
            #[cfg(ss_iflash)]
            iflash:ss_stm32::iflash::Session::new(),
            #[cfg(ss_usb)]
            usb: usb::session(),
            #[cfg(ss_rtc)]
            rtc:ss_stm32::rtc::Request::new(),
            #[cfg(ss_exti)]
            exti:ss_stm32::exti::Events::new(),
            #[cfg(ss_can_tx)]
            can:[const{ss_driver::can::Engine::new()};CAN_COUNT],
            #[cfg(ss_adc_step)]
            adc: ss_driver::adc::Sampler::new(ADC_TIMEOUT_TICKS),
            #[cfg(ss_bus)]
            buses: [const { serial::service() }; BUS_COUNT],
            #[cfg(ss_uart_ring)]
            rings:[const{ss_stm32::bus::burst::ring::Stream::new()};RING_COUNT],
            #[cfg(ss_rx_irq)]
            rx:[const{ss_driver::uart::Receiver::new()};RX_COUNT],
            #[cfg(any(ss_sd_read, ss_media))]
            storage: media::Ports::new(),
            #[cfg(ss_dma)]
            tx: ss_driver::dma::Transmitter::new(),
        }
    }
}
impl Runtime {
    pub(super) fn driver_call(&mut self, frame: usize, op: u32, a: u32, b: u32) -> Ss<u32> {
        let device = u16::try_from(a).map_err(|_| SsResult::Invalid)?;
        // Constant dispatch removes the unneeded synchronous backend from
        // storage-only images, including O0. The leaf rejects other opcodes.
        #[cfg(any(ss_sd_read, ss_media))]
        if cfg!(ss_media_only) {
            return self.storage_call(frame, op, device, b, read(frame + 8), read(frame + 12));
        }
        #[cfg(ss_lptim)]
        if matches!(op,185..=188){return self.lptim_call(frame,op,device,b)}
        #[cfg(ss_iflash)]
        if matches!(op,180..=184){return self.iflash_call(frame,op,device,b)}
        #[cfg(ss_fmc)]
        if op==179 { return self.sdram_window(frame,device,b) }
        #[cfg(ss_usb)]
        if matches!(op,176..=178){return self.usb_call(frame,op,device,b)}
        #[cfg(ss_rtc)]
        if matches!(op,169..=171){return self.rtc_call(frame,op,device,b)}
        #[cfg(ss_hw_watchdog)]
        if matches!(op,167|168){return self.watchdog_call(frame,op,device,b)}
        #[cfg(ss_adc_step)]
        if op == 91 && device == ADC_DEVICE {
            return self.adc_read(frame, b);
        }
        #[cfg(ss_bus)]
        if (150..=153).contains(&op) || cfg!(ss_frame)&&(191..=193).contains(&op) || cfg!(ss_dma2d)&&op==190 || cfg!(ss_uart_events)&&op==189 || cfg!(ss_uart_burst)&&op==164 || cfg!(ss_adc_scan)&&op==165 || cfg!(ss_bus_recover)&&op==166 {
            return self.bus_call(frame, op, device, b);
        }
        #[cfg(ss_uart_ring)]
        if matches!(op,83|154)&&RING_IDS.contains(&device){
            return self.read_ring(frame,op,b,device)
        }
        #[cfg(ss_rx_irq)]
        if matches!(op, 83 | 154) && RX_IDS.contains(&device) {
            return self.receive_uart(frame, op, b,device);
        }
        #[cfg(ss_uart_rx)]
        if op == 154 {
            return Err(SsResult::Unsupported);
        }
        let caller = u16::from(THREADS[self.actual].app);
        let c = read(frame + 8);
        let d = read(frame + 12);
        #[cfg(ss_line)]
        if op==175 || (cfg!(ss_lin)&&matches!(op,173|174)){
            let operation=if op==174{Operation::UartRx}else{Operation::UartTx};
            self.driver.manager.check_transfer(&GRANTS,caller,Request{device,op:operation,endpoint:0,value:0})?;
            let Some(Device{kind:Kind::Route(idx),enabled:true,..})=DEVICES.get(device as usize) else{
                return Err(SsResult::Unsupported);
            };
            let route=IP_ROUTES.get(*idx as usize).ok_or(SsResult::State)?;
            match op{
                #[cfg(ss_lin)]
                173=>route.lin_send_break(&mut Io)?,
                #[cfg(ss_lin)]
                174=>route.lin_take_break(&mut Io)?,
                175=>route.tx_complete(&mut Io)?,
                _=>return Err(SsResult::Unsupported)
            }
            return Ok(0)
        }
        #[cfg(ss_dac_pair)]
        if op==172{
            for (endpoint,value) in [(1,b),(2,c)]{
                self.driver.manager.check_transfer(&GRANTS,caller,Request{device,op:Operation::Dac,endpoint,value})?;
            }
            let Some(Device{kind:Kind::Route(idx),enabled:true,..})=DEVICES.get(device as usize) else{
                return Err(SsResult::Invalid);
            };
            let route=IP_ROUTES.get(*idx as usize).ok_or(SsResult::State)?;
            route.dac_pair(&mut Io,b,c)?;
            return Ok(0)
        }
        #[cfg(ss_can_tx)]
        if (156..=161).contains(&op) || (can::index(device).is_some() && matches!(op,88|89|98|99)) {
            return self.can_call(frame,op,device,b,c,d);
        }
        #[cfg(ss_timer_control)]
        if (122..=125).contains(&op) {
            use ss_driver::TimerCommand;
            let command = match op {
                122 => TimerCommand::Configure(b),
                123 if b <= 1 => TimerCommand::Run(b != 0),
                124 => TimerCommand::Reset,
                125 => {
                    self.output_word(self.actual, frame, c as usize)?;
                    TimerCommand::Query(b)
                }
                _ => return Err(SsResult::Invalid),
            };
            self.driver
                .manager
                .check_timer(&GRANTS, caller, device, command)?;
            #[cfg(ss_wave)]
            let result=match DEVICES.get(device as usize).ok_or(SsResult::Invalid)?.kind{
                Kind::Route(idx)=>IP_ROUTES.get(idx as usize).ok_or(SsResult::State)?.timer_command(&mut Io,command)?,
                #[cfg(not(ss_compact_stm32))]
                _=>backend().timer_command(device,command)?,
                #[cfg(ss_compact_stm32)]
                _=>return Err(SsResult::Invalid),
            };
            #[cfg(all(not(ss_wave), not(ss_compact_stm32)))]
            let result = backend().timer_command(device, command)?;
            #[cfg(all(not(ss_wave), ss_compact_stm32))]
            compile_error!("compact timer calls require an IP route");
            if op == 125 {
                write(c as usize, result);
            }
            return Ok(0);
        }
        use Operation::*;
        let (operation, endpoint, value, out) = match op {
            #[cfg(ss_exti)]
            162=>{
                self.output_word(self.actual,frame,c as usize)?;
                let req=Request{device,op:PinRead,endpoint:b,value:0};
                self.driver.manager.check_transfer(&GRANTS,caller,req)?;
                let sample=self.driver.exti.take(&mut Io,EXTI_MAP,&EDGE_PLAN,caller,device,b)?;
                write(c as usize,sample);
                return Ok(0)
            }
            80 => (PinRead, b, 0, Some(c)),
            81 => (PinWrite, b, c, None),
            82 => (UartTx, 0, b, None),
            83 => (UartRx, 0, 0, Some(b)),
            84 => (SpiByte, b, c, Some(d)),
            85 => (SpiWord, b, c, Some(d)),
            86 => (I2cRead, b, c, Some(d)),
            87 if c <= 255 && d <= 255 => (I2cWrite, b, c | (d << 8), None),
            88 => (CanSend, b, c, None),
            89 => (CanReceive, b, 0, Some(c)),
            90 => (Pwm, b, c, None),
            91 => (Adc, b, 0, Some(c)),
            92 => (Dac, b, c, None),
            93 => (Timer, 0, 0, Some(b)),
            #[cfg(ss_capture)]
            163 if (1..=4).contains(&b) && matches!(DEVICES.get(device as usize),Some(Device{kind:Kind::Route(_),enabled:true,..}))=>(Timer,b,0,Some(c)),
            94 => (FlashRead, b, 0, Some(c)),
            #[cfg(ss_qspi)]
            120 => (QspiIdentify, b, 0, Some(c)),
            95 => (SdCommand, b, c, Some(d)),
            #[cfg(any(ss_sd_read, ss_media))]
            126 | 155 => return self.storage_call(frame, op, device, b, c, d),
            #[cfg(ss_dma)]
            96 => return self.transmit(frame, device, b as usize, c, d),
            #[cfg(ss_dma)]
            97 => {
                return Ok(self
                    .driver
                    .tx
                    .take(&GRANTS, caller, self.actual as u8, device)?
                    as u32)
            }
            #[cfg(all(ss_fdcan,not(ss_can_tx)))]
            98 | 99 => return self.fdcan_call(op, device, b, c as usize, d),
            _ => return Err(SsResult::Invalid),
        };
        if let Some(ptr) = out {
            self.output_word(self.actual, frame, ptr as usize)?;
        }
        let request = Request {
            device,
            op: operation,
            endpoint,
            value,
        };
        #[cfg(ss_bus)]
        if (84..=87).contains(&op) && BUS_IDS.contains(&device) {
            // The legacy byte/word path polls while PRIMASK is set. A
            // stepped controller must never silently fall back to it.
            ss_driver::authorize(&GRANTS, caller, request)?;
            return Err(SsResult::Unsupported);
        }
        #[cfg(ss_routes)]
        if let Some(Device{kind:Kind::Route(idx),enabled:true,..})=DEVICES.get(device as usize){
            let route=IP_ROUTES.get(*idx as usize).ok_or(SsResult::State)?;
            if DEVICES[device as usize].dma {
                ss_driver::authorize(&GRANTS,caller,request)?;
                #[cfg(not(ss_uart_split))]
                return Err(SsResult::Unsupported);
                #[cfg(ss_uart_split)]
                {
                    if !route.cpu_direction(operation){return Err(SsResult::Unsupported)}
                    self.driver.manager.check_uart_peer(&GRANTS,caller,request)?;
                }
            }else{
                self.driver.manager.check_transfer(&GRANTS,caller,request)?;
            }
            let value=route.transfer(&mut Io,request)?;
            if let Some(ptr)=out{write(ptr as usize,value);}
            return Ok(0)
        }
        let result = self
            .driver
            .manager
            .execute(&mut backend(), &GRANTS, caller, request)?;
        if let Some(ptr) = out {
            write(ptr as usize, result);
        }
        Ok(0)
    }
}

#[cfg(any(ss_dma, ss_sd_read, ss_media, ss_bus, ss_uart_rx, ss_adc_step, ss_lptim, ss_iflash, ss_usb, ss_rtc, ss_can_tx, ss_exti, ss_own_can, ss_own_tim, ss_own_dac, ss_line))]
impl Runtime {
    pub(super) fn transfers_pending(&self, owner: u8, thread: Option<u8>) -> bool {
        let id = u16::from(owner);
        #[cfg(ss_lptim)]
        if self.driver.alarms.iter().any(|a|a.pending(id,thread)){return true}
        #[cfg(ss_iflash)]
        if self.driver.iflash.pending(id,thread){return true}
        #[cfg(ss_usb)]
        if self.driver.usb.pending(id,thread){return true}
        #[cfg(ss_rtc)]
        if self.driver.rtc.pending(id,thread){return true}
        #[cfg(ss_can_tx)]
        if self.driver.can.iter().zip(CAN_PLAN.iter()).any(|(engine,plan)|
            can::owns(id,plan[0] as u16) && engine.pending(thread)){return true;}
        #[cfg(ss_adc_step)]
        if self.driver.adc.pending(id, thread) {
            return true;
        }
        #[cfg(any(ss_sd_read, ss_media))]
        if self.driver.storage.pending(id, thread) {
            return true;
        }
        #[cfg(ss_bus)]
        if self.driver.buses.iter().any(|s| s.pending(id, thread)) {
            return true;
        }
        #[cfg(ss_uart_ring)]
        if thread.is_none()&&self.driver.ring_pending(owner){return true}
        #[cfg(ss_rx_irq)]
        if thread.is_none() && self.driver.rx_pending(owner) {
            return true;
        }
        self.driver.manager.busy(id, thread)
    }

    pub(super) fn cancel_transfers(&mut self, owner: u8, thread: Option<u8>) -> Ss {
        // Attempt every independent stop even if an earlier route is
        // quarantined. Preserve the first error and forbid memory reuse.
        #[cfg(ss_adc_step)]
        self.driver.adc.revoke(owner.into(), thread);
        #[allow(unused_mut)]
        let mut result: Ss = Ok(());
        #[cfg(ss_lptim)]
        {result=result.and(self.revoke_lptim(owner.into(),thread));}
        #[cfg(ss_iflash)]
        {result=result.and(self.revoke_iflash(owner.into(),thread));}
        #[cfg(ss_usb)]
        {result=result.and(self.driver.usb.revoke(&mut Io,owner.into(),thread));}
        #[cfg(ss_rtc)]
        {result=result.and(self.revoke_rtc(owner.into(),thread));}
        #[cfg(ss_can_tx)]
        for (engine,plan) in self.driver.can.iter_mut().zip(CAN_PLAN.iter()) {
            if can::owns(owner.into(),plan[0] as u16) {
                // Attempt every owned port even if a previous revoke failed.
                result=result.and(can::controller(&mut Io,plan)
                    .and_then(|mut port|engine.revoke(&mut port,thread)));
            }
        }
        #[cfg(any(ss_sd_read, ss_media))]
        {
            result = result.and(self.driver.storage.cancel(&mut self.driver.manager, owner.into(), thread));
        }
        #[cfg(ss_dma)]
        {
            result = result.and(self.driver.tx.cancel(
                &mut self.driver.manager,
                u16::from(owner),
                thread,
                || backend().dma_stop(),
                release_lease,
            ));
            if self.dma_pending(owner, thread) {
                result = result.and(Err(SsResult::Busy));
            }
        }
        #[cfg(ss_bus)]
        for service in &mut self.driver.buses {
            result = result.and(service.revoke(&mut self.driver.manager, owner.into(), thread));
        }
        #[cfg(ss_exti)]
        if thread.is_none(){result=result.and(self.driver.exti.stop(&mut Io,EXTI_MAP,&EDGE_PLAN,owner));}
        #[cfg(ss_uart_ring)]
        if thread.is_none(){result=result.and(self.driver.stop_ring(owner));}
        #[cfg(ss_rx_irq)]
        if thread.is_none() {
            result = result.and(self.driver.stop_rx(owner));
        }
        #[cfg(any(ss_own_can, ss_own_tim, ss_own_dac, ss_line))]
        if thread.is_none() {
            result = result.and(retire_controllers(owner));
        }
        result?;
        if self.transfers_pending(owner, thread) {
            return Err(SsResult::Busy);
        }
        Ok(())
    }
}

#[cfg(any(ss_sd_read, ss_media))]
mod media;

#[cfg(ss_sd_read)]
impl Runtime {
    fn sd_read(&mut self, frame: usize, device: u16, lba: u32, ptr: usize) -> Ss<u32> {
        let id = self.actual;
        let context = &self.saved[id];
        if ptr < frame + 32 || ptr < context.user_sp || !context.contains(ptr, 512) {
            return Err(SsResult::Denied);
        }
        let dev = DEVICES.get(device as usize).ok_or(SsResult::Invalid)?;
        if !dev.enabled || dev.parameter != 1 || !matches!(dev.kind, Kind::Sdio | Kind::Sdmmc1 | Kind::Sdmmc2)
            || matches!(dev.kind, Kind::Sdmmc2)!=cfg!(ss_sd_read_second) {
            return Err(SsResult::Unsupported);
        }
        let read = ss_driver::sector::Read {
            owner: u16::from(THREADS[id].app),
            thread: id as u8,
            device,
            lba,
        };
        self.driver.storage.legacy.read(
            &mut self.driver.manager,
            &GRANTS,
            read,
            self.core.now(),
            |block| {
                // SAFETY: the entire live output range is above the exception
                // frame in this thread's stack. The service owns disjoint kernel
                // storage and invokes this closure synchronously on success only.
                unsafe {
                    core::ptr::copy_nonoverlapping(block.as_ptr(), ptr as *mut u8, block.len());
                }
            },
        )?;
        Ok(0)
    }
}

#[cfg(all(ss_fdcan,not(ss_can_tx)))]
impl Runtime {
    fn fdcan_call(&self, op: u32, device: u16, sid: u32, ptr: usize, len: u32) -> Ss<u32> {
        let receive = op == 99;
        if sid > 0x7ff || (!receive && len > 64) {
            return Err(SsResult::Invalid);
        }
        let caller = self.actual;
        let context = &self.saved[caller];
        let req = Request {
            device,
            op: if receive {
                Operation::CanReceive
            } else {
                Operation::CanSend
            },
            endpoint: sid,
            value: 0,
        };
        self.driver
            .manager
            .check_transfer(&GRANTS, u16::from(THREADS[caller].app), req)?;
        let dev = &DEVICES[device as usize];
        if !dev.enabled || dev.kind != Kind::Fdcan1 {
            return Err(SsResult::Unsupported);
        }
        let size = if receive { 68 } else { len as usize };
        if (receive && ptr & 3 != 0)
            || (size != 0 && (ptr < context.user_sp || !context.contains(ptr, size)))
        {
            return Err(SsResult::Denied);
        }
        // The user PSP and the whole byte range are checked above. No
        // pointers cross into the peripheral backend or survive this SVC.
        let mut payload = [0u8; 64];
        if receive {
            let count = backend().fd_receive(sid, &mut payload)?;
            unsafe {
                core::ptr::copy_nonoverlapping(payload.as_ptr(), (ptr + 4) as *mut u8, 64);
            }
            write(ptr, count as u32);
        } else {
            if size != 0 {
                unsafe {
                    core::ptr::copy_nonoverlapping(ptr as *const u8, payload.as_mut_ptr(), size);
                }
            }
            backend().fd_send(sid, &payload[..size])?;
        }
        Ok(0)
    }
}

#[cfg(ss_dma)]
impl Runtime {
    fn transmit(
        &mut self,
        frame: usize,
        device: u16,
        ptr: usize,
        len: u32,
        timeout: u32,
    ) -> Ss<u32> {
        let id = self.actual;
        let app = THREADS[id].app;
        let context = &self.saved[id];
        if !(1..=64).contains(&len)
            || ptr < frame + 32
            || ptr < context.user_sp
            || !context.contains(ptr, len as usize)
        {
            return Err(SsResult::Denied);
        }
        let dev = DEVICES.get(device as usize).ok_or(SsResult::Invalid)?;
        if !dev.dma || !dev.enabled || dev.kind != Kind::Usart2 {
            return Err(SsResult::Unsupported);
        }
        let send = ss_driver::dma::Send {
            owner: u16::from(app),
            device,
            thread: id as u8,
            bytes: len,
            timeout,
        };
        self.driver.tx.submit(
            &mut self.driver.manager,
            &GRANTS,
            send,
            self.core.now(),
            || backend().dma_idle(),
            || {
                // This closure runs synchronously, after both the device
                // ticket and the hardware idle check. No PSP pointer escapes.
                let staging = DMA_BUFFER.0.get().cast::<u8>();
                unsafe { core::ptr::copy_nonoverlapping(ptr as *const u8, staging, len as usize) };
                backend().dma_start(staging as u32, len)
            },
        )?;
        Ok(0)
    }

    pub(super) fn dma_pending(&self, owner: u8, thread: Option<u8>) -> bool {
        self.driver
            .tx
            .pending(&self.driver.manager, u16::from(owner), thread, || {
                backend().dma_idle()
            })
    }

    fn finish_dma(&mut self, token: ss_driver::Transaction, status: SsResult) -> Ss {
        self.driver.tx.complete(
            &mut self.driver.manager,
            token,
            status,
            || backend().dma_stop(),
            release_lease,
        )?;
        if let Ok(slot) = self.note(token.thread as usize) {
            self.notes[slot].send(&mut self.core, token.thread, 1 << 31)?;
            schedule();
        }
        Ok(())
    }
    pub(super) fn dma_tick(&mut self) {
        if let Some(t) = self.driver.tx.active() {
            if self.driver.manager.expired(t, self.core.now()) == Ok(true)
                && self.finish_dma(t, SsResult::Timeout).is_err()
            {
                fatal(0x802);
            }
        }
    }
}
#[cfg(any(ss_dma, ss_rx_irq,ss_exti,ss_bus_irq,ss_lptim))]
#[no_mangle]
extern "C" fn ss_platform_irq(irq: u32) {
    // PRIMASK serializes this snapshot with SVC/PendSV cancellation.
    let rt = unsafe { &mut *RUNTIME.0.get() };
    #[cfg(ss_dma)]
    if irq == Board::<Io>::DMA_IRQ {
        // A bare NVIC pending bit without peripheral status cannot complete TX.
        let ticket = rt.driver.tx.active();
        if let (Some(token), Some(result)) = (ticket, backend().dma_irq()) {
            if rt
                .finish_dma(token, result.err().unwrap_or(SsResult::Ok))
                .is_err()
            {
                fatal(0x803);
            }
        }
        return;
    }
    #[cfg(ss_lptim)]
    match rt.lptim_irq(irq){
        Ok(true)=>return,
        Ok(false)=>{},
        Err(_)=>fatal(0x310+irq),
    }
    #[cfg(ss_bus_irq)]
    for &[dev,index,ev,err] in &BUS_VECTORS {
        if irq==ev as u32 || irq==err as u32 {
            let now=rt.core.now();
            let service=&mut rt.driver.buses[index as usize];
            service.on_event(&mut rt.driver.manager,now,dev as u16,irq);
            return
        }
    }
    #[cfg(ss_exti)]
    match rt.driver.exti.interrupt(&mut Io,EXTI_MAP,&EDGE_PLAN,irq){
        Ok(())=>return,
        Err(SsResult::Unsupported)=>{},
        Err(_)=>fatal(0x210+irq),
    }
    #[cfg(ss_rx_irq)]
    if rt.driver.rx_irq(irq).is_ok() {
        return;
    }
    fatal(0x200 + irq);
}

// Called once per owned controller at an application boundary. A pause or
// a single thread exit must not disturb another user's transfer.
#[cfg(any(ss_own_can, ss_own_tim, ss_own_dac, ss_line))]
fn retire_controllers(owner: u8) -> Ss {
    let mut board = backend();
    let mut result = Ok(());
    for (slot, d) in DEVICES.iter().enumerate() {
        let id = slot as u16;
        if !d.enabled || !ss_driver::exclusive_owner(&GRANTS, owner.into(), id) {
            continue;
        }
        let step = match d.kind {
            #[cfg(ss_wave)]
            Kind::Route(idx) if IP_ROUTES.get(idx as usize).is_some_and(|r|r.hw.ip==ss_stm32::silicon::Ip::Tim)=>{
                IP_ROUTES[idx as usize].timer_command(&mut board.io,ss_driver::TimerCommand::Reset).map(|_|())
            }
            #[cfg(ss_line)]
            Kind::Route(idx) if IP_ROUTES.get(idx as usize).is_some_and(|r|r.owns_line())=>{
                IP_ROUTES[idx as usize].stop_line(&mut board.io)
            }
            #[cfg(ss_own_dac)]
            Kind::Route(idx) if IP_ROUTES.get(idx as usize).is_some_and(|r|r.is_dac())=>{
                IP_ROUTES[idx as usize].dac_restore(&mut board.io)
            }
            #[cfg(all(ss_own_tim,not(ss_compact_stm32)))]
            Kind::Tim1 | Kind::Tim2 if d.mask == 1 && d.outputs == 0 => {
                reset_compare(&mut board, id, d.parameter)
            }
            #[cfg(ss_own_can)]
            Kind::Can1 | Kind::Fdcan1 if d.parameter & 1 == 0 => board.retire_loopback(id),
            _ => continue,
        };
        result = result.and(step);
    }
    result
}

#[cfg(all(ss_line,ss_lifecycle))]
pub(super) fn restore_lines(owner:u8)->Ss{
    for (slot,d) in DEVICES.iter().enumerate(){
        if let Kind::Route(idx)=d.kind{
            if d.enabled && ss_driver::exclusive_owner(&GRANTS,owner.into(),slot as u16){
                let route=IP_ROUTES.get(idx as usize).ok_or(SsResult::State)?;
                if route.owns_line(){route.init(&mut Io)?;}
            }
        }
    }
    Ok(())
}

#[cfg(all(ss_own_tim,not(ss_compact_stm32)))]
fn reset_compare(board: &mut Board<'_, Io>, id: u16, period: u32) -> Ss {
    use ss_driver::TimerCommand::{Query, Reset};
    board.timer_command(id, Reset)?;
    // Query also checks DIER, CCER and (on advanced timers) MOE. Do not
    // acknowledge the NVIC line: TIM1 shares its vector on some parts.
    for (field, value) in [period, 0, 0, 0, 0].into_iter().enumerate() {
        if board.timer_command(id, Query(field as u32))? != value {
            return Err(SsResult::State);
        }
    }
    Ok(())
}

//! Trusted MMIO adapter. All application requests pass the device table first.
use super::io::Io;
use super::*;
use ss_driver::{Manager, Operation, Request};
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
    #[cfg(ss_h743)]
    board.reset_tree()?;
    for pin in PINS {
        board.configure_pin(pin)?;
    }
    for d in DEVICES {
        board.init(d)?;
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

#[cfg(all(ss_sd_read, ss_f407))]
const SD_HOST: ss_stm32::sd::Host = ss_stm32::sd::Host::F407;
#[cfg(all(ss_sd_read, ss_h743))]
const SD_HOST: ss_stm32::sd::Host = ss_stm32::sd::Host::H743;

pub(super) struct Devices {
    #[cfg(ss_sd_read)]
    sd: ss_driver::sector::Service<ss_stm32::sd::Port<Io>, THREAD_COUNT>,
    pub(super) manager: Manager<DEVICE_COUNT>,
    #[cfg(ss_dma)]
    active: Option<ss_driver::Transaction>,
    #[cfg(all(ss_dma, ss_h743))]
    cache_lease: Option<ss_arm::cache::Transfer>,
    #[cfg(ss_dma)]
    completion: [Option<(ss_driver::Transaction, SsResult)>; THREAD_COUNT],
}
impl Devices {
    pub(super) const fn new() -> Self {
        Self {
            manager: Manager::new(),
            #[cfg(ss_sd_read)]
            sd: ss_driver::sector::Service::new(ss_stm32::sd::Port::new(SD_HOST, Io), SD_TICK_HZ),
            #[cfg(ss_dma)]
            active: None,
            #[cfg(all(ss_dma, ss_h743))]
            cache_lease: None,
            #[cfg(ss_dma)]
            completion: [None; THREAD_COUNT],
        }
    }
}
impl Runtime {
    pub(super) fn driver_call(&mut self, frame: usize, op: u32, a: u32, b: u32) -> Ss<u32> {
        let device = u16::try_from(a).map_err(|_| SsResult::Invalid)?;
        let caller = u16::from(THREADS[self.actual].app);
        let c = read(frame + 8);
        let d = read(frame + 12);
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
            self.driver.manager.check_timer(&GRANTS, caller, device, command)?;
            let result = backend().timer_command(device, command)?;
            if op == 125 {
                write(c as usize, result);
            }
            return Ok(0);
        }
        use Operation::*;
        let (operation, endpoint, value, out) = match op {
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
            94 => (FlashRead, b, 0, Some(c)),
            #[cfg(ss_qspi)]
            120 => (QspiIdentify, b, 0, Some(c)),
            95 => (SdCommand, b, c, Some(d)),
            #[cfg(ss_sd_read)]
            126 => return self.sd_read(frame, device, b, c as usize),
            #[cfg(ss_dma)]
            96 => return self.transmit(frame, device, b as usize, c, d),
            #[cfg(ss_dma)]
            97 => {
                let Some((token, status)) = self.driver.completion[self.actual] else {
                    return if self
                        .driver
                        .active
                        .is_some_and(|t| t.thread == self.actual as u8 && t.device == device)
                    {
                        Err(SsResult::Busy)
                    } else {
                        Err(SsResult::Empty)
                    };
                };
                if token.owner != caller
                    || token.thread != self.actual as u8
                    || token.device != device
                {
                    return Err(SsResult::Denied);
                }
                self.driver.completion[self.actual] = None;
                return Ok(status as u32);
            }
            #[cfg(ss_fdcan)]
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

#[cfg(any(ss_dma, ss_sd_read))]
impl Runtime {
    pub(super) fn cancel_transfers(&mut self, owner: u8, thread: Option<u8>) -> Ss {
        #[cfg(ss_sd_read)]
        self.driver.sd.cancel(&mut self.driver.manager, u16::from(owner), thread)?;
        #[cfg(ss_dma)]
        self.cancel_dma(owner, thread)?;
        if self.driver.manager.busy(u16::from(owner), thread) {
            return Err(SsResult::Busy);
        }
        Ok(())
    }
}

#[cfg(ss_sd_read)]
impl Runtime {
    pub(super) fn sd_tick(&mut self) {
        self.driver.sd.tick(&mut self.driver.manager, self.core.now());
    }

    fn sd_read(&mut self, frame: usize, device: u16, lba: u32, ptr: usize) -> Ss<u32> {
        let id = self.actual;
        let context = &self.saved[id];
        if ptr < frame + 32 || ptr < context.user_sp || !context.contains(ptr, 512) {
            return Err(SsResult::Denied);
        }
        let dev = DEVICES.get(device as usize).ok_or(SsResult::Invalid)?;
        if !dev.enabled || dev.parameter != 1 || !matches!(dev.kind, Kind::Sdio | Kind::Sdmmc1) {
            return Err(SsResult::Unsupported);
        }
        let read = ss_driver::sector::Read {
            owner: u16::from(THREADS[id].app),
            thread: id as u8,
            device,
            lba,
        };
        self.driver.sd.read(&mut self.driver.manager, &GRANTS, read, self.core.now(), |block| {
            // SAFETY: the entire live output range is above the exception
            // frame in this thread's stack. The service owns disjoint kernel
            // storage and invokes this closure synchronously on success only.
            unsafe {
                core::ptr::copy_nonoverlapping(block.as_ptr(), ptr as *mut u8, block.len());
            }
        })?;
        Ok(0)
    }
}

#[cfg(ss_fdcan)]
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
        if self.driver.active.is_some() || self.driver.completion[id].is_some() {
            return Err(SsResult::Busy);
        }
        let request = Request {
            device,
            op: Operation::UartDma,
            endpoint: 0,
            value: len,
        };
        let token = self.driver.manager.begin(
            &GRANTS,
            app as u16,
            id as u8,
            request,
            self.core.now(),
            timeout,
        )?;
        // After the copy no caller pointer survives. DMA sees only the trusted
        // buffer in main SRAM, never a PSP or application-owned DMA descriptor.
        let staging = DMA_BUFFER.0.get().cast::<u8>();
        unsafe {
            core::ptr::copy_nonoverlapping(ptr as *const u8, staging, len as usize);
        }
        match backend().dma_start(staging as u32, len) {
            #[cfg(ss_h743)]
            Ok(lease) => self.driver.cache_lease = Some(lease),
            #[cfg(not(ss_h743))]
            Ok(()) => (),
            Err(e) => {
                self.driver.manager.finish(token, e != SsResult::Busy)?;
                return Err(e);
            }
        }
        self.driver.active = Some(token);
        Ok(0)
    }
    fn finish_dma(&mut self, status: SsResult) -> Ss {
        let token = self.driver.active.ok_or(SsResult::State)?;
        let idle = backend().dma_stop().is_ok();
        self.driver.manager.finish(token, idle)?;
        #[cfg(ss_h743)]
        self.driver
            .cache_lease
            .take()
            .ok_or(SsResult::State)?
            .complete(&mut Io);
        self.driver.active = None;
        self.driver.completion[token.thread as usize] = Some((token, status));
        if let Ok(slot) = self.note(token.thread as usize) {
            self.notes[slot].send(&mut self.core, token.thread, 1 << 31)?;
            schedule();
        }
        Ok(())
    }
    pub(super) fn dma_tick(&mut self) {
        if let Some(t) = self.driver.active {
            if self.driver.manager.expired(t, self.core.now()) == Ok(true)
                && self.finish_dma(SsResult::Timeout).is_err()
            {
                fatal(0x802);
            }
        }
    }
    fn cancel_dma(&mut self, owner: u8, thread: Option<u8>) -> Ss {
        let relevant = |t: ss_driver::Transaction| {
            t.owner == owner as u16 && thread.is_none_or(|id| id == t.thread)
        };
        if self.driver.active.is_some_and(relevant) {
            self.finish_dma(SsResult::Cancelled)?;
        }
        for slot in &mut self.driver.completion {
            if slot.is_some_and(|(t, _)| relevant(t)) {
                *slot = None;
            }
        }
        Ok(())
    }
}
#[cfg(ss_dma)]
#[no_mangle]
extern "C" fn ss_platform_irq(irq: u32) {
    if irq != Board::<Io>::DMA_IRQ {
        fatal(0x200 + irq);
    }
    if let Some(result) = backend().dma_irq() {
        let rt = unsafe { &mut *RUNTIME.0.get() };
        if rt.driver.active.is_some()
            && rt.finish_dma(result.err().unwrap_or(SsResult::Ok)).is_err()
        {
            fatal(0x803);
        }
    }
}

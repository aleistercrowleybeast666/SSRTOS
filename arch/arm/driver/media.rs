//! Selected controllers only. No application pointer survives a media SVC.
use super::*;
#[cfg(ss_media)]
use ss_driver::media::{Call, Command, Hardware, Phase, Request as MediaRequest, Service};

pub(super) struct Ports {
    #[cfg(ss_sd_read)]
    pub(super) legacy: ss_driver::sector::Service<ss_stm32::sd::Port<Io>, THREAD_COUNT>,
    #[cfg(ss_card)]
    card: Service<ss_stm32::sd::Port<Io>, 512>,
    #[cfg(ss_nor)]
    nor: Service<ss_stm32::nor::Port<Io>, 32>,
}
impl Ports {
    pub(super) const fn new() -> Self {
        Self {
            #[cfg(ss_sd_read)]
            legacy: ss_driver::sector::Service::new(
                ss_stm32::sd::Port::new(SD_HOST, Io),
                SD_TICK_HZ,
            ),
            #[cfg(ss_card)]
            card: Service::new(ss_stm32::sd::Port::new(SD_HOST, Io), SD_TICK_HZ),
            #[cfg(ss_nor)]
            nor: Service::new(ss_stm32::nor::Port::new(Io), SD_TICK_HZ),
        }
    }
    pub(super) fn pending(&self, id: u16, thread: Option<u8>) -> bool {
        #[cfg(ss_sd_read)]
        if self.legacy.pending(id, thread) {
            return true;
        }
        #[cfg(ss_card)]
        if self.card.pending(id, thread) {
            return true;
        }
        #[cfg(ss_nor)]
        if self.nor.pending(id, thread) {
            return true;
        }
        false
    }
    pub(super) fn cancel(
        &mut self,
        m: &mut Manager<DEVICE_COUNT>,
        id: u16,
        thread: Option<u8>,
    ) -> Ss {
        let mut result = Ok(());
        #[cfg(ss_sd_read)]
        {
            result = result.and(self.legacy.cancel(m, id, thread));
        }
        #[cfg(ss_card)]
        {
            result = result.and(self.card.revoke(m, id, thread));
        }
        #[cfg(ss_nor)]
        {
            result = result.and(self.nor.revoke(m, id, thread));
        }
        result
    }
}

impl Runtime {
    pub(crate) fn storage_tick(&mut self) {
        let now = self.core.now();
        let ports = &mut self.driver.storage;
        let m = &mut self.driver.manager;
        #[cfg(ss_sd_read)]
        ports.legacy.tick(m, now);
        #[cfg(ss_card)]
        ports.card.tick(m, now);
        #[cfg(ss_nor)]
        ports.nor.tick(m, now);
    }
    pub(super) fn storage_call(
        &mut self,
        frame: usize,
        op: u32,
        device: u16,
        code: u32,
        addr: u32,
        _buf: u32,
    ) -> Ss<u32> {
        #[cfg(ss_sd_read)]
        if op == 126 {
            return self.sd_read(frame, device, code, addr as usize);
        }
        #[cfg(ss_media)]
        if op == 155 {
            let id = self.actual;
            let device_info = DEVICES.get(usize::from(device)).ok_or(SsResult::Invalid)?;
            if !device_info.enabled || device_info.dma || !matches!(device_info.parameter, 1 | 2) {
                return Err(SsResult::Unsupported);
            }
            let (request, phase) =
                MediaRequest::decode(u16::from(THREADS[id].app), id as u8, device, code, addr)?;
            let p = _buf as usize;
            let bytes = match device_info.kind {
                #[cfg(ss_card)]
                Kind::Sdio | Kind::Sdmmc1 => 512,
                #[cfg(ss_nor)]
                Kind::QuadSpi => 32,
                _ => return Err(SsResult::Unsupported),
            };
            let data = matches!(
                (phase, request.command),
                (Phase::Start, Command::Program) | (Phase::Poll, Command::Read)
            );
            if data {
                let ctx = &self.saved[id];
                if p < frame + 32 || p < ctx.user_sp || !ctx.contains(p, bytes) {
                    return Err(SsResult::Denied);
                }
            } else if p != 0 {
                return Err(SsResult::Invalid);
            }
            let io = IoCall {
                request,
                phase,
                now: self.core.now(),
                writable: device_info.parameter == 2,
                ptr: p,
            };
            let m = &mut self.driver.manager;
            match device_info.kind {
                #[cfg(ss_card)]
                Kind::Sdio | Kind::Sdmmc1 => io.run(&mut self.driver.storage.card, m)?,
                #[cfg(ss_nor)]
                Kind::QuadSpi => io.run(&mut self.driver.storage.nor, m)?,
                _ => return Err(SsResult::Unsupported),
            }
            return Ok(0);
        }
        Err(SsResult::Unsupported)
    }
}

#[cfg(ss_media)]
struct IoCall {
    request: MediaRequest,
    phase: Phase,
    now: u32,
    writable: bool,
    ptr: usize,
}
#[cfg(ss_media)]
impl IoCall {
    fn run<H: Hardware<N>, const N: usize>(
        self,
        service: &mut Service<H, N>,
        m: &mut Manager<DEVICE_COUNT>,
    ) -> Ss {
        let input = if self.phase == Phase::Start && self.request.command == Command::Program {
            // SAFETY: checked N bytes in the current live stack, above the frame.
            // Byte arrays need no extra alignment. This PIO call synchronously
            // copies the block before returning to the caller.
            Some(unsafe { &*(self.ptr as *const [u8; N]) })
        } else {
            None
        };
        let op = Call {
            request: self.request,
            phase: self.phase,
            now: self.now,
            writable: self.writable,
            input,
        };
        service.call(m, &GRANTS, op, |bytes| {
            // SAFETY: delivery occurs only after a successful read poll. The
            // complete destination was checked separately from kernel staging.
            unsafe {
                core::ptr::copy_nonoverlapping(bytes.as_ptr(), self.ptr as *mut u8, N);
            }
        })
    }
}

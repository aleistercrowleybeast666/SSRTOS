//! Selected controllers only. No application pointer survives a media SVC.
use super::*;
#[cfg(ss_media)]
use ss_driver::media::{Command, Hardware, Phase, RangeCall, Request as MediaRequest, Service};

#[cfg(any(ss_card_idma, ss_card2_idma))]
#[repr(C, align(32))]
struct Lines<const N: usize>([u8; N]);
#[cfg(ss_card_idma)]
#[used]
#[link_section = ".bss.ss_card_staging"]
#[export_name = "ss_card_staging"]
static LINES: SingleCore<Lines<CARD_BYTES>> = SingleCore(UnsafeCell::new(Lines([0; CARD_BYTES])));
#[cfg(ss_card_idma)]
struct Window;
#[cfg(ss_card_idma)]
impl ss_stm32::sd::Window for Window {
    fn base(&self) -> Option<u32> {
        Some(LINES.0.get() as u32)
    }
}
#[cfg(ss_card_idma)]
type Card = ss_stm32::sd::Card<Io, CARD_BYTES, Window>;
#[cfg(all(ss_card, not(ss_card_idma)))]
type Card = ss_stm32::sd::Card<Io, CARD_BYTES>;

#[cfg(ss_card2_idma)]
#[used]
#[link_section = ".bss.ss_card2_staging"]
#[export_name = "ss_card2_staging"]
static LINES2: SingleCore<Lines<CARD2_BYTES>> =
    SingleCore(UnsafeCell::new(Lines([0; CARD2_BYTES])));
#[cfg(ss_card2_idma)]
struct Window2;
#[cfg(ss_card2_idma)]
impl ss_stm32::sd::Window for Window2 {
    fn base(&self) -> Option<u32> {
        Some(LINES2.0.get() as u32)
    }
}
#[cfg(ss_card2_idma)]
type Card2 = ss_stm32::sd::Card<Io, CARD2_BYTES, Window2>;
#[cfg(all(ss_card2, not(ss_card2_idma)))]
type Card2 = ss_stm32::sd::Card<Io, CARD2_BYTES>;

pub(super) struct Ports {
    #[cfg(ss_sd_read)]
    pub(super) legacy: ss_driver::sector::Service<ss_stm32::sd::Port<Io>, THREAD_COUNT>,
    #[cfg(ss_card)]
    card: Service<Card, CARD_BYTES>,
    #[cfg(ss_card2)]
    card2: Service<Card2, CARD2_BYTES>,
    #[cfg(ss_nor)]
    nor: Service<ss_stm32::nor::Port<Io, { cfg!(ss_g474) }>, 32>,
}
#[cfg(ss_card)]
const CARD_POLICY: u16 = (CARD_BYTES / 512 - 1) as u16
    | ((cfg!(ss_card_idma) as u16) << 8)
    | ((cfg!(ss_card_wide) as u16) << 9);
#[cfg(ss_card2)]
const CARD2_POLICY: u16 = (CARD2_BYTES / 512 - 1) as u16
    | ((cfg!(ss_card2_idma) as u16) << 8)
    | ((cfg!(ss_card2_wide) as u16) << 9);

// Fail the build if the generated device table cannot reach the storage
// service. The runtime uses this exact policy for the caller's device.
#[cfg(any(ss_card, ss_card2))]
const _: () = {
    let mut n = 0;
    let mut found = 0;
    while n < DEVICE_COUNT {
        let d = &DEVICES[n];
        if d.enabled && d.parameter != 0 {
            match d.kind {
                #[cfg(ss_card)]
                Kind::Sdio | Kind::Sdmmc1 => {
                    assert!(
                        found & 1 == 0
                            && !d.dma
                            && matches!(d.parameter, 1 | 2)
                            && d.mask == CARD_POLICY
                    );
                    #[cfg(ss_card_idma)]
                    assert!(
                        matches!(d.kind, Kind::Sdmmc1)
                            && d.outputs == CARD_DATA_DIV
                            && CARD_DATA_DIV <= 1023
                    );
                    #[cfg(not(ss_card_idma))]
                    assert!(d.outputs == 0);
                    found |= 1;
                }
                #[cfg(ss_card2)]
                Kind::Sdmmc2 => {
                    assert!(
                        found & 2 == 0
                            && !d.dma
                            && matches!(d.parameter, 1 | 2)
                            && d.mask == CARD2_POLICY
                    );
                    #[cfg(ss_card2_idma)]
                    assert!(d.outputs == CARD2_DATA_DIV && CARD2_DATA_DIV <= 1023);
                    #[cfg(not(ss_card2_idma))]
                    assert!(d.outputs == 0);
                    found |= 2;
                }
                _ => {}
            }
        }
        n += 1;
    }
    assert!(found == (cfg!(ss_card) as u8 | ((cfg!(ss_card2) as u8) << 1)));
};

#[cfg(ss_card)]
const fn card_port() -> Card {
    #[cfg(ss_card_idma)]
    let card = Card::with_window(Io, Window);
    #[cfg(not(ss_card_idma))]
    let card = Card::new(SD_HOST, Io);
    #[cfg(ss_card_wide)]
    let card = card.four_bit();
    card
}
#[cfg(ss_card2)]
const fn card2_port() -> Card2 {
    #[cfg(ss_card2_idma)]
    let card = Card2::with_host_window(ss_stm32::sd::Host::H743Second, Io, Window2);
    #[cfg(not(ss_card2_idma))]
    let card = Card2::new(ss_stm32::sd::Host::H743Second, Io);
    #[cfg(ss_card2_wide)]
    let card = card.four_bit();
    card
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
            card: Service::new(card_port(), SD_TICK_HZ),
            #[cfg(ss_card2)]
            card2: Service::new(card2_port(), SD_TICK_HZ),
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
        #[cfg(ss_card2)]
        if self.card2.pending(id, thread) {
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
        #[cfg(ss_card2)]
        {
            result = result.and(self.card2.revoke(m, id, thread));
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
        #[cfg(ss_card2)]
        ports.card2.tick(m, now);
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
            let owner = u16::from(THREADS[id].app);
            let p = _buf as usize;
            let (request, phase, bytes) = match device_info.kind {
                #[cfg(ss_card)]
                Kind::Sdio | Kind::Sdmmc1 => {
                    if device_info.mask != CARD_POLICY {
                        return Err(SsResult::State);
                    }
                    MediaRequest::decode_card(owner, id as u8, device, code, addr, CARD_BYTES)?
                }
                #[cfg(ss_card2)]
                Kind::Sdmmc2 => {
                    if device_info.mask != CARD2_POLICY {
                        return Err(SsResult::State);
                    }
                    MediaRequest::decode_card(owner, id as u8, device, code, addr, CARD2_BYTES)?
                }
                #[cfg(ss_nor)]
                Kind::QuadSpi => {
                    let (r, phase) = MediaRequest::decode(owner, id as u8, device, code, addr)?;
                    (r, phase, 32)
                }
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
                bytes,
            };
            let m = &mut self.driver.manager;
            match device_info.kind {
                #[cfg(ss_card)]
                Kind::Sdio | Kind::Sdmmc1 => io.run(&mut self.driver.storage.card, m)?,
                #[cfg(ss_card2)]
                Kind::Sdmmc2 => io.run(&mut self.driver.storage.card2, m)?,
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
    bytes: usize,
}
#[cfg(ss_media)]
impl IoCall {
    fn run<H: Hardware<N>, const N: usize>(
        self,
        service: &mut Service<H, N>,
        m: &mut Manager<DEVICE_COUNT>,
    ) -> Ss {
        let input = if self.phase == Phase::Start && self.request.command == Command::Program {
            // SAFETY: the live stack above the frame was checked for this
            // exact byte count. The port copies input before returning.
            Some(unsafe { core::slice::from_raw_parts(self.ptr as *const u8, self.bytes) })
        } else {
            None
        };
        let op = RangeCall {
            bytes: self.bytes,
            request: self.request,
            phase: self.phase,
            now: self.now,
            writable: self.writable,
            input,
        };
        service.call_range(m, &GRANTS, op, |bytes| {
            // SAFETY: delivery occurs only after a successful read poll. The
            // complete destination was checked separately from kernel staging.
            unsafe {
                core::ptr::copy_nonoverlapping(bytes.as_ptr(), self.ptr as *mut u8, bytes.len());
            }
        })
    }
}

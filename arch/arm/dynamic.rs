//! Optional Standard SVCs. All executable entries are selected from a
//! builder-emitted table, never from an application-provided instruction address.
use super::*;
use ss_dynamic::{Domain, Object, Quota, Slots, Span};

#[derive(Clone, Copy)]
pub(super) struct Limits {
    pub bank: Span,
    pub allocations: Quota,
    pub objects: Quota,
    pub threads: Quota,
    pub entries: Quota,
}
impl Limits {
    #[allow(dead_code)]
    pub const EMPTY: Self = Self {
        bank: Span {
            offset: 0,
            bytes: 0,
        },
        allocations: Quota { first: 0, count: 0 },
        objects: Quota { first: 0, count: 0 },
        threads: Quota { first: 0, count: 0 },
        entries: Quota { first: 0, count: 0 },
    };
}
#[repr(align(8))]
struct Heap([u8; HEAP_BYTES]);
static HEAP: SingleCore<Heap> = SingleCore(UnsafeCell::new(Heap([0; HEAP_BYTES])));
const _: () = assert!(core::mem::size_of::<Slots<Object, 1>>() <= 96);
const _: () = assert!(core::mem::size_of::<Slots<Span, 1>>() <= 24);

pub(super) struct Resources {
    heap: Slots<Span, ALLOCATIONS>,
    objects: Slots<Object, DYN_OBJECTS>,
    threads: Slots<(), DYN_THREADS>,
}
impl Resources {
    pub(super) const fn new() -> Self {
        Self {
            heap: Slots::new(Domain::Heap),
            objects: Slots::new(Domain::Object),
            threads: Slots::new(Domain::Thread),
        }
    }
    #[cfg(ss_lifecycle)]
    pub(super) fn reset(&mut self, owner: u8) {
        self.heap.reclaim(owner);
        self.threads.reclaim(owner);
        self.objects.reclaim(owner);
        clear(LIMITS[owner as usize].bank);
    }
    pub(super) fn on_exit(&mut self, id: usize, owner: u8) -> Ss {
        self.objects.abandon(id as u8);
        if id >= STATIC_COUNT {
            self.threads.discard(owner, id - STATIC_COUNT)?;
        }
        Ok(())
    }
}
fn clear(span: Span) -> usize {
    // Offsets come only from Slots::reserve within generated, disjoint banks.
    unsafe {
        let base = core::ptr::addr_of_mut!((*HEAP.0.get()).0)
            .cast::<u8>()
            .add(span.offset as usize);
        core::ptr::write_bytes(base, 0, span.bytes as usize);
        base as usize
    }
}
impl Runtime {
    pub(super) fn dynamic_call(&mut self, frame: usize, op: u32, a: u32, b: u32) -> Ss<u32> {
        let id = self.actual;
        let app = THREADS[id].app;
        let limit = LIMITS[app as usize];
        let c = read(frame + 8);
        let d = read(frame + 12);
        match op {
            32 => {
                self.output_word(id, frame, b as usize)?;
                self.output_word(
                    id,
                    frame,
                    b.checked_add(4).ok_or(SsResult::Denied)? as usize,
                )?;
                let (ticket, span) =
                    self.dynamic
                        .heap
                        .reserve(app, limit.allocations, limit.bank, a)?;
                let address = clear(span);
                write(b as usize, ticket);
                write(b as usize + 4, address as u32);
            }
            33 => {
                clear(self.dynamic.heap.free(app, a)?);
            }
            34 => {
                self.output_word(id, frame, c as usize)?;
                if b >= 32 || a as usize >= limit.entries.count {
                    return Err(SsResult::Invalid);
                }
                let entry = DYN_ENTRIES[limit.entries.first + a as usize];
                let ticket = self.dynamic.threads.allocate(app, limit.threads, ())?;
                let thread = STATIC_COUNT + (ticket & 255) as usize;
                if let Err(e) = self.core.start(thread as u8, app, b as u8, b as u8) {
                    self.dynamic.threads.free(app, ticket)?;
                    return Err(e);
                }
                let base = self.saved[thread].low;
                self.saved[thread].init(base, THREADS[thread].stack_bytes, entry);
                #[cfg(ss_time)]
                self.time.schedule.activate(thread)?;
                write(c as usize, ticket);
                schedule();
            }
            35 => {
                self.dynamic.threads.get(app, a)?;
                let thread = STATIC_COUNT + (a & 255) as usize;
                if thread == id {
                    return Err(SsResult::Busy);
                }
                #[cfg(any(ss_dma, ss_sd_read, ss_media, ss_bus, ss_uart_rx, ss_adc_step, ss_lptim, ss_iflash, ss_usb, ss_rtc, ss_can_tx))]
                self.cancel_transfers(app, Some(thread as u8))?;
                #[cfg(ss_mutex)]
                self.ipc.abandon(&mut self.core, thread as u8)?;
                #[cfg(ss_pool)]
                self.ipc.revoke_blocks(app, thread as u8)?;
                self.dynamic.on_exit(thread, app)?;
                #[cfg(ss_time)]
                self.time.schedule.deactivate(thread)?;
                self.core.remove(thread as u8)?;
                schedule();
            }
            36 => {
                self.output_word(id, frame, c as usize)?;
                let ticket =
                    self.dynamic
                        .objects
                        .allocate(app, limit.objects, Object::create(a, b)?)?;
                write(c as usize, ticket);
            }
            37 => self.dynamic.objects.destroy(app, a)?,
            38 => {
                self.output_word(id, frame, d as usize)?;
                let value =
                    self.dynamic
                        .objects
                        .get(app, a)?
                        .apply(id as u8, b, c, self.core.now())?;
                write(d as usize, value);
            }
            _ => return Err(SsResult::Unsupported),
        }
        Ok(0)
    }
}

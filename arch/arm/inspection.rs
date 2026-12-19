//! Standard-only SSD1. One explicit SVC from the Shell owner publishes a
//! bounded read-only record. No extra work runs on ticks or on context switches.
use super::*;

const HEAD: usize = 16;
const SLOTS: usize = 8;
const WORDS: usize = HEAD + APP_COUNT * 4 + THREAD_COUNT * 16 + SLOTS * 10 + 1;

#[link_section = ".bss.ss_debug_snapshot"]
#[used]
#[export_name = "ss_arch_debug_snapshot"]
static PUBLICATION: SingleCore<[u32; WORDS]> = SingleCore(UnsafeCell::new([0; WORDS]));

impl Runtime {
    pub(super) fn publish_inspection(&self) -> Ss<u32> {
        if THREADS[self.actual].app != CONSOLE {
            return Err(SsResult::Denied);
        }
        // A reader must sample the generation separately on both sides of
        // its bulk read. Any early exit leaves an odd, unusable generation.
        let base = PUBLICATION.0.get() as usize;
        let store = |i: usize, v: u32| {
            assert!(i < WORDS);
            write(base + i * 4, v)
        };
        let generation = (read(base) & !1).wrapping_add(2).max(2);
        store(0, generation - 1);
        barriers();
        let clock = self.snapshot(4, 0)?;
        let header = [
            0x3144_5353,
            WORDS as u32,
            APP_COUNT as u32,
            THREAD_COUNT as u32,
            CONSOLE as u32,
            self.actual as u32,
            self.core.now(),
            clock[0],
            clock[1],
            clock[2],
            clock[3],
            cfg!(ss_time) as u32,
            cfg!(ss_simulation) as u32,
            TICK_CYCLES,
            0,
        ];
        for (i, value) in header.into_iter().enumerate() {
            store(i + 1, value);
        }
        let mut cursor = HEAD;
        let mut append = |row: &[u32]| {
            for word in row {
                store(cursor, *word);
                cursor += 1;
            }
        };
        for i in 0..APP_COUNT {
            append(&self.snapshot(0, i)?[..4]);
        }
        for i in 0..THREAD_COUNT {
            append(&self.snapshot(1, i)?);
            append(&self.snapshot(2, i)?);
        }
        // Apply the same supervision check as ss_kernel_fault_read. Always
        // clear an invisible slot, including after the ring wraps.
        let mut allowed = 0;
        for age in 0..SLOTS {
            let mut row = [0; 10];
            if let Ok(f) = self.faults.get(age) {
                if f.app == u32::from(CONSOLE) || CONTROL[CONSOLE as usize] & (1 << f.app) != 0 {
                    row = [
                        f.kind,
                        f.app,
                        f.thread,
                        f.generation,
                        f.tick,
                        f.pc,
                        f.sp,
                        f.status,
                        f.address,
                        f.exception_return,
                    ];
                    allowed |= 1 << age;
                }
            }
            append(&row);
        }
        store(15, allowed);
        store(WORDS - 1, generation);
        barriers();
        store(0, generation);
        Ok(0)
    }
}

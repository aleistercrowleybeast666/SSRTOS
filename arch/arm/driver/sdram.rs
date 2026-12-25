//! A checked Standard address lease. All accesses to the external memory
//! itself happen in the application, outside the syscall critical section.
use super::*;
use ss_stm32::sdram::fmc;

impl Runtime {
    pub(super) fn sdram_window(&self, frame: usize, id: u16, bits: u32) -> Ss<u32> {
        let d = DEVICES.get(id as usize).ok_or(SsResult::Invalid)?;
        if !d.enabled || d.kind != Kind::Fmc || d.parameter != FMC_PLAN[1] {
            return Err(SsResult::Unsupported);
        }
        if !matches!(bits, 1..=3) {
            return Err(SsResult::Invalid);
        }
        let ptr = read(frame + 8) as usize;
        self.output_word(self.actual, frame, ptr)?;
        if !self.saved[self.actual].contains(ptr, 8) {
            return Err(SsResult::Denied);
        }
        let offset = read(ptr);
        let (base, last) = fmc::window(FMC_PLAN[0], d.parameter, offset, read(ptr + 4))?;
        let app = u16::from(THREADS[self.actual].app);
        if !GRANTS
            .iter()
            .any(|g| g.exclusive && g.check(app, id, bits as u8, offset, last).is_ok())
        {
            return Err(SsResult::Denied);
        }
        fmc::healthy(&mut Io)?;
        write(ptr, base);
        Ok(0)
    }
}

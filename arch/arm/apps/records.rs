//! Handler-only fixed record ABI. No application address survives the SVC.
//! Both spans are validated before the first read or change to any route.
use super::*;

impl Runtime {
    #[inline(never)]
    pub(crate) fn record_call(&mut self, frame: usize, op: u32, a: u32, addr: usize) -> Ss<u32> {
        let port = u16::try_from(a).map_err(|_| SsResult::Invalid)?;
        let size = read(frame + 8) as usize;
        let out = read(frame + 12);
        let words = if op == 140 { 3 } else { 5 };
        if !(1..=RECORD_MAX_WIDTH).contains(&size) {
            return Err(SsResult::Invalid);
        }
        self.check_words(frame, out, words)?;
        let out = out as usize;
        let ctx = &self.saved[self.actual];
        if addr < ctx.user_sp
            || !ctx.contains(addr, size)
            || (addr < out + 4 * words as usize && out < addr + size)
        {
            return Err(SsResult::Denied);
        }
        let app = THREADS[self.actual].app;
        let now = self.apps.time;
        let mut scratch = [0u8; RECORD_MAX_WIDTH];
        let data = &mut scratch[..size];
        if op == 140 {
            // SAFETY: checked PSP span, disjoint privileged scratch. The
            // active stack cannot change hands until after this syscall.
            unsafe { core::ptr::copy_nonoverlapping(addr as *const u8, data.as_mut_ptr(), size) };
            let receivers = self.apps.receivers();
            let generation = self.apps.life[app as usize].generation();
            let status = self
                .apps
                .ports
                .publish_bytes(app, port, data, now, generation, receivers)?;
            write(out, status.delivered);
            write(out + 4, status.failed);
            write(out + 8, status.first_error as u32);
            if self.wake_ports(status.delivered, Wake::Signalled)? {
                schedule();
            }
            status.status()?;
        } else {
            let info = self.apps.ports.take_bytes(app, port, now, data)?;
            // SAFETY: both outputs are inside the same validated PSP and
            // disjoint. A failed read leaves the user buffers untouched.
            unsafe { core::ptr::copy_nonoverlapping(data.as_ptr(), addr as *mut u8, size) };
            write(out, info.sequence);
            write(out + 4, info.timestamp as u32);
            write(out + 8, (info.timestamp >> 32) as u32);
            write(out + 12, info.generation);
            write(out + 16, u32::from(info.schema_version));
        }
        Ok(0)
    }
}

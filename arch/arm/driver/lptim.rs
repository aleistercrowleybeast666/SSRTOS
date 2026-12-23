use super::*;
use ss_stm32::native::Route;

fn route(binding: &[u8; 3]) -> Ss<&'static Route> {
    let r = IP_ROUTES.get(binding[1] as usize).ok_or(SsResult::State)?;
    if r.hw.ip != ss_stm32::silicon::Ip::Lptim || r.hw.irq != binding[2] {
        return Err(SsResult::State);
    }
    Ok(r)
}
impl Runtime {
    pub(super) fn lptim_call(&mut self, frame: usize, op: u32, id: u16, arg: u32) -> Ss<u32> {
        let (slot, binding) = LP_VECTORS
            .iter()
            .enumerate()
            .find(|(_, row)| u16::from(row[0]) == id)
            .ok_or(SsResult::Unsupported)?;
        let d = DEVICES.get(id as usize).ok_or(SsResult::Invalid)?;
        if !d.enabled || d.kind != Kind::Route(binding[1]) {
            return Err(SsResult::State);
        }
        let r = route(binding)?;
        let caller = (u16::from(THREADS[self.actual].app), self.actual as u8);
        if !GRANTS
            .iter()
            .any(|g| g.exclusive && g.check(caller.0, id, 3, 0, 0).is_ok())
        {
            return Err(SsResult::Denied);
        }
        let ptr = arg as usize;
        match op {
            185 => {
                let flags = read(frame + 8);
                if flags & 2 != 0 {
                    self.note(self.actual)?;
                }
                self.driver.alarms[slot].start(
                    &mut Io,
                    r,
                    caller,
                    self.core.now(),
                    [arg, flags, read(frame + 12)],
                )?;
            }
            186 => {
                self.output_word(self.actual, frame, ptr)?;
                if !self.saved[self.actual].contains(ptr, 32) {
                    return Err(SsResult::Denied);
                }
                let sample = self.driver.alarms[slot].sample(&mut Io, r, caller)?;
                for (i, word) in sample.iter().enumerate() {
                    write(ptr + 4 * i, *word)
                }
            }
            187 => {
                self.output_word(self.actual, frame, ptr)?;
                write(ptr, self.driver.alarms[slot].take(caller)?);
            }
            188 => {
                let port = &mut self.driver.alarms[slot];
                if !port.pending(caller.0, Some(caller.1)) {
                    return Err(SsResult::Stale);
                }
                port.revoke(&mut Io, r, caller.0, Some(caller.1))?;
            }
            _ => return Err(SsResult::Unsupported),
        }
        Ok(0)
    }
    fn lptim_note(&mut self, thread: u8) -> Ss {
        let slot = self.note(thread as usize)?;
        self.notes[slot].send(&mut self.core, thread, 1 << 30)?;
        schedule();
        Ok(())
    }
    pub(super) fn lptim_irq(&mut self, irq: u32) -> Ss<bool> {
        if let Some((slot, binding)) = LP_VECTORS
            .iter()
            .enumerate()
            .find(|(_, b)| u32::from(b[2]) == irq)
        {
            if let Some(id) =
                self.driver.alarms[slot].interrupt(&mut Io, route(binding)?, self.core.now())
            {
                self.lptim_note(id)?;
            }
            return Ok(true);
        }
        Ok(false)
    }
    pub(crate) fn lptim_tick(&mut self) -> Ss {
        for (slot, binding) in LP_VECTORS.iter().enumerate() {
            if let Some(id) =
                self.driver.alarms[slot].expire(&mut Io, route(binding)?, self.core.now())
            {
                self.lptim_note(id)?;
            }
        }
        Ok(())
    }
    pub(super) fn revoke_lptim(&mut self, app: u16, thread: Option<u8>) -> Ss {
        let mut result = Ok(());
        for (port, binding) in self.driver.alarms.iter_mut().zip(&LP_VECTORS) {
            result = result.and(route(binding).and_then(|r| port.revoke(&mut Io, r, app, thread)));
        }
        result
    }
}

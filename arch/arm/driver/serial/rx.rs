//! The continuous receive lease belongs to the application, not to a
//! particular thread. TX tickets still use independent timeout handling.
use super::*;
use ss_stm32::bus::burst::ring::Binding;

fn binding(device: u16) -> Ss<Binding> {
    let d = DEVICES.get(device as usize).ok_or(SsResult::State)?;
    let Kind::Route(index) = d.kind else {
        return Err(SsResult::State);
    };
    let p = IP_ROUTES.get(index as usize).ok_or(SsResult::State)?;
    let row = BURST_PLAN
        .iter()
        .find(|r| u16::from(r[0]) == device)
        .ok_or(SsResult::State)?;
    if !d.enabled || !d.dma || !rx_owner(row[1], device) {
        return Err(SsResult::Denied);
    }
    Binding::new(&Io, DMA_MAP, p, *row)
}

impl Devices {
    pub(crate) fn start_ring(&mut self, owner: Option<u8>) -> Ss {
        for (slot, &device) in RING_IDS.iter().enumerate() {
            if owner.is_none_or(|o| rx_owner(o, device)) {
                self.rings[slot].start(&mut Io, &binding(device)?)?;
            }
        }
        Ok(())
    }
    pub(crate) fn ring_pending(&self, owner: u8) -> bool {
        RING_IDS
            .iter()
            .enumerate()
            .any(|(i, &d)| rx_owner(owner, d) && self.rings[i].active())
    }
    pub(crate) fn stop_ring(&mut self, owner: u8) -> Ss {
        let mut result = Ok(());
        for (i, &device) in RING_IDS.iter().enumerate() {
            if rx_owner(owner, device) {
                result = result.and(binding(device).and_then(|b| self.rings[i].stop(&mut Io, &b)));
            }
        }
        result
    }
}

impl Runtime {
    pub(crate) fn read_ring(&mut self, frame: usize, op: u32, ptr: u32, device: u16) -> Ss<u32> {
        let owner = THREADS[self.actual].app;
        if !rx_owner(owner, device) {
            return Err(SsResult::Denied);
        }
        let i = RING_IDS
            .iter()
            .position(|d| *d == device)
            .ok_or(SsResult::State)?;
        let b = binding(device)?;
        if op == 83 {
            self.output_word(self.actual, frame, ptr as usize)?;
            let mut word = [0u8; 2];
            self.driver.rings[i].read(&mut Io, &b, &mut word[..b.frame_bytes()])?;
            write(ptr as usize, u32::from(u16::from_le_bytes(word)));
        } else {
            let out = Output::check(self, frame, ptr)?;
            let mut bytes = [0u8; 32];
            let n = self.driver.rings[i].read(&mut Io, &b, &mut bytes)?;
            out.deliver(&bytes[..n]);
        }
        Ok(0)
    }
}

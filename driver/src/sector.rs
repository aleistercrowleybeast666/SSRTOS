//! One poll-driven reader, no outstanding application pointers. Hardware
//! staging and the timer are owned by the service, not by a caller's stack.
use super::{
    authorize, Capability, Id, Manager, Operation, Request, Ss, SsResult, Tick, Transaction,
};

pub trait Hardware {
    fn start(&mut self, lba: u32, now: Tick, tick_hz: u32) -> Ss;
    fn poll(&mut self, now: Tick) -> Ss<Option<&[u8; 512]>>;
    fn abort(&mut self) -> Ss;
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Read {
    pub owner: Id,
    pub thread: u8,
    pub device: Id,
    pub lba: u32,
}
impl Read {
    fn matches(self, owner: Id, thread: Option<u8>) -> bool {
        self.owner == owner && thread.is_none_or(|t| t == self.thread)
    }
    fn request(self) -> Request {
        Request {
            device: self.device,
            op: Operation::SdRead,
            endpoint: self.lba,
            value: 0,
        }
    }
}

pub struct Service<H, const T: usize> {
    hardware: H,
    hz: u32,
    active: Option<(Read, Transaction)>,
    expired: [Option<Read>; T],
}

impl<H: Hardware, const T: usize> Service<H, T> {
    pub const fn new(hardware: H, hz: u32) -> Self {
        Self {
            hardware,
            hz,
            active: None,
            expired: [None; T],
        }
    }

    fn abort<const N: usize>(&mut self, manager: &mut Manager<N>) -> Ss {
        let (_, token) = self.active.ok_or(SsResult::State)?;
        let idle = self.hardware.abort().is_ok();
        // A failed reset keeps both the ticket and the slot quarantined.
        // Only the lifecycle hook may attempt to release it again.
        manager.finish(token, idle)?;
        self.active = None;
        Ok(())
    }

    /// Expiry does not require another poll by the client.
    pub fn tick<const N: usize>(&mut self, manager: &mut Manager<N>, now: Tick) {
        if let Some((op, token)) = self.active {
            if manager.expired(token, now) == Ok(true) {
                self.expired[op.thread as usize] = Some(op);
                let _ = self.abort(manager);
            }
        }
    }

    pub fn pending(&self, owner: Id, thread: Option<u8>) -> bool {
        self.active.is_some_and(|(op, _)| op.matches(owner, thread))
            || self
                .expired
                .iter()
                .flatten()
                .any(|op| op.matches(owner, thread))
    }

    pub fn cancel<const N: usize>(
        &mut self,
        manager: &mut Manager<N>,
        owner: Id,
        thread: Option<u8>,
    ) -> Ss {
        if self.active.is_some_and(|(op, _)| op.matches(owner, thread)) {
            self.abort(manager)?;
        }
        for slot in &mut self.expired {
            if slot.is_some_and(|op| op.matches(owner, thread)) {
                *slot = None;
            }
        }
        Ok(())
    }

    /// Calls must repeat the same thread, device and sector while pending.
    /// Timeout completion is delivered once or discarded on a new request.
    pub fn read<const N: usize>(
        &mut self,
        manager: &mut Manager<N>,
        grants: &[Capability],
        op: Read,
        now: Tick,
        deliver: impl FnOnce(&[u8; 512]),
    ) -> Ss {
        if op.thread as usize >= T || !(100..=10_000).contains(&self.hz) {
            return Err(SsResult::Invalid);
        }
        authorize(grants, op.owner, op.request())?;
        self.tick(manager, now);
        if self.expired[op.thread as usize].take() == Some(op) {
            return Err(SsResult::Timeout);
        }
        if let Some((prev, token)) = self.active {
            if prev != op {
                return Err(SsResult::Busy);
            }
            manager.expired(token, now)?; // also rejects quarantined slots
            match self.hardware.poll(now) {
                Ok(Some(bytes)) => {
                    manager.finish(token, true)?;
                    self.active = None;
                    deliver(bytes);
                    Ok(())
                }
                Ok(None) => Err(SsResult::WouldBlock),
                Err(e) => {
                    self.abort(manager)?;
                    Err(e)
                }
            }
        } else {
            let token =
                manager.begin(grants, op.owner, op.thread, op.request(), now, 2 * self.hz)?;
            self.active = Some((op, token));
            if let Err(e) = self.hardware.start(op.lba, now, self.hz) {
                self.abort(manager)?;
                return Err(e);
            }
            Err(SsResult::WouldBlock)
        }
    }
}

#[cfg(test)]
mod tests;

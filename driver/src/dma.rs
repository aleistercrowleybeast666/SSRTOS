//! One serialized, statically routed UART transmitter. A ticket identifies
//! the device transfer, not the application's generation. No pointers to
//! application data are retained after the synchronous staging callback.
use super::{Capability, Id, Manager, Operation, Request, Ss, SsResult, State, Tick, Transaction};

#[derive(Clone, Copy)]
pub struct Send {
    pub owner: Id,
    pub thread: u8,
    pub device: Id,
    pub bytes: u32,
    pub timeout: Tick,
}

pub struct Transmitter<L, const T: usize> {
    active: Option<(Transaction, L)>,
    completed: [Option<(Transaction, SsResult)>; T],
}

fn matches(t: Transaction, owner: Id, thread: Option<u8>) -> bool {
    t.owner == owner && thread.is_none_or(|id| t.thread == id)
}

impl<L, const T: usize> Default for Transmitter<L, T> {
    fn default() -> Self {
        Self::new()
    }
}

impl<L, const T: usize> Transmitter<L, T> {
    pub const fn new() -> Self {
        Self {
            active: None,
            completed: [None; T],
        }
    }

    pub fn active(&self) -> Option<Transaction> {
        self.active.as_ref().map(|(ticket, _)| *ticket)
    }

    /// An unrelated owner may legitimately be transmitting. When no ticket
    /// exists, the controller itself must be idle before we can claim release.
    pub fn pending<const N: usize>(
        &self,
        manager: &Manager<N>,
        owner: Id,
        thread: Option<u8>,
        idle: impl FnOnce() -> bool,
    ) -> bool {
        let busy = match self.active() {
            Some(t) => matches(t, owner, thread) || !manager.live(t),
            None => !idle(),
        };
        busy || self
            .completed
            .iter()
            .flatten()
            .any(|(t, _)| matches(*t, owner, thread))
    }

    /// Authorization and the hardware idle check precede the first store
    /// to the shared staging span. An unconfirmed start failure leaves the
    /// slot quarantined even when no cache lease was obtained.
    pub fn submit<const N: usize>(
        &mut self,
        manager: &mut Manager<N>,
        grants: &[Capability],
        send: Send,
        now: Tick,
        mut idle: impl FnMut() -> bool,
        stage_and_start: impl FnOnce() -> Ss<L>,
    ) -> Ss {
        // Validate public scalars before occupancy-dependent paths. A
        // malformed timeout must never reveal another sender's live slot.
        if !(1..=64).contains(&send.bytes)
            || send.thread as usize >= T
            || !(1..=ss_core::MAX_INTERVAL).contains(&send.timeout)
        {
            return Err(SsResult::Invalid);
        }
        let request = Request {
            device: send.device,
            op: Operation::UartDma,
            endpoint: 0,
            value: send.bytes,
        };
        if self.active.is_some() || self.completed[send.thread as usize].is_some() {
            // Return the same permission error regardless of another owner's
            // channel state. Manager::begin checks the normal idle path.
            super::authorize(grants, send.owner, request)?;
            return Err(SsResult::Busy);
        }
        let token = manager.begin(grants, send.owner, send.thread, request, now, send.timeout)?;
        if !idle() {
            return manager.finish(token, false);
        }
        match stage_and_start() {
            Ok(lease) => {
                self.active = Some((token, lease));
                Ok(())
            }
            Err(e) => {
                manager.finish(token, e != SsResult::Busy && idle())?;
                Err(e)
            }
        }
    }

    fn retire<const N: usize>(
        &mut self,
        manager: &mut Manager<N>,
        ticket: Transaction,
        status: Option<SsResult>,
        stop: impl FnOnce() -> Ss,
        release: impl FnOnce(L),
    ) -> Ss {
        if self.active() != Some(ticket) {
            return Err(SsResult::Stale);
        }
        // Never touch the controller on a stale callback. A failed stop
        // may be retried only by an owner-scoped cancellation.
        let state = manager
            .slots
            .get(ticket.device as usize)
            .ok_or(SsResult::Invalid)?
            .state;
        let retry = status.is_none() && matches!(state, State::Quarantined(t) if t == ticket);
        if !(manager.live(ticket) || retry) {
            return Err(SsResult::Stale);
        }
        if stop().is_err() {
            return manager.finish(ticket, false);
        }
        let (_, lease) = self.active.take().ok_or(SsResult::State)?;
        release(lease);
        manager.finish(ticket, true)?;
        if let Some(result) = status {
            self.completed[ticket.thread as usize] = Some((ticket, result));
        }
        Ok(())
    }

    pub fn complete<const N: usize>(
        &mut self,
        manager: &mut Manager<N>,
        ticket: Transaction,
        status: SsResult,
        stop: impl FnOnce() -> Ss,
        release: impl FnOnce(L),
    ) -> Ss {
        self.retire(manager, ticket, Some(status), stop, release)
    }

    /// Destruction discards the old result instead of posting an IRQ-style
    /// completion that might wake a freshly initialized thread.
    pub fn cancel<const N: usize>(
        &mut self,
        manager: &mut Manager<N>,
        owner: Id,
        thread: Option<u8>,
        stop: impl FnOnce() -> Ss,
        release: impl FnOnce(L),
    ) -> Ss {
        if let Some(ticket) = self.active().filter(|t| matches(*t, owner, thread)) {
            self.retire(manager, ticket, None, stop, release)?;
        }
        for slot in &mut self.completed {
            if slot.is_some_and(|(t, _)| matches(t, owner, thread)) {
                *slot = None;
            }
        }
        Ok(())
    }

    /// Match the submit capability even for an empty slot. Never reveal
    /// receipt availability or consume a notification on a denied lookup.
    pub fn take(
        &mut self,
        grants: &[Capability],
        owner: Id,
        thread: u8,
        device: Id,
    ) -> Ss<SsResult> {
        super::authorize(
            grants,
            owner,
            Request {
                device,
                op: Operation::UartDma,
                endpoint: 0,
                value: 0,
            },
        )?;
        let slot = self
            .completed
            .get_mut(thread as usize)
            .ok_or(SsResult::Invalid)?;
        if let Some((t, result)) = *slot {
            if !matches(t, owner, Some(thread)) || t.device != device {
                return Err(SsResult::Denied);
            }
            *slot = None;
            return Ok(result);
        }
        if self
            .active()
            .is_some_and(|t| matches(t, owner, Some(thread)) && t.device == device)
        {
            Err(SsResult::Busy)
        } else {
            Err(SsResult::Empty)
        }
    }
}

#[cfg(test)]
mod tests;

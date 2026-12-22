//! Single-controller PIO ownership. An explicit start cannot be confused
//! with a stale poll. Only copied data crosses an application boundary.
use super::{
    exclusive_owner, Capability, Id, Manager, Ss, SsResult, State, Tick, Transaction, READ, WRITE,
};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Command {
    Read,
    Program,
    Erase,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Phase {
    Start,
    Poll,
    Cancel,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Request {
    pub owner: Id,
    pub thread: u8,
    pub device: Id,
    pub command: Command,
    /// SD logical sector or aligned byte address of a W25Q64 operation.
    pub address: u32,
}

impl Request {
    pub fn decode(owner: Id, thread: u8, device: Id, code: u32, address: u32) -> Ss<(Self, Phase)> {
        let command = match code & 255 {
            1 => Command::Read,
            2 => Command::Program,
            3 => Command::Erase,
            _ => return Err(SsResult::Invalid),
        };
        let phase = match code >> 8 {
            0 => Phase::Start,
            1 => Phase::Poll,
            2 => Phase::Cancel,
            _ => return Err(SsResult::Invalid),
        };
        Ok((
            Self {
                owner,
                thread,
                device,
                command,
                address,
            },
            phase,
        ))
    }

    fn matches(self, owner: Id, thread: Option<u8>) -> bool {
        self.owner == owner && thread.is_none_or(|id| id == self.thread)
    }

    fn endpoint<const N: usize>(self) -> Ss<u32> {
        match N {
            512 if self.command != Command::Erase => Ok(self.address),
            32 if self.address < 8 * 1024 * 1024
                && self
                    .address
                    .is_multiple_of(if self.command == Command::Erase {
                        4096
                    } else {
                        32
                    }) =>
            {
                Ok(self.address / 4096)
            }
            _ => Err(SsResult::Invalid),
        }
    }

    fn authorize<const N: usize>(self, grants: &[Capability], writable: bool) -> Ss {
        let endpoint = self.endpoint::<N>()?;
        let rights = match self.command {
            Command::Read => READ,
            _ if writable => READ | WRITE,
            _ => return Err(SsResult::Denied),
        };
        if !exclusive_owner(grants, self.owner, self.device)
            || !grants.iter().any(|c| {
                c.rights & !(READ | WRITE) == 0
                    && c.check(self.owner, self.device, rights, endpoint, endpoint)
                        .is_ok()
            })
        {
            return Err(SsResult::Denied);
        }
        Ok(())
    }
}

/// Only for CPU-driven adapters which never start DMA and never retain
/// caller memory. An abort error permanently isolates the controller.
pub trait Hardware<const N: usize> {
    fn start(
        &mut self,
        command: Command,
        address: u32,
        input: Option<&[u8; N]>,
        now: Tick,
        hz: u32,
    ) -> Ss;
    fn poll(&mut self, now: Tick) -> Ss<Option<&[u8; N]>>;
    fn abort(&mut self) -> Ss;
}

pub struct Service<H, const N: usize> {
    port: H,
    hz: u32,
    active: Option<(Request, Transaction)>,
    expired: Option<Request>,
    isolated: bool,
}

impl<H: Hardware<N>, const N: usize> Service<H, N> {
    pub const fn new(port: H, hz: u32) -> Self {
        Self {
            port,
            hz,
            active: None,
            expired: None,
            isolated: false,
        }
    }
    pub fn pending(&self, owner: Id, thread: Option<u8>) -> bool {
        self.active.is_some_and(|(r, _)| r.matches(owner, thread))
            || self.expired.is_some_and(|r| r.matches(owner, thread))
    }

    fn terminate<const D: usize>(&mut self, m: &mut Manager<D>) -> Ss {
        let (_, t) = self.active.ok_or(SsResult::State)?;
        if !m.live(t) {
            return Err(SsResult::Stale);
        }
        if self.port.abort().is_ok() {
            m.finish(t, true)?;
        } else {
            // Unlike a DMA quarantine this device cannot reach RAM. Keep
            // the slot occupied, detach it from the application, and allow
            // unrelated partitions and supervisor actions to continue.
            m.slots[usize::from(t.device)].state = State::Isolated;
            self.isolated = true;
        }
        self.active = None;
        Ok(())
    }

    pub fn tick<const D: usize>(&mut self, m: &mut Manager<D>, now: Tick) {
        if let Some((r, t)) = self.active {
            if m.expired(t, now) == Ok(true) && self.terminate(m).is_ok() && !self.isolated {
                self.expired = Some(r);
            }
        }
    }

    pub fn revoke<const D: usize>(
        &mut self,
        m: &mut Manager<D>,
        owner: Id,
        thread: Option<u8>,
    ) -> Ss {
        if self.active.is_some_and(|(r, _)| r.matches(owner, thread)) {
            self.terminate(m)?;
        }
        if self.expired.is_some_and(|r| r.matches(owner, thread)) {
            self.expired = None;
        }
        Ok(())
    }

    pub fn call<const D: usize>(
        &mut self,
        m: &mut Manager<D>,
        grants: &[Capability],
        op: Call<'_, N>,
        deliver: impl FnOnce(&[u8; N]),
    ) -> Ss {
        let Call {
            request: r,
            phase,
            now,
            writable,
            input,
        } = op;
        r.authorize::<N>(grants, writable)?;
        if !(100..=10000).contains(&self.hz)
            || input.is_some() != (phase == Phase::Start && r.command == Command::Program)
        {
            return Err(SsResult::Invalid);
        }
        self.tick(m, now);
        if self.isolated {
            return Err(SsResult::Fault);
        }
        if phase == Phase::Start {
            if self.active.is_some() {
                return Err(SsResult::Busy);
            }
            let token = m.reserve(r.owner, r.thread, r.device, now, 2 * self.hz)?;
            self.expired = None;
            self.active = Some((r, token));
            if let Err(e) = self.port.start(r.command, r.address, input, now, self.hz) {
                return self.fail(m, e);
            }
            return Err(SsResult::WouldBlock);
        }
        if self.expired == Some(r) {
            self.expired = None;
            return if phase == Phase::Cancel {
                Ok(())
            } else {
                Err(SsResult::Timeout)
            };
        }
        let (current, t) = self.active.ok_or(SsResult::Stale)?;
        if current != r || !m.live(t) {
            return Err(SsResult::Stale);
        }
        if phase == Phase::Cancel {
            self.terminate(m)?;
            return if self.isolated {
                Err(SsResult::Fault)
            } else {
                Ok(())
            };
        }
        match self.port.poll(now) {
            Ok(None) => Err(SsResult::WouldBlock),
            Ok(Some(block)) => {
                m.finish(t, true)?;
                self.active = None;
                if r.command == Command::Read {
                    deliver(block);
                }
                Ok(())
            }
            Err(e) => self.fail(m, e),
        }
    }

    fn fail<const D: usize>(&mut self, m: &mut Manager<D>, err: SsResult) -> Ss {
        self.terminate(m)?;
        Err(if self.isolated { SsResult::Fault } else { err })
    }
}

pub struct Call<'a, const N: usize> {
    pub request: Request,
    pub phase: Phase,
    pub now: Tick,
    pub writable: bool,
    pub input: Option<&'a [u8; N]>,
}

#[cfg(test)]
mod tests;

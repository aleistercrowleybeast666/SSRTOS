//! Single-controller media ownership. An explicit start cannot be confused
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

    /// SD-only encoding. Bits 17:16 hold the extra sector count. Leave
    /// the strict one-unit decoder unchanged for NOR and existing callers.
    pub fn decode_card(
        owner: Id,
        thread: u8,
        device: Id,
        code: u32,
        address: u32,
        limit: usize,
    ) -> Ss<(Self, Phase, usize)> {
        let bytes = ((code >> 16) as usize + 1) * 512;
        if bytes > limit || bytes > 2048 {
            return Err(SsResult::Invalid);
        }
        let (request, phase) = Self::decode(owner, thread, device, code & 0xffff, address)?;
        if request.command == Command::Erase {
            return Err(SsResult::Invalid);
        }
        Ok((request, phase, bytes))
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

    #[cfg(test)]
    fn authorize<const N: usize>(self, grants: &[Capability], writable: bool) -> Ss {
        self.authorize_bytes::<N>(grants, writable, N)
    }

    fn authorize_bytes<const N: usize>(
        self,
        grants: &[Capability],
        writable: bool,
        bytes: usize,
    ) -> Ss {
        let (endpoint, last) = match N {
            32 if bytes == 32 => {
                let n = self.endpoint::<32>()?;
                (n, n)
            }
            512 | 1024 | 1536 | 2048 if bytes != 0 && bytes <= N && bytes.is_multiple_of(512) => {
                let n = self.endpoint::<512>()?;
                (
                    n,
                    n.checked_add((bytes / 512 - 1) as u32)
                        .ok_or(SsResult::Invalid)?,
                )
            }
            _ => return Err(SsResult::Invalid),
        };
        let rights = match self.command {
            Command::Read => READ,
            _ if writable => READ | WRITE,
            _ => return Err(SsResult::Denied),
        };
        if !exclusive_owner(grants, self.owner, self.device)
            || !grants.iter().any(|c| {
                c.rights & !(READ | WRITE) == 0
                    && c.check(self.owner, self.device, rights, endpoint, last)
                        .is_ok()
            })
        {
            return Err(SsResult::Denied);
        }
        Ok(())
    }
}

/// No adapter may retain caller memory. DMA is restricted to a separate
/// permanent kernel window. Failed aborts isolate both controller and window.
pub trait Hardware<const N: usize> {
    fn start(
        &mut self,
        command: Command,
        address: u32,
        input: Option<&[u8; N]>,
        now: Tick,
        hz: u32,
    ) -> Ss;
    fn start_range(&mut self, op: RangeCall<'_>, hz: u32) -> Ss {
        if op.bytes != N {
            return Err(SsResult::Invalid);
        }
        let input = op
            .input
            .map(|s| s.try_into().map_err(|_| SsResult::Invalid))
            .transpose()?;
        self.start(op.request.command, op.request.address, input, op.now, hz)
    }
    fn poll(&mut self, now: Tick) -> Ss<Option<&[u8; N]>>;
    fn abort(&mut self) -> Ss;
}

#[derive(Clone, Copy)]
pub struct RangeCall<'a> {
    pub request: Request,
    pub phase: Phase,
    pub bytes: usize,
    pub now: Tick,
    pub writable: bool,
    pub input: Option<&'a [u8]>,
}

#[derive(Clone, Copy, Eq, PartialEq)]
struct Key {
    request: Request,
    bytes: usize,
}

pub struct Service<H, const N: usize> {
    port: H,
    hz: u32,
    active: Option<(Key, Transaction)>,
    expired: Option<Key>,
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
        self.active
            .is_some_and(|(r, _)| r.request.matches(owner, thread))
            || self
                .expired
                .is_some_and(|r| r.request.matches(owner, thread))
    }

    fn terminate<const D: usize>(&mut self, m: &mut Manager<D>) -> Ss {
        let (_, t) = self.active.ok_or(SsResult::State)?;
        if !m.live(t) {
            return Err(SsResult::Stale);
        }
        if self.port.abort().is_ok() {
            m.finish(t, true)?;
        } else {
            // No caller buffer is reachable. Keep this slot occupied
            // and never return its staging to another transaction.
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
        if self
            .active
            .is_some_and(|(r, _)| r.request.matches(owner, thread))
        {
            self.terminate(m)?;
        }
        if self
            .expired
            .is_some_and(|r| r.request.matches(owner, thread))
        {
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
        self.run(
            m,
            grants,
            RangeCall {
                request: op.request,
                phase: op.phase,
                bytes: N,
                now: op.now,
                writable: op.writable,
                input: op.input.map(|x| x.as_slice()),
            },
            deliver,
        )
    }

    pub fn call_range<const D: usize>(
        &mut self,
        m: &mut Manager<D>,
        grants: &[Capability],
        op: RangeCall<'_>,
        deliver: impl FnOnce(&[u8]),
    ) -> Ss {
        self.run(m, grants, op, |buf| deliver(&buf[..op.bytes]))
    }

    fn run<const D: usize>(
        &mut self,
        m: &mut Manager<D>,
        grants: &[Capability],
        op: RangeCall<'_>,
        deliver: impl FnOnce(&[u8; N]),
    ) -> Ss {
        let RangeCall {
            request: r,
            phase,
            bytes,
            now,
            writable,
            input,
        } = op;
        r.authorize_bytes::<N>(grants, writable, bytes)?;
        let key = Key { request: r, bytes };
        if !(100..=10000).contains(&self.hz)
            || input.is_some_and(|x| x.len() != bytes)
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
            self.active = Some((key, token));
            if let Err(e) = self.port.start_range(op, self.hz) {
                return self.fail(m, e);
            }
            return Err(SsResult::WouldBlock);
        }
        if self.expired == Some(key) {
            self.expired = None;
            return if phase == Phase::Cancel {
                Ok(())
            } else {
                Err(SsResult::Timeout)
            };
        }
        let (current, t) = self.active.ok_or(SsResult::Stale)?;
        if current != key || !m.live(t) {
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

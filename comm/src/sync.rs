use ss_core::{Id, Ss, SsResult, Tick};
use ss_kernel::{CoreState, Wake};

#[derive(Clone, Copy, Debug)]
pub enum Request {
    Isr,
    Thread { timeout: Tick },
}
impl Request {
    pub fn block<const N: usize>(self, core: &mut CoreState<N>, key: Id) -> Ss {
        let Self::Thread { timeout } = self else {
            return Err(SsResult::WouldBlock);
        };
        let id = core.current().ok_or(SsResult::Context)?;
        core.wait(id, key, timeout)
    }
}
#[derive(Clone, Copy, Debug)]
pub struct Semaphore {
    count: u16,
    limit: u16,
}
impl Semaphore {
    pub const fn new(initial: u16, limit: u16) -> Ss<Self> {
        if limit == 0 || initial > limit {
            return Err(SsResult::Invalid);
        }
        Ok(Self {
            count: initial,
            limit,
        })
    }
    pub const fn binary(initial: bool) -> Self {
        Self {
            count: initial as u16,
            limit: 1,
        }
    }
    pub fn count(&self) -> u16 {
        self.count
    }
    pub fn give(&mut self) -> Ss {
        if self.count == self.limit {
            return Err(SsResult::Full);
        }
        self.count += 1;
        Ok(())
    }
    pub fn take(&mut self) -> Ss {
        if self.count == 0 {
            return Err(SsResult::WouldBlock);
        }
        self.count -= 1;
        Ok(())
    }
    pub fn release<const N: usize>(&mut self, core: &mut CoreState<N>, key: Id) -> Ss {
        self.give()?;
        core.signal(key);
        Ok(())
    }
    pub fn acquire<const N: usize>(
        &mut self,
        core: &mut CoreState<N>,
        key: Id,
        request: Request,
    ) -> Ss<bool> {
        if self.count != 0 {
            self.count -= 1;
            return Ok(true);
        }
        request.block(core, key)?;
        Ok(false)
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Match {
    Any,
    All,
}
#[derive(Debug, Clone, Copy, Default)]
pub struct Flags(u32);
impl Flags {
    pub const fn new() -> Self {
        Self(0)
    }
    pub fn bits(&self) -> u32 {
        self.0
    }
    pub fn post(&mut self, set: u32) {
        self.0 |= set;
    }
    pub fn clear(&mut self, set: u32) {
        self.0 &= !set;
    }
    pub fn take(&mut self, mask: u32, mode: Match, consume: bool) -> Ss<u32> {
        if mask == 0 {
            return Err(SsResult::Invalid);
        }
        let hit = self.0 & mask;
        if hit == 0 || (mode == Match::All && hit != mask) {
            return Err(SsResult::WouldBlock);
        }
        if consume {
            self.clear(hit);
        }
        Ok(hit)
    }
    pub fn wait<const N: usize>(
        &mut self,
        core: &mut CoreState<N>,
        key: Id,
        request: Request,
        mask: u32,
        mode: Match,
        consume: bool,
    ) -> Ss<Option<u32>> {
        match self.take(mask, mode, consume) {
            Ok(hit) => Ok(Some(hit)),
            Err(SsResult::WouldBlock) => {
                request.block(core, key)?;
                Ok(None)
            }
            Err(e) => Err(e),
        }
    }
    /// Level-triggered broadcast. A consumer must recheck under the same lock
    /// after resuming because another consumer may have cleared the matched set.
    pub fn signal<const N: usize>(
        &mut self,
        core: &mut CoreState<N>,
        key: Id,
        set: u32,
    ) -> Ss<usize> {
        if set == 0 {
            return Err(SsResult::Invalid);
        }
        self.post(set);
        let mut woken = 0;
        for i in 0..N as u8 {
            if core.thread(i)?.waiting_for(key) {
                core.wake(i, Wake::Signalled)?;
                woken += 1;
            }
        }
        Ok(woken)
    }
}
/// Static routing from input indices to a union of event bits. No callbacks or
/// recursive dispatch. Notification means "recheck", not a grant of ownership.
pub struct WaitSet<const S: usize> {
    routes: [u32; S],
    pending: Flags,
}
impl<const S: usize> WaitSet<S> {
    pub fn new(routes: [u32; S]) -> Ss<Self> {
        if S == 0 || S > 32 || routes.contains(&0) {
            return Err(SsResult::Invalid);
        }
        Ok(Self {
            routes,
            pending: Flags::default(),
        })
    }
    pub fn post(&mut self, source: usize) -> Ss {
        let route = *self.routes.get(source).ok_or(SsResult::Invalid)?;
        self.pending.post(route);
        Ok(())
    }
    pub fn signal<const N: usize>(
        &mut self,
        core: &mut CoreState<N>,
        key: Id,
        source: usize,
    ) -> Ss<usize> {
        self.pending.signal(
            core,
            key,
            *self.routes.get(source).ok_or(SsResult::Invalid)?,
        )
    }
    pub fn events(&mut self) -> &mut Flags {
        &mut self.pending
    }
}

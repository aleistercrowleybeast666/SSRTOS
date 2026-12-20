use ss_core::{Ss, SsResult};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Request {
    pub ticket: u32,
    pub command: u32,
    pub argument: u32,
}
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Response {
    pub status: i32,
    pub value: u32,
}
#[derive(Debug, Clone, Copy)]
enum Phase {
    Pending,
    Processing,
    Done(Response),
}
#[derive(Debug, Clone, Copy)]
struct Call {
    request: Request,
    owner: u8,
    expires: u64,
    phase: Phase,
}

/// Single outstanding call, monotonically numbered across application
/// restarts. No address or function pointer is exchanged between domains.
#[derive(Default)]
pub struct Mailbox {
    ticket: u32,
    call: Option<Call>,
}
impl Mailbox {
    pub const fn new() -> Self {
        Self {
            ticket: 0,
            call: None,
        }
    }
    pub fn expire(&mut self, now: u64) {
        if self.call.is_some_and(|c| now >= c.expires) {
            self.call = None;
        }
    }
    pub fn submit(
        &mut self,
        owner: u8,
        command: u32,
        argument: u32,
        now: u64,
        ttl: u32,
    ) -> Ss<u32> {
        self.expire(now);
        if ttl == 0 {
            return Err(SsResult::Invalid);
        }
        if self.call.is_some() {
            return Err(SsResult::Busy);
        }
        let expires = now.checked_add(u64::from(ttl)).ok_or(SsResult::Overflow)?;
        self.ticket = self.ticket.checked_add(1).ok_or(SsResult::Exhausted)?;
        self.call = Some(Call {
            owner,
            expires,
            request: Request {
                ticket: self.ticket,
                command,
                argument,
            },
            phase: Phase::Pending,
        });
        Ok(self.ticket)
    }
    pub fn take(&mut self, owner: u8) -> Ss<Request> {
        let c = self
            .call
            .as_mut()
            .filter(|c| c.owner == owner)
            .ok_or(SsResult::Empty)?;
        if !matches!(c.phase, Phase::Pending) {
            return Err(SsResult::Empty);
        }
        c.phase = Phase::Processing;
        Ok(c.request)
    }
    pub fn reply(&mut self, owner: u8, ticket: u32, response: Response) -> Ss {
        let c = self
            .call
            .as_mut()
            .filter(|c| c.request.ticket == ticket)
            .ok_or(SsResult::Stale)?;
        if c.owner != owner {
            return Err(SsResult::Denied);
        }
        if !matches!(c.phase, Phase::Processing) {
            return Err(SsResult::State);
        }
        c.phase = Phase::Done(response);
        Ok(())
    }
    pub fn collect(&mut self, ticket: u32) -> Ss<Response> {
        let call = self
            .call
            .filter(|c| c.request.ticket == ticket)
            .ok_or(SsResult::Stale)?;
        let Phase::Done(response) = call.phase else {
            return Err(SsResult::WouldBlock);
        };
        self.call = None;
        Ok(response)
    }
    pub fn pending(&self, owner: u8, console: bool) -> bool {
        self.call.is_some_and(|c| console || c.owner == owner)
    }
    pub fn reset(&mut self, owner: u8, console: bool) {
        if self.pending(owner, console) {
            self.call = None;
        }
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn timeout_and_restart_invalidate_old_replies() {
        let mut box1 = Mailbox::new();
        let res = Response {
            status: 0,
            value: 42,
        };
        let old = box1.submit(1, 4, 2, 0, 5).unwrap();
        assert_eq!(box1.take(2), Err(SsResult::Empty));
        assert_eq!(box1.reply(1, old, res), Err(SsResult::State));
        assert_eq!(box1.take(1).unwrap().ticket, old);
        assert_eq!(box1.reply(2, old, res), Err(SsResult::Denied));
        assert_eq!(box1.collect(old), Err(SsResult::WouldBlock));
        assert!(box1.pending(1, false));
        assert!(!box1.pending(2, false));
        assert!(box1.pending(2, true));
        box1.reset(1, false);
        assert!(!box1.pending(1, false));
        let new = box1.submit(1, 4, 3, 1, 5).unwrap();
        assert_ne!(new, old);
        assert_eq!(box1.reply(1, old, res), Err(SsResult::Stale));
        box1.expire(6);
        assert_eq!(box1.collect(new), Err(SsResult::Stale));
        let id = box1.submit(1, 4, 0, 7, 5).unwrap();
        assert_eq!(box1.take(1).unwrap().command, 4);
        box1.reply(1, id, res).unwrap();
        assert_eq!(box1.reply(1, id, res), Err(SsResult::State));
        assert_eq!(box1.collect(id), Ok(res));
        assert_eq!(box1.collect(id), Err(SsResult::Stale));
        box1.ticket = u32::MAX;
        assert_eq!(box1.submit(2, 1, 0, 8, 1), Err(SsResult::Exhausted));
    }
}

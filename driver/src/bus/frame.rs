//! An application uploads and drains one bus transaction in bounded copies.
//! No client address or borrow survives the call. One generation and one
//! deadline include loading, hardware ownership and draining the response.
use super::{
    Bus, Capability, Id, Manager, Port, Service, Ss, SsResult, Tick, Transaction, Transfer,
    CAPACITY,
};

pub const LIMIT: usize = 4096;

/// Payload bytes are valid only up to min(total-offset, CAPACITY).
#[derive(Debug)]
pub struct Fragment {
    pub total: usize,
    pub offset: usize,
    pub bytes: [u8; CAPACITY],
}
impl Fragment {
    pub fn size(&self) -> usize {
        self.total.saturating_sub(self.offset).min(CAPACITY)
    }
    pub fn last(&self) -> bool {
        self.total.saturating_sub(self.offset) <= CAPACITY
    }
}

/// An implementation validates lengths, direction, width and physical route
/// before accepting data. Staged bytes stay private until the final upload.
/// A successful last take leaves the peripheral quiescent and the port idle.
/// Port::abort covers every phase and may only confirm a safe relinquishment.
pub trait FramePort: Port {
    fn limit(&self, device: Id) -> usize;
    fn open(&mut self, op: Transfer, tx: usize) -> Ss;
    fn put(&mut self, offset: usize, bytes: &[u8]) -> Ss;
    /// None means loading or hardware in progress. Every Some, including an
    /// empty TX-completion record, requires an already settled transaction.
    fn take(&mut self) -> Ss<Option<Fragment>>;
}

impl<P: FramePort> Service<P> {
    pub fn start_frame<const N: usize>(
        &mut self,
        manager: &mut Manager<N>,
        grants: &[Capability],
        op: Transfer,
        tx: usize,
        now: Tick,
    ) -> Ss<u32> {
        if !matches!(op.bus, Bus::Uart | Bus::UartIrq | Bus::Spi | Bus::I2c) {
            return Err(SsResult::Unsupported);
        }
        let limit = self.port.limit(op.device);
        if !(CAPACITY + 1..=LIMIT).contains(&limit) {
            return Err(SsResult::Unsupported);
        }
        if tx > limit || op.receive > limit {
            return Err(SsResult::Invalid);
        }
        op.check_access(
            grants,
            tx,
            self.maximum,
            self.port.dma_for(op.device),
            None,
            op.bus == Bus::I2c && self.port.ten_bit(op.device),
        )?;
        if self.active.is_some() {
            return Err(SsResult::Busy);
        }
        let ticket = manager.reserve(op.owner, op.thread, op.device, now, op.timeout)?;
        self.active = Some(ticket);
        if let Err(e) = self.port.open(op, tx) {
            // Even an RX-only open can already have armed a DMA request.
            self.abort(manager, ticket)?;
            return Err(e);
        }
        self.expected = op.receive;
        Ok(ticket.generation)
    }

    fn frame_ticket<const N: usize>(
        &mut self,
        manager: &mut Manager<N>,
        ticket: Transaction,
        now: Tick,
    ) -> Ss {
        if self.expired == Some(ticket) {
            self.expired = None;
            return Err(SsResult::Timeout);
        }
        if self.active != Some(ticket) {
            return Err(SsResult::Stale);
        }
        if manager.expired(ticket, now)? {
            self.abort(manager, ticket)?;
            return Err(SsResult::Timeout);
        }
        if !self.port.framed() {
            return Err(SsResult::Invalid);
        }
        Ok(())
    }

    pub fn write_frame<const N: usize>(
        &mut self,
        manager: &mut Manager<N>,
        ticket: Transaction,
        now: Tick,
        offset: usize,
        bytes: &[u8],
    ) -> Ss {
        self.frame_ticket(manager, ticket, now)?;
        let result = if bytes.is_empty() || bytes.len() > CAPACITY || offset > LIMIT - bytes.len() {
            Err(SsResult::Invalid)
        } else {
            self.port.put(offset, bytes)
        };
        // Never retry an uncertain last write, even if the peripheral only
        // consumed a prefix. A new request always needs a new generation.
        if result.is_err() {
            self.abort(manager, ticket)?;
        }
        result
    }

    pub fn read_frame<const N: usize>(
        &mut self,
        manager: &mut Manager<N>,
        ticket: Transaction,
        now: Tick,
        deliver: impl FnOnce(&Fragment),
    ) -> Ss {
        self.frame_ticket(manager, ticket, now)?;
        let prefix = self.port.idle_prefix();
        let part = match self.port.take() {
            Ok(None) => return Err(SsResult::WouldBlock),
            Ok(Some(part)) => part,
            Err(e) => {
                self.abort(manager, ticket)?;
                return Err(e);
            }
        };
        if part.total != self.expected && !(prefix && part.total > 0 && part.total < self.expected)
            || !part.offset.is_multiple_of(CAPACITY)
            || part.offset > part.total
            || (part.offset != 0 && part.offset == part.total)
            || part.last() == self.port.framed()
        {
            self.abort(manager, ticket)?;
            return Err(SsResult::Io);
        }
        if part.last() {
            manager.finish(ticket, true)?;
            self.active = None;
        }
        deliver(&part);
        Ok(())
    }
}

#[cfg(test)]
mod tests;

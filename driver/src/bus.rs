//! A staged, poll-driven SPI/I2C/UART transaction. One service per physical bus.
//! All methods are serialized by the caller, including lifecycle and expiry.
use super::{Capability, Id, Manager, Ss, SsResult, Tick, Transaction, READ, WRITE};

/// Upper bound for one kernel/user copy, including extended frames.
pub const CAPACITY: usize = 64;
pub mod frame;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Bus {
    Spi,
    I2c,
    Uart,
    UartIrq,
    Raster,
    Adc,
    Recover,
}

#[derive(Clone, Copy)]
pub struct Transfer {
    pub bus: Bus,
    pub owner: Id,
    pub thread: u8,
    pub device: Id,
    pub endpoint: u32,
    pub receive: usize,
    pub timeout: Tick,
}

impl Transfer {
    fn authorize(
        &self,
        grants: &[Capability],
        tx: usize,
        maximum: Tick,
        dma: bool,
        channels: Option<u32>,
        ten_bit: bool,
    ) -> Ss {
        if tx > CAPACITY
            || self.receive > CAPACITY
            || self.bus == Bus::UartIrq && tx + self.receive > CAPACITY
        {
            return Err(SsResult::Invalid);
        }
        self.check_access(grants, tx, maximum, dma, channels, ten_bit)
    }

    // Both callers have bounded each length before any addition.
    fn check_access(
        &self,
        grants: &[Capability],
        tx: usize,
        maximum: Tick,
        dma: bool,
        channels: Option<u32>,
        ten_bit: bool,
    ) -> Ss {
        if self.timeout == 0 || self.timeout > maximum.min(super::MAX_INTERVAL) {
            return Err(SsResult::Invalid);
        }
        if self.bus == Bus::Raster {
            if !(16..=CAPACITY).contains(&tx) || self.endpoint > 3 {
                return Err(SsResult::Invalid);
            }
            return grants
                .iter()
                .any(|g| {
                    g.exclusive
                        && g.check(self.owner, self.device, READ | WRITE | super::DMA, 0, 0)
                            .is_ok()
                })
                .then_some(())
                .ok_or(SsResult::Denied);
        }
        if self.bus == Bus::Recover {
            if tx + self.receive != 0 || self.endpoint != 0 {
                return Err(SsResult::Invalid);
            }
            return grants
                .iter()
                .any(|g| {
                    g.exclusive
                        && g.check(self.owner, self.device, ss_kernel::protection::MANAGE, 0, 0)
                            .is_ok()
                })
                .then_some(())
                .ok_or(SsResult::Denied);
        }
        if self.bus == Bus::Adc {
            let mask = channels.ok_or(SsResult::Invalid)?;
            if mask == 0
                || mask >= 1 << 23
                || mask.count_ones() > 16
                || self.endpoint != 0
                || tx != 0
                || self.receive != mask.count_ones() as usize * 2
            {
                return Err(SsResult::Invalid);
            }
            let rights = READ | if dma { super::DMA } else { 0 };
            for n in 0..23 {
                if mask & (1 << n) != 0
                    && !grants.iter().any(|g| {
                        g.exclusive && g.check(self.owner, self.device, rights, n, n).is_ok()
                    })
                {
                    return Err(SsResult::Denied);
                }
            }
            return Ok(());
        }
        let rights = match self.bus {
            Bus::Spi
                if self.endpoint < 8
                    && tx + self.receive > 0
                    && (tx == self.receive || tx == 0 || self.receive == 0) =>
            {
                // Static validation requires paired rights for a full-duplex
                // controller. The native SPI port independently rejects
                // one-sided requests unless its wire format is single-line.
                if dma && tx == 0 {
                    READ
                } else if dma && self.receive == 0 {
                    WRITE
                } else {
                    READ | WRITE
                }
            }
            Bus::Uart | Bus::UartIrq
                if (self.bus == Bus::Uart) == dma
                    && self.endpoint == 0
                    && tx + self.receive > 0 =>
            {
                (if tx > 0 { WRITE } else { 0 }) | if self.receive > 0 { READ } else { 0 }
            }
            Bus::I2c
                if tx + self.receive > 0
                    && if ten_bit {
                        self.endpoint < 1024
                    } else {
                        (8..=119).contains(&self.endpoint)
                    } =>
            {
                let read = if self.receive > 0 { READ } else { 0 };
                read | if tx > 0 { WRITE } else { 0 }
            }
            _ => return Err(SsResult::Invalid),
        };
        let rights = rights | if dma { super::DMA } else { 0 };
        grants
            .iter()
            .any(|g| {
                g.check(
                    self.owner,
                    self.device,
                    rights,
                    self.endpoint,
                    self.endpoint,
                )
                .is_ok()
            })
            .then_some(())
            .ok_or(SsResult::Denied)
    }
}

/// A rejected non-DMA start must not initiate any transfer. The port must copy
/// the request synchronously and return only its own completed data.
/// Abort succeeds only after the local controller has relinquished the bus.
pub trait Port {
    /// Drop any private session state even when there is no pending ticket.
    fn forget_owner(&mut self, _owner: Id) {}
    /// DMA controllers use a dedicated right and must be drained even on partial start.
    fn dma_for(&self, _device: Id) -> bool {
        false
    }
    /// Static controller property. Never infer the wire address width from the value.
    fn ten_bit(&self, _device: Id) -> bool {
        false
    }
    fn scan_channels(&self, _device: Id) -> Option<u32> {
        None
    }
    /// True if a failed start still needs explicit hardware cleanup.
    fn armed(&self) -> bool {
        false
    }
    fn idle_prefix(&self) -> bool {
        false
    }
    /// A legacy single-packet read must never consume a segmented response.
    fn framed(&self) -> bool {
        false
    }
    fn start(&mut self, op: Transfer, bytes: &[u8]) -> Ss;
    fn step(&mut self) -> Ss<Option<&[u8]>>;
    fn step_at(&mut self, _now: Tick) -> Ss<Option<&[u8]>> {
        self.step()
    }
    fn abort(&mut self) -> Ss;
}

pub trait EventPort: Port {
    /// One hardware event, no application pointer or user callback.
    fn event(&mut self, irq: u32);
}
impl<P: EventPort> Service<P> {
    pub fn on_event<const N: usize>(
        &mut self,
        manager: &mut Manager<N>,
        now: Tick,
        device: Id,
        irq: u32,
    ) {
        if let Some(ticket) = self.active.filter(|t| t.device == device) {
            match manager.expired(ticket, now) {
                Ok(false) => self.port.event(irq),
                Ok(true) => self.tick(manager, now),
                Err(_) => {}
            }
        }
    }
}

pub struct Service<P> {
    port: P,
    active: Option<Transaction>,
    expired: Option<Transaction>,
    maximum: Tick,
    expected: usize,
}

fn matches(ticket: Transaction, owner: Id, thread: Option<u8>) -> bool {
    ticket.owner == owner && thread.is_none_or(|id| ticket.thread == id)
}

impl<P: Port> Service<P> {
    pub const fn new(port: P, maximum: Tick) -> Self {
        Self {
            port,
            active: None,
            expired: None,
            maximum,
            expected: 0,
        }
    }

    pub fn start<const N: usize>(
        &mut self,
        manager: &mut Manager<N>,
        grants: &[Capability],
        op: Transfer,
        bytes: &[u8],
        now: Tick,
    ) -> Ss<u32> {
        let dma = self.port.dma_for(op.device);
        op.authorize(
            grants,
            bytes.len(),
            self.maximum,
            dma,
            self.port.scan_channels(op.device),
            op.bus == Bus::I2c && self.port.ten_bit(op.device),
        )?;
        if self.active.is_some() {
            return Err(SsResult::Busy);
        }
        let ticket = manager.reserve(op.owner, op.thread, op.device, now, op.timeout)?;
        if let Err(e) = self.port.start(op, bytes) {
            if dma || self.port.armed() {
                self.active = Some(ticket);
                self.abort(manager, ticket)?;
            } else {
                manager.finish(ticket, true)?;
            }
            return Err(e);
        }
        self.expected = op.receive;
        self.active = Some(ticket);
        Ok(ticket.generation)
    }

    fn abort<const N: usize>(&mut self, manager: &mut Manager<N>, ticket: Transaction) -> Ss {
        if self.active != Some(ticket) {
            return Err(SsResult::Stale);
        }
        manager.finish(ticket, self.port.abort().is_ok())?;
        self.active = None;
        Ok(())
    }

    /// At most one timeout record per device. A newer timeout supersedes
    /// the previous one. An expired ticket never acquires a new transaction.
    pub fn tick<const N: usize>(&mut self, manager: &mut Manager<N>, now: Tick) {
        if let Some(ticket) = self.active {
            if manager.expired(ticket, now) == Ok(true) && self.abort(manager, ticket).is_ok() {
                self.expired = Some(ticket);
            }
        }
    }

    pub fn poll<const N: usize>(
        &mut self,
        manager: &mut Manager<N>,
        ticket: Transaction,
        now: Tick,
        deliver: impl FnOnce(&[u8]),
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
        if self.port.framed() {
            return Err(SsResult::Invalid);
        }
        let prefix = self.port.idle_prefix();
        match self.port.step_at(now) {
            Ok(None) => Err(SsResult::WouldBlock),
            Ok(Some(reply)) => {
                manager.finish(ticket, true)?;
                self.active = None;
                if reply.len() != self.expected
                    && !(prefix && !reply.is_empty() && reply.len() < self.expected)
                {
                    return Err(SsResult::Io);
                }
                deliver(reply);
                Ok(())
            }
            Err(e) => {
                self.abort(manager, ticket)?;
                Err(e)
            }
        }
    }

    pub fn cancel<const N: usize>(&mut self, manager: &mut Manager<N>, ticket: Transaction) -> Ss {
        if self.expired == Some(ticket) {
            self.expired = None;
            return Err(SsResult::Timeout);
        }
        self.abort(manager, ticket)
    }

    pub fn revoke<const N: usize>(
        &mut self,
        manager: &mut Manager<N>,
        owner: Id,
        thread: Option<u8>,
    ) -> Ss {
        if thread.is_none() {
            self.port.forget_owner(owner);
        }
        if let Some(t) = self.active.filter(|t| matches(*t, owner, thread)) {
            self.abort(manager, t)?;
        }
        if self.expired.is_some_and(|t| matches(t, owner, thread)) {
            self.expired = None;
        }
        Ok(())
    }

    pub fn pending(&self, owner: Id, thread: Option<u8>) -> bool {
        self.active.is_some_and(|t| matches(t, owner, thread))
            || self.expired.is_some_and(|t| matches(t, owner, thread))
    }
}

#[cfg(test)]
mod tests;

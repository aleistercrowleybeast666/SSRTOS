//! Device arbitration independent of the peripheral register layout.
#![no_std]
#![forbid(unsafe_code)]
pub mod adc;
pub mod bus;
pub mod can;
pub mod dma;
pub mod media;
pub mod sector;
pub mod uart;
use ss_core::{Id, Ss, SsResult, Tick, Timeout, MAX_INTERVAL};
use ss_kernel::protection::{Capability, DMA, READ, WRITE};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Operation {
    PinRead,
    PinWrite,
    UartTx,
    UartRx,
    SpiByte,
    SpiWord,
    I2cRead,
    I2cWrite,
    CanSend,
    CanReceive,
    Pwm,
    Adc,
    Dac,
    Timer,
    FlashRead,
    SdCommand,
    SdRead,
    UartDma,
    QspiIdentify,
}
impl Operation {
    pub const fn rights(self) -> u8 {
        match self {
            Self::PinRead
            | Self::UartRx
            | Self::I2cRead
            | Self::Adc
            | Self::Timer
            | Self::QspiIdentify
            | Self::SdRead
            | Self::FlashRead
            | Self::CanReceive => READ,
            Self::SpiByte | Self::SpiWord | Self::SdCommand => READ | WRITE,
            Self::UartDma => WRITE | DMA,
            _ => WRITE,
        }
    }
}
#[derive(Clone, Copy, Debug)]
pub struct Request {
    pub device: Id,
    pub op: Operation,
    pub endpoint: u32,
    pub value: u32,
}

/// Operations for a timer with routed outputs disabled. A command carries
/// exactly one required privilege and never contains a raw register address.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum TimerCommand {
    Configure(u32),
    Run(bool),
    Reset,
    Query(u32),
}

impl TimerCommand {
    pub const fn rights(self) -> u8 {
        use ss_kernel::protection::{CONFIGURE, MANAGE, RESET};
        match self {
            Self::Configure(_) => CONFIGURE,
            Self::Run(_) => MANAGE,
            Self::Reset => RESET,
            Self::Query(_) => READ,
        }
    }
}

pub trait Backend {
    fn transfer(&mut self, request: Request) -> Ss<u32>;
}
pub fn authorize(grants: &[Capability], owner: Id, r: Request) -> Ss {
    let last = match r.op {
        Operation::FlashRead => r.endpoint.checked_add(3).ok_or(SsResult::Invalid)?,
        _ => r.endpoint,
    };
    if grants.iter().any(|c| {
        (r.op != Operation::SdRead || (c.exclusive && c.rights == READ))
            && c.check(owner, r.device, r.op.rights(), r.endpoint, last)
                .is_ok()
    }) {
        Ok(())
    } else {
        Err(SsResult::Denied)
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Transaction {
    pub owner: Id,
    pub device: Id,
    pub generation: u32,
    pub thread: u8,
}
#[derive(Clone, Copy)]
enum State {
    Idle,
    InFlight(Transaction, Timeout),
    Quarantined(Transaction),
    // PIO with no user-memory references. Permanently unavailable until reset.
    Isolated,
}
#[derive(Clone, Copy)]
struct Slot {
    generation: u32,
    state: State,
}

pub struct Manager<const N: usize> {
    slots: [Slot; N],
}
impl<const N: usize> Default for Manager<N> {
    fn default() -> Self {
        Self::new()
    }
}
impl<const N: usize> Manager<N> {
    pub const fn new() -> Self {
        Self {
            slots: [Slot {
                generation: 0,
                state: State::Idle,
            }; N],
        }
    }
    pub fn check_timer(
        &self,
        grants: &[Capability],
        owner: Id,
        device: Id,
        command: TimerCommand,
    ) -> Ss {
        if !grants
            .iter()
            .any(|c| c.check(owner, device, command.rights(), 0, 0).is_ok())
        {
            return Err(SsResult::Denied);
        }
        self.check_idle(device)
    }

    fn check_idle(&self, device: Id) -> Ss {
        let slot = self.slots.get(device as usize).ok_or(SsResult::Invalid)?;
        if matches!(slot.state, State::Idle) {
            Ok(())
        } else {
            Err(SsResult::Busy)
        }
    }

    pub fn execute<B: Backend>(
        &self,
        backend: &mut B,
        grants: &[Capability],
        owner: Id,
        r: Request,
    ) -> Ss<u32> {
        self.check_transfer(grants, owner, r)?;
        backend.transfer(r)
    }
    /// All synchronous transfers, including stack-copied payloads, require
    /// the same endpoint permission and an idle device. The caller keeps
    /// the dispatch critical section until the transfer is submitted.
    pub fn check_transfer(&self, grants: &[Capability], owner: Id, r: Request) -> Ss {
        authorize(grants, owner, r)?;
        self.check_idle(r.device)?;
        if matches!(r.op, Operation::UartDma | Operation::SdRead) {
            return Err(SsResult::Invalid);
        }
        Ok(())
    }
    /// UART only. The caller has selected the non-DMA direction from a
    /// verified static route. Do not allow a bit of I/O on a quarantined
    /// device, another application's transfer or an unowned endpoint.
    pub fn check_uart_peer(&self, grants: &[Capability], owner: Id, r: Request) -> Ss {
        if r.endpoint != 0 || !matches!(r.op, Operation::UartTx | Operation::UartRx) {
            return Err(SsResult::Invalid);
        }
        if !grants
            .iter()
            .any(|g| g.exclusive && g.check(owner, r.device, r.op.rights() | DMA, 0, 0).is_ok())
        {
            return Err(SsResult::Denied);
        }
        match self
            .slots
            .get(r.device as usize)
            .ok_or(SsResult::Invalid)?
            .state
        {
            State::Idle => Ok(()),
            State::InFlight(t, _) if t.owner == owner => Ok(()),
            _ => Err(SsResult::Busy),
        }
    }
    pub fn begin(
        &mut self,
        grants: &[Capability],
        owner: Id,
        thread: u8,
        r: Request,
        now: Tick,
        timeout: Tick,
    ) -> Ss<Transaction> {
        if timeout == 0
            || timeout > MAX_INTERVAL
            || !matches!(r.op, Operation::UartDma | Operation::SdRead)
        {
            return Err(SsResult::Invalid);
        }
        authorize(grants, owner, r)?;
        self.reserve(owner, thread, r.device, now, timeout)
    }

    // Callers authorize the complete operation before testing occupancy.
    fn reserve(
        &mut self,
        owner: Id,
        thread: u8,
        device: Id,
        now: Tick,
        timeout: Tick,
    ) -> Ss<Transaction> {
        let until = Timeout::after(now, timeout)?;
        let slot = self
            .slots
            .get_mut(device as usize)
            .ok_or(SsResult::Invalid)?;
        if !matches!(slot.state, State::Idle) {
            return Err(SsResult::Busy);
        }
        slot.generation = slot.generation.checked_add(1).ok_or(SsResult::Exhausted)?;
        let token = Transaction {
            owner,
            device,
            generation: slot.generation,
            thread,
        };
        slot.state = State::InFlight(token, until);
        Ok(token)
    }
    fn live(&self, t: Transaction) -> bool {
        self.slots
            .get(t.device as usize)
            .is_some_and(|s| matches!(s.state, State::InFlight(active, _) if active == t))
    }

    pub fn expired(&self, t: Transaction, now: Tick) -> Ss<bool> {
        match self
            .slots
            .get(t.device as usize)
            .ok_or(SsResult::Invalid)?
            .state
        {
            State::InFlight(ticket, until) if ticket == t => Ok(until.due(now)),
            State::Quarantined(ticket) if ticket == t => Err(SsResult::Fault),
            _ => Err(SsResult::Stale),
        }
    }
    pub fn finish(&mut self, t: Transaction, confirmed_idle: bool) -> Ss {
        let slot = self
            .slots
            .get_mut(t.device as usize)
            .ok_or(SsResult::Invalid)?;
        match slot.state {
            State::InFlight(ticket, _) | State::Quarantined(ticket) if ticket == t => {
                if !confirmed_idle {
                    slot.state = State::Quarantined(t);
                    return Err(SsResult::Busy);
                }
                slot.state = State::Idle;
                Ok(())
            }
            _ => Err(SsResult::Stale),
        }
    }
    pub fn active(&self, owner: Id) -> bool {
        self.busy(owner, None)
    }
    pub fn busy(&self, owner: Id, thread: Option<u8>) -> bool {
        self.slots.iter().any(|s| match s.state {
            State::InFlight(t, _) | State::Quarantined(t) => {
                t.owner == owner && thread.is_none_or(|id| id == t.thread)
            }
            State::Idle | State::Isolated => false,
        })
    }
}

/// A device may have multiple ranges. A missing grant or a shared or
/// conflicting entry must never authorize a controller-wide reset.
pub fn exclusive_owner(grants: &[Capability], owner: Id, device: Id) -> bool {
    let mut found = false;
    for grant in grants.iter().filter(|g| g.device == device) {
        if grant.owner != owner || !grant.exclusive {
            return false;
        }
        found = true;
    }
    found
}

#[cfg(test)]
mod tests {
    use super::*;
    const GRANTS: [Capability; 1] = [Capability {
        owner: 1,
        device: 0,
        rights: WRITE | DMA,
        first: 0,
        last: 0,
        exclusive: true,
    }];
    const TX: Request = Request {
        device: 0,
        op: Operation::UartDma,
        endpoint: 0,
        value: 1,
    };
    #[test]
    fn uart_peer_requires_exclusive_direction_and_rejects_quarantine() {
        let mut m = Manager::<1>::new();
        let rx = Request {
            op: Operation::UartRx,
            ..TX
        };
        let grants = [Capability {
            rights: READ | WRITE | DMA,
            ..GRANTS[0]
        }];
        assert_eq!(m.check_uart_peer(&grants, 1, TX), Err(SsResult::Invalid));
        assert_eq!(
            m.check_uart_peer(&grants, 1, Request { endpoint: 1, ..rx }),
            Err(SsResult::Invalid)
        );
        assert_eq!(m.check_uart_peer(&GRANTS, 1, rx), Err(SsResult::Denied));
        for grant in [
            Capability {
                rights: READ,
                ..grants[0]
            },
            Capability {
                exclusive: false,
                ..grants[0]
            },
        ] {
            assert_eq!(m.check_uart_peer(&[grant], 1, rx), Err(SsResult::Denied));
        }
        let t = m.begin(&grants, 1, 1, TX, 0, 1).unwrap();
        assert_eq!(m.check_transfer(&grants, 1, rx), Err(SsResult::Busy));
        m.check_uart_peer(&grants, 1, rx).unwrap();
        assert_eq!(
            m.check_uart_peer(
                &[Capability {
                    owner: 2,
                    ..grants[0]
                }],
                2,
                rx
            ),
            Err(SsResult::Busy)
        );
        assert_eq!(m.finish(t, false), Err(SsResult::Busy));
        assert_eq!(m.check_uart_peer(&grants, 1, rx), Err(SsResult::Busy));
        m.finish(t, true).unwrap();
        m.check_uart_peer(&grants, 1, rx).unwrap();
        m.slots[0].state = State::Isolated;
        assert_eq!(m.check_uart_peer(&grants, 1, rx), Err(SsResult::Busy));
    }
    #[test]
    fn controller_reset_requires_all_ranges_exclusive_to_one_application() {
        let grant = GRANTS[0];
        let range = Capability {
            first: 1,
            last: 1,
            ..grant
        };
        let shared = Capability {
            exclusive: false,
            ..grant
        };
        let other = Capability { owner: 2, ..grant };
        let unrelated = Capability {
            device: 1,
            ..shared
        };
        assert!(!exclusive_owner(&[], 1, 0));
        assert!(!exclusive_owner(&[grant], 1, 1));
        assert!(!exclusive_owner(&[grant], 2, 0));
        assert!(!exclusive_owner(&[shared], 1, 0));
        assert!(!exclusive_owner(&[grant, shared], 1, 0));
        assert!(!exclusive_owner(&[other, grant], 1, 0));
        assert!(exclusive_owner(&[grant, unrelated, range], 1, 0));
    }

    #[test]
    fn timer_privileges_are_independent() {
        use ss_kernel::protection::{CONFIGURE, MANAGE, RESET};
        use TimerCommand::*;
        let mut manager = Manager::<1>::new();
        for (op, right) in [
            (Configure(1000), CONFIGURE),
            (Run(true), MANAGE),
            (Run(false), MANAGE),
            (Reset, RESET),
            (Query(3), READ),
        ] {
            for rights in 0..=63 {
                for exclusive in [false, true] {
                    let grant = Capability {
                        owner: 1,
                        device: 0,
                        rights,
                        first: 0,
                        last: 0,
                        exclusive,
                    };
                    let ok = rights & right != 0 && (exclusive || right == READ);
                    let checked = manager.check_timer(&[grant], 1, 0, op);
                    assert_eq!(checked, if ok { Ok(()) } else { Err(SsResult::Denied) });
                    assert_eq!(
                        manager.check_timer(&[grant], 2, 0, op),
                        Err(SsResult::Denied)
                    );
                    assert_eq!(
                        manager.check_timer(&[grant], 1, 1, op),
                        Err(SsResult::Denied)
                    );
                }
            }
        }
        let token = manager.begin(&GRANTS, 1, 0, TX, 0, 10).unwrap();
        let exclusive = Capability {
            rights: MANAGE,
            first: 0,
            last: 0,
            ..GRANTS[0]
        };
        assert_eq!(
            manager.check_timer(&[exclusive], 1, 0, Run(true)),
            Err(SsResult::Busy)
        );
        manager.finish(token, true).unwrap();
        assert_eq!(manager.check_timer(&[exclusive], 1, 0, Run(true)), Ok(()));
    }

    #[test]
    fn stale_completion_cannot_release_new_transaction() {
        let mut m = Manager::<1>::new();
        assert_eq!(m.begin(&GRANTS, 2, 0, TX, 0, 1), Err(SsResult::Denied));
        let t = m.begin(&GRANTS, 1, 0, TX, u32::MAX, 2).unwrap();
        assert_eq!(m.begin(&GRANTS, 1, 1, TX, 0, 1), Err(SsResult::Busy));
        assert_eq!(m.expired(t, 0), Ok(false));
        assert_eq!(m.expired(t, 1), Ok(true));
        assert_eq!(m.finish(t, false), Err(SsResult::Busy));
        assert!(m.active(1));
        assert_eq!(m.expired(t, 1), Err(SsResult::Fault));
        assert!(m.busy(1, Some(0)));
        assert!(!m.busy(1, Some(1)));
        assert!(!m.busy(2, None));
        m.finish(t, true).unwrap();
        let new = m.begin(&GRANTS, 1, 2, TX, 2, 5).unwrap();
        assert_eq!(m.finish(t, true), Err(SsResult::Stale));
        assert!(m.active(1));
        m.finish(new, true).unwrap();
    }
    #[test]
    fn scope_covers_complete_access() {
        assert_eq!(
            authorize(
                &GRANTS,
                1,
                Request {
                    op: Operation::PinWrite,
                    endpoint: 1,
                    ..TX
                }
            ),
            Err(SsResult::Denied)
        );
        assert_eq!(
            authorize(
                &GRANTS,
                1,
                Request {
                    op: Operation::SpiByte,
                    ..TX
                }
            ),
            Err(SsResult::Denied)
        );
        assert_eq!(
            authorize(
                &GRANTS,
                1,
                Request {
                    op: Operation::FlashRead,
                    endpoint: u32::MAX,
                    ..TX
                }
            ),
            Err(SsResult::Invalid)
        );
    }
}

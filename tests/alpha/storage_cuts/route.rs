use crate::bus::{Bus, Controller, VALUE};
use crate::plan::Poll;
use ss_core::{Ss, SsResult, Tick};
use ss_driver::media::{Call, Command, Hardware, Phase, Request, Service};
use ss_driver::Manager;
use ss_kernel::protection::{Capability, READ, WRITE};

pub type Slots = Manager<2>;
pub const HZ: Tick = 1000;
pub const START: Tick = Tick::MAX - 11;
pub const WAIT: Ss = Err(SsResult::WouldBlock);
pub const DEADLINE: Tick = START.wrapping_add(2 * HZ);

pub fn at(index: usize) -> Tick {
    let offset = 4 + 2 * index as u32;
    assert!(offset < 2 * HZ);
    START.wrapping_add(offset)
}

pub struct Route<H, const N: usize> {
    pub bus: Bus,
    pub service: Service<H, N>,
    pub controller: Controller,
    pub request: Request,
    pub grant: Capability,
    pub writable: bool,
}

impl<H: Hardware<N>, const N: usize> Route<H, N> {
    pub fn new(
        controller: Controller,
        bus: Bus,
        hardware: H,
        command: Command,
        device: u16,
        owner: u16,
    ) -> Self {
        let endpoint = controller.sector();
        let grant = Capability {
            owner,
            device,
            rights: READ | WRITE,
            first: endpoint,
            last: endpoint,
            exclusive: true,
        };
        let request = Request {
            owner,
            thread: 4,
            device,
            command,
            address: controller.address(),
        };
        Self {
            bus,
            controller,
            service: Service::new(hardware, HZ),
            request,
            grant,
            writable: true,
        }
    }

    pub fn call(&mut self, m: &mut Slots, phase: Phase, now: Tick, read: bool) -> Ss {
        self.checked(
            m,
            phase,
            now,
            read,
            self.writable,
            phase == Phase::Start && self.request.command == Command::Program,
        )
    }

    pub fn checked(
        &mut self,
        m: &mut Slots,
        phase: Phase,
        now: Tick,
        read: bool,
        writable: bool,
        data: bool,
    ) -> Ss {
        let mut buf = [VALUE; N];
        let mut delivered = false;
        let request = self.request;
        let input = data.then_some(&buf);
        let result = self.service.call(
            m,
            &[self.grant],
            Call {
                request,
                phase,
                now,
                writable,
                input,
            },
            |bytes| {
                assert!(read && request.command == Command::Read, "early delivery");
                for (i, &b) in bytes.iter().enumerate() {
                    let expected = if N == 32 { 0x96 } else { (i / 32) as u8 };
                    assert_eq!(b, expected);
                }
                delivered = true;
            },
        );
        if input.is_some() {
            buf.fill(0xcd);
            std::hint::black_box(&buf);
        }
        assert_eq!(delivered, read);
        result
    }

    pub fn advance(&mut self, m: &mut Slots, step: &Poll, now: Tick, last: bool) {
        self.bus.begin();
        step.apply(self.controller, &self.bus);
        let before = self.bus.count();
        let result = self.call(
            m,
            Phase::Poll,
            now,
            last && self.request.command == Command::Read,
        );
        assert_eq!(result, if last { Ok(()) } else { WAIT }, "{step:?}");
        // A fixture sanity check on I/O count, not a time bound.
        assert!(self.bus.count() - before <= 48, "unexpected polling growth");
        step.check(self.controller, &self.bus);
        self.bus.begin();
    }

    pub fn finish(&mut self, m: &mut Slots, steps: &[Poll], start: Tick) {
        for (i, step) in steps.iter().enumerate() {
            self.advance(
                m,
                step,
                start.wrapping_add(4 + 2 * i as u32),
                i + 1 == steps.len(),
            );
        }
        assert!(!self.service.pending(self.request.owner, None));
        assert!(!m.active(self.request.owner));
    }

    pub fn foreign(&mut self, m: &mut Slots, now: Tick) {
        let saved = self.request;
        let count = self.bus.count();
        assert!(!self.service.pending(7, None));
        self.service.revoke(m, 7, None).unwrap();
        self.request.owner = 7;
        assert_eq!(
            self.call(m, Phase::Cancel, now, false),
            Err(SsResult::Denied)
        );
        self.request = saved;
        self.request.thread += 1;
        assert_eq!(self.call(m, Phase::Poll, now, false), Err(SsResult::Stale));
        assert_eq!(
            self.call(m, Phase::Cancel, now, false),
            Err(SsResult::Stale)
        );
        self.service
            .revoke(m, saved.owner, Some(self.request.thread))
            .unwrap();
        assert!(self.service.pending(saved.owner, Some(saved.thread)));
        self.request = saved;
        assert_eq!(self.call(m, Phase::Start, now, false), Err(SsResult::Busy));
        self.request.address = 0;
        assert_eq!(
            self.call(m, Phase::Start, now, false),
            Err(SsResult::Denied)
        );
        self.request = saved;
        assert_eq!(self.bus.count(), count);
    }
}

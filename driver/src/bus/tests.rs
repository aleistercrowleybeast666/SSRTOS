use super::*;

const OP: Transfer = Transfer {
    bus: Bus::I2c,
    owner: 1,
    thread: 2,
    device: 0,
    endpoint: 0x48,
    receive: 2,
    timeout: 5,
};
const GRANT: Capability = Capability {
    owner: 1,
    device: 0,
    first: 0x48,
    last: 0x49,
    rights: READ | WRITE,
    exclusive: true,
};

#[derive(Default)]
struct Mock {
    dma: bool,
    scan: Option<u32>,
    starts: u8,
    steps: u8,
    aborts: u8,
    stuck: bool,
    fail_start: bool,
    fail_step: bool,
}

impl Port for Mock {
    fn scan_channels(&self, _: Id) -> Option<u32> {
        self.scan
    }
    fn dma_for(&self, _: Id) -> bool {
        self.dma
    }
    fn idle_prefix(&self) -> bool {
        self.dma
    }
    fn start(&mut self, _: Transfer, _: &[u8]) -> Ss {
        self.starts += 1;
        self.steps = 0;
        if self.fail_start {
            Err(SsResult::Busy)
        } else {
            Ok(())
        }
    }
    fn step(&mut self) -> Ss<Option<&[u8]>> {
        self.steps += 1;
        if self.fail_step {
            Err(SsResult::Io)
        } else if self.steps == 1 {
            Ok(None)
        } else {
            Ok(Some(&[7, 9]))
        }
    }
    fn abort(&mut self) -> Ss {
        self.aborts += 1;
        if self.stuck {
            Err(SsResult::Fault)
        } else {
            Ok(())
        }
    }
}

#[test]
fn dma_requires_both_data_and_dma_rights_then_allows_short_idle_reply() {
    let mut s = Service::new(
        Mock {
            dma: true,
            ..Mock::default()
        },
        10,
    );
    let mut m = Manager::<1>::new();
    let op = Transfer {
        bus: Bus::Uart,
        endpoint: 0,
        receive: 5,
        ..OP
    };
    let grant = Capability {
        first: 0,
        last: 0,
        rights: READ | WRITE | crate::DMA,
        ..GRANT
    };
    for missing in [READ, WRITE, crate::DMA] {
        let g = Capability {
            rights: grant.rights & !missing,
            ..grant
        };
        assert_eq!(s.start(&mut m, &[g], op, &[1], 1), Err(SsResult::Denied));
    }
    assert_eq!(s.port.starts, 0);
    let generation = s.start(&mut m, &[grant], op, &[1], 1).unwrap();
    let tx = Transaction {
        owner: 1,
        thread: 2,
        device: 0,
        generation,
    };
    assert_eq!(
        s.poll(&mut m, tx, 2, |_| panic!()),
        Err(SsResult::WouldBlock)
    );
    s.poll(&mut m, tx, 3, |data| assert_eq!(data, [7, 9]))
        .unwrap();
    assert_eq!(s.poll(&mut m, tx, 3, |_| panic!()), Err(SsResult::Stale));
}
#[test]
fn partially_started_dma_is_quarantined_on_unconfirmed_stop() {
    let mut s = Service::new(
        Mock {
            dma: true,
            fail_start: true,
            stuck: true,
            ..Mock::default()
        },
        10,
    );
    let mut m = Manager::<1>::new();
    let grant = Capability {
        rights: GRANT.rights | crate::DMA,
        ..GRANT
    };
    assert_eq!(s.start(&mut m, &[grant], OP, &[1], 1), Err(SsResult::Busy));
    assert!(m.active(1) && s.pending(1, None));
    assert_eq!(s.start(&mut m, &[grant], OP, &[1], 2), Err(SsResult::Busy));
    assert_eq!(s.port.starts, 1);
    s.port.stuck = false;
    s.revoke(&mut m, 1, None).unwrap();
    assert!(!m.active(1) && !s.pending(1, None));
}

#[test]
fn adc_authorizes_all_ranks_before_start() {
    let mut s = Service::new(
        Mock {
            dma: true,
            scan: Some(1 << 19 | 1 << 9),
            ..Mock::default()
        },
        10,
    );
    let mut m = Manager::<1>::new();
    let op = Transfer {
        bus: Bus::Adc,
        endpoint: 0,
        receive: 4,
        ..OP
    };
    let g = Capability {
        first: 9,
        last: 9,
        rights: READ | crate::DMA,
        ..GRANT
    };
    let v = Capability {
        first: 19,
        last: 19,
        ..g
    };
    for invalid in [
        g,
        Capability {
            exclusive: false,
            ..v
        },
        Capability { rights: READ, ..v },
    ] {
        assert_eq!(
            s.start(&mut m, &[g, invalid], op, &[], 0),
            Err(SsResult::Denied)
        );
    }
    assert_eq!(
        s.start(&mut m, &[g, v], Transfer { receive: 2, ..op }, &[], 0),
        Err(SsResult::Invalid)
    );
    assert_eq!(s.port.starts, 0);
    s.start(&mut m, &[g, v], op, &[], 0).unwrap();
}

fn submit(s: &mut Service<Mock>, m: &mut Manager<1>, now: u32) -> Transaction {
    Transaction {
        owner: OP.owner,
        device: OP.device,
        thread: OP.thread,
        generation: s.start(m, &[GRANT], OP, &[2, 1], now).unwrap(),
    }
}

#[test]
fn direction_and_endpoint_checks_precede_any_peripheral_activity() {
    let mut s = Service::new(Mock::default(), 10);
    let mut m = Manager::<1>::new();
    for op in [
        Transfer { receive: 65, ..OP },
        Transfer {
            endpoint: 0x78,
            ..OP
        },
        Transfer { endpoint: 7, ..OP },
        Transfer { timeout: 0, ..OP },
        Transfer { timeout: 11, ..OP },
        Transfer {
            bus: Bus::Spi,
            ..OP
        },
    ] {
        assert_eq!(
            s.start(&mut m, &[GRANT], op, &[0, 1], 0),
            Err(SsResult::Invalid)
        );
    }
    assert_eq!(
        s.start(&mut m, &[GRANT], OP, &[0; 65], 0),
        Err(SsResult::Invalid)
    );
    let read = Capability {
        rights: READ,
        ..GRANT
    };
    let write = Capability {
        rights: WRITE,
        ..GRANT
    };
    for grant in [
        read,
        write,
        Capability {
            first: 0x49,
            ..GRANT
        },
        Capability { owner: 0, ..GRANT },
    ] {
        assert_eq!(
            s.start(&mut m, &[grant], OP, &[1], 0),
            Err(SsResult::Denied)
        );
    }
    assert_eq!(s.port.starts, 0);
    let old = submit(&mut s, &mut m, 0);
    assert_eq!(s.start(&mut m, &[read], OP, &[0], 0), Err(SsResult::Denied));
    assert_eq!(s.start(&mut m, &[GRANT], OP, &[0], 0), Err(SsResult::Busy));
    s.cancel(&mut m, old).unwrap();
    assert!(s.start(&mut m, &[read], OP, &[], 0).is_ok());
    s.revoke(&mut m, 1, None).unwrap();
    assert!(s
        .start(&mut m, &[write], Transfer { receive: 0, ..OP }, &[0; 64], 0)
        .is_ok());
}

#[test]
fn stale_or_foreign_tickets_cannot_drive_or_cancel_a_transfer() {
    let mut s = Service::new(Mock::default(), 5);
    let mut m = Manager::<1>::new();
    let first = submit(&mut s, &mut m, 1);
    for invalid in [
        Transaction { owner: 0, ..first },
        Transaction { thread: 1, ..first },
        Transaction { device: 1, ..first },
        Transaction {
            generation: 0,
            ..first
        },
    ] {
        assert_eq!(
            s.poll(&mut m, invalid, 2, |_| panic!()),
            Err(SsResult::Stale)
        );
        assert_eq!(s.cancel(&mut m, invalid), Err(SsResult::Stale));
    }
    assert_eq!((s.port.steps, s.port.aborts), (0, 0));
    assert_eq!(
        s.poll(&mut m, first, 2, |_| panic!()),
        Err(SsResult::WouldBlock)
    );
    s.poll(&mut m, first, 3, |r| assert_eq!(r, [7, 9])).unwrap();
    assert_eq!(s.poll(&mut m, first, 3, |_| panic!()), Err(SsResult::Stale));
    let new = submit(&mut s, &mut m, 4);
    assert_ne!(first, new);
    assert_eq!(s.cancel(&mut m, first), Err(SsResult::Stale));
    s.revoke(&mut m, 1, Some(0)).unwrap();
    assert!(m.active(1));
    s.revoke(&mut m, 1, Some(2)).unwrap();
    assert_eq!(s.port.aborts, 1);
    assert!(!m.active(1));
}

#[test]
fn abandoned_transfer_expires_across_wrap_and_reports_once() {
    let mut s = Service::new(Mock::default(), 5);
    let mut m = Manager::<1>::new();
    let first = submit(&mut s, &mut m, u32::MAX - 2);
    s.tick(&mut m, 1);
    assert!(m.active(1));
    s.tick(&mut m, 2);
    assert!(!m.active(1));
    assert!(s.pending(1, None));
    let next = submit(&mut s, &mut m, 3);
    assert_eq!(
        s.poll(&mut m, first, 4, |_| panic!()),
        Err(SsResult::Timeout)
    );
    assert_eq!(s.cancel(&mut m, first), Err(SsResult::Stale));
    assert_eq!(
        s.poll(&mut m, next, 8, |_| panic!()),
        Err(SsResult::Timeout)
    );
    assert_eq!(s.port.aborts, 2);
    assert!(!s.pending(1, None));
    let third = submit(&mut s, &mut m, 9);
    s.tick(&mut m, 14);
    s.revoke(&mut m, 1, None).unwrap();
    assert!(!s.pending(1, None));
    assert_eq!(s.cancel(&mut m, third), Err(SsResult::Stale));
}

#[test]
fn dirty_stop_retains_ownership_and_failed_starts_never_advance_hardware() {
    let mut s = Service::new(Mock::default(), 5);
    let mut m = Manager::<1>::new();
    s.port.fail_start = true;
    assert_eq!(s.start(&mut m, &[GRANT], OP, &[2], 0), Err(SsResult::Busy));
    assert!(!m.active(1));
    s.port.fail_start = false;
    s.port.fail_step = true;
    let t = submit(&mut s, &mut m, 0);
    assert_eq!(s.poll(&mut m, t, 1, |_| panic!()), Err(SsResult::Io));
    assert!(!s.pending(1, None));
    s.port.stuck = true;
    let t = submit(&mut s, &mut m, 2);
    s.tick(&mut m, 7);
    assert!(m.active(1));
    assert_eq!(s.poll(&mut m, t, 8, |_| panic!()), Err(SsResult::Fault));
    assert_eq!(s.revoke(&mut m, 1, None), Err(SsResult::Busy));
    assert!(s.pending(1, None));
    s.port.stuck = false;
    s.revoke(&mut m, 1, None).unwrap();
    assert!(!m.active(1));
}

#[test]
fn ordinary_bus_rights_or_shared_control_cannot_pulse_clock() {
    let mut s = Service::new(Mock::default(), 20);
    let mut m = Manager::<1>::new();
    let op = Transfer {
        bus: Bus::Recover,
        endpoint: 0,
        receive: 0,
        ..OP
    };
    let admin = Capability {
        first: 0,
        last: 0,
        rights: ss_kernel::protection::MANAGE,
        ..GRANT
    };
    for grant in [
        Capability {
            rights: READ | WRITE | crate::DMA,
            ..admin
        },
        Capability {
            exclusive: false,
            ..admin
        },
    ] {
        assert_eq!(s.start(&mut m, &[grant], op, &[], 0), Err(SsResult::Denied));
    }
    assert_eq!(s.port.starts, 0);
    let token = s.start(&mut m, &[admin], op, &[], 0).unwrap();
    s.tick(&mut m, 5);
    assert_eq!(
        s.cancel(
            &mut m,
            Transaction {
                owner: 1,
                device: 0,
                thread: 2,
                generation: token
            }
        ),
        Err(SsResult::Timeout)
    );
    assert_eq!(s.port.aborts, 1);
}

#[test]
fn spi_grants_cover_only_the_selected_endpoint_and_keep_one_controller_ticket() {
    let mut m = Manager::<1>::new();
    let mut s = Service::new(Mock::default(), 10);
    let grant = Capability {
        first: 1,
        last: 7,
        ..GRANT
    };
    let mut op = Transfer {
        bus: Bus::Spi,
        endpoint: 0,
        ..OP
    };
    assert_eq!(
        s.start(&mut m, &[grant], op, &[2, 3], 0),
        Err(SsResult::Denied)
    );
    op.endpoint = 8;
    assert_eq!(
        s.start(&mut m, &[grant], op, &[2, 3], 0),
        Err(SsResult::Invalid)
    );
    op.endpoint = 7;
    assert_eq!(s.port.starts, 0);
    let generation = s.start(&mut m, &[grant], op, &[2, 3], 0).unwrap();
    let ticket = Transaction {
        owner: op.owner,
        thread: op.thread,
        device: 0,
        generation,
    };
    op.endpoint = 1;
    assert_eq!(
        s.start(&mut m, &[grant], op, &[2, 3], 1),
        Err(SsResult::Busy)
    );
    s.tick(&mut m, 5);
    assert_eq!(s.port.aborts, 1);
    let next = s.start(&mut m, &[grant], op, &[2, 3], 6).unwrap();
    assert_ne!(next, generation);
    assert_eq!(s.cancel(&mut m, ticket), Err(SsResult::Timeout));
    assert_eq!(s.cancel(&mut m, ticket), Err(SsResult::Stale));
    assert_eq!(s.port.aborts, 1);
    s.cancel(
        &mut m,
        Transaction {
            generation: next,
            ..ticket
        },
    )
    .unwrap();
}

#[test]
fn irq_serial_preserves_grants_and_cannot_substitute_for_dma() {
    let grant = Capability {
        first: 0,
        last: 0,
        ..GRANT
    };
    let req = Transfer {
        bus: Bus::UartIrq,
        endpoint: 0,
        ..OP
    };
    for rights in [READ, WRITE] {
        let g = Capability { rights, ..grant };
        assert_eq!(
            req.authorize(&[g], 62, 10, false, None, false),
            Err(SsResult::Denied)
        );
    }
    assert!(req.authorize(&[grant], 62, 10, false, None, false).is_ok());
    assert_eq!(
        req.authorize(&[grant], 63, 10, false, None, false),
        Err(SsResult::Invalid)
    );
    assert_eq!(
        req.authorize(&[grant], 1, 10, true, None, false),
        Err(SsResult::Invalid)
    );
    let dma = Transfer {
        bus: Bus::Uart,
        ..req
    };
    assert_eq!(
        dma.authorize(&[grant], 1, 10, false, None, false),
        Err(SsResult::Invalid)
    );
}

#[test]
fn raster_requires_one_complete_exclusive_grant_and_quarantines_stuck_abort() {
    let cmd = Transfer {
        bus: Bus::Raster,
        endpoint: 0,
        receive: 0,
        ..OP
    };
    let grant = Capability {
        first: 0,
        last: 0,
        rights: READ | WRITE | crate::DMA,
        ..GRANT
    };
    let mut s = Service::new(
        Mock {
            stuck: true,
            ..Mock::default()
        },
        20,
    );
    let mut m = Manager::<1>::new();
    for g in [
        Capability {
            rights: READ | WRITE,
            ..grant
        },
        Capability {
            rights: READ | crate::DMA,
            ..grant
        },
        Capability {
            rights: WRITE | crate::DMA,
            ..grant
        },
        Capability {
            exclusive: false,
            ..grant
        },
        Capability { owner: 2, ..grant },
    ] {
        assert_eq!(
            s.start(&mut m, &[g], cmd, &[0; 16], 1),
            Err(SsResult::Denied)
        );
    }
    assert_eq!(s.port.starts, 0);
    let generation = s.start(&mut m, &[grant], cmd, &[0; 16], 1).unwrap();
    let ticket = Transaction {
        owner: 1,
        thread: 2,
        device: 0,
        generation,
    };
    s.tick(&mut m, 6);
    assert!(s.pending(1, None) && m.active(1));
    assert_eq!(
        s.poll(&mut m, ticket, 7, |_| panic!()),
        Err(SsResult::Fault)
    );
    assert_eq!(s.revoke(&mut m, 1, None), Err(SsResult::Busy));
    assert_eq!(
        s.start(&mut m, &[grant], cmd, &[0; 16], 8),
        Err(SsResult::Busy)
    );
    s.port.stuck = false;
    s.revoke(&mut m, 1, None).unwrap();
    assert_eq!(s.cancel(&mut m, ticket), Err(SsResult::Stale));
    assert_ne!(
        s.start(&mut m, &[grant], cmd, &[0; 16], 9).unwrap(),
        generation
    );
}

#[test]
fn spi_dma_one_wire_rights_are_directional_and_never_combine_grants() {
    let out = Capability {
        first: 0,
        last: 0,
        rights: WRITE | crate::DMA,
        ..GRANT
    };
    let input = Capability {
        rights: READ | crate::DMA,
        ..out
    };
    let op = Transfer {
        bus: Bus::Spi,
        endpoint: 0,
        receive: 2,
        ..OP
    };
    assert_eq!(
        op.authorize(&[out], 0, 10, true, None, false),
        Err(SsResult::Denied)
    );
    assert_eq!(op.authorize(&[input], 0, 10, true, None, false), Ok(()));
    assert_eq!(
        op.authorize(&[input, out], 2, 10, true, None, false),
        Err(SsResult::Denied)
    );
    let send = Transfer { receive: 0, ..op };
    assert_eq!(
        send.authorize(&[input], 2, 10, true, None, false),
        Err(SsResult::Denied)
    );
    assert_eq!(send.authorize(&[out], 2, 10, true, None, false), Ok(()));
    assert_eq!(
        send.authorize(&[out], 2, 10, false, None, false),
        Err(SsResult::Denied)
    );
}

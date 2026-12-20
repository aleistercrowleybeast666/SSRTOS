//! Host policy probes only. These do not observe an MPU or a DMA engine.
use ss_core::{Region, SsResult};
use ss_kernel::protection::*;

const CAP: Capability = Capability {
    owner: 1,
    device: 4,
    rights: READ | WRITE | DMA | CONFIGURE | MANAGE | RESET,
    first: 10,
    last: 20,
    exclusive: true,
};

#[test]
fn permission_decision_witnesses() {
    // Every rejection below changes one predicate of the stated decision.
    // A mask witness is a design-level pair, not compiler coverage.
    let cap = CAP;
    assert_eq!(cap.check(1, 4, READ, 10, 20), Ok(()));
    for (mask, first, last) in [(0, 10, 20), (READ, 11, 10), (64, 10, 20)] {
        assert_eq!(cap.check(1, 4, mask, first, last), Err(SsResult::Invalid));
    }
    for (owner, device, first, last) in [
        (2, 4, 10, 20),
        (1, 5, 10, 20),
        (1, 4, 9, 20),
        (1, 4, 10, 21),
    ] {
        assert_eq!(
            cap.check(owner, device, READ, first, last),
            Err(SsResult::Denied)
        );
    }
    let read_only = Capability {
        rights: READ,
        ..cap
    };
    assert_eq!(read_only.check(1, 4, WRITE, 10, 20), Err(SsResult::Denied));
    let shared = Capability {
        exclusive: false,
        ..cap
    };
    assert_eq!(cap.check(1, 4, RESET, 10, 20), Ok(()));
    assert_eq!(shared.check(1, 4, RESET, 10, 20), Err(SsResult::Denied));
    assert_eq!(shared.check(1, 4, READ, 10, 20), Ok(()));
}

#[test]
fn all_mask_pairs_match_an_independent_set_oracle() {
    let bits = [READ, WRITE, CONFIGURE, MANAGE, RESET, DMA];
    assert_eq!(bits, [1, 2, 4, 8, 16, 32]);
    for exclusive in [false, true] {
        for rights in 0u8..64 {
            let grant = Capability {
                exclusive,
                rights,
                ..CAP
            };
            for want in 0u8..=255 {
                let expected = if want == 0 || want >= 64 {
                    Err(SsResult::Invalid)
                } else if bits.iter().any(|bit| {
                    want & bit != 0
                        && (rights & bit == 0 || (!exclusive && [4, 8, 16].contains(bit)))
                }) {
                    Err(SsResult::Denied)
                } else {
                    Ok(())
                };
                assert_eq!(
                    grant.check(1, 4, want, 13, 13),
                    expected,
                    "{exclusive} {rights} {want}"
                );
            }
        }
    }
}

#[test]
fn closed_address_edges_match_widened_arithmetic() {
    let points = [
        0,
        1,
        15,
        31,
        32,
        33,
        0x1fff_ffff,
        0x2000_0000,
        0x3fff_ffff,
        0x4000_0000,
        0x7fff_ffff,
        0x8000_0000,
        u32::MAX - 31,
        u32::MAX - 1,
        u32::MAX,
    ];
    for base in points {
        for size in points {
            let region = Region { base, size };
            let limit = u64::from(base) + u64::from(size);
            let valid = size > 0 && limit <= (1u64 << 32);
            assert_eq!(region.valid(), valid);
            for address in points {
                for length in points {
                    let end = u64::from(address) + u64::from(length);
                    let inside = valid && length > 0 && address >= base && end <= limit;
                    assert_eq!(region.contains(address, length), inside);
                }
            }
        }
    }
}

#[test]
fn lease_denial_quarantine_and_exact_boundary() {
    let window = DmaWindow {
        private: Region {
            base: 0x2000_0000,
            size: 128,
        },
        reachable: Region {
            base: 0x2000_0020,
            size: 128,
        },
        cache_line: 32,
        coherent: false,
    };
    let req = DmaRequest {
        owner: 1,
        device: 4,
        endpoint: 10,
        address: 0x2000_0020,
        length: 32,
        device_writes_memory: true,
    };
    assert_eq!(window.check(&CAP, req), Ok(()));
    for address in [0x2000_0000, 0x2000_0080, 0xffff_ffe0] {
        assert_eq!(
            window.check(&CAP, DmaRequest { address, ..req }),
            Err(SsResult::Denied)
        );
    }
    assert_eq!(
        window.check(&CAP, DmaRequest { length: 0, ..req }),
        Err(SsResult::Denied)
    );
    for line in [0, 24] {
        assert_eq!(
            DmaWindow {
                cache_line: line,
                ..window
            }
            .check(&CAP, req),
            Err(SsResult::Invalid)
        );
    }
    for misaligned in [
        DmaRequest {
            address: req.address + 1,
            ..req
        },
        DmaRequest { length: 31, ..req },
    ] {
        assert_eq!(window.check(&CAP, misaligned), Err(SsResult::Invalid));
        assert_eq!(
            DmaWindow {
                coherent: true,
                ..window
            }
            .check(&CAP, misaligned),
            Ok(())
        );
    }
    let mut leases = DmaLeases::<2>::new();
    let adj = DmaRequest {
        address: req.address + 32,
        length: 64,
        ..req
    };
    assert_eq!(leases.start(0, &window, &CAP, req), Ok(()));
    assert_eq!(leases.start(1, &window, &CAP, adj), Ok(()));
    for _ in 0..3 {
        assert_eq!(leases.finish(0, 1, false), Err(SsResult::Busy));
        assert_eq!(leases.finish(1, 2, true), Err(SsResult::Denied));
        assert!(leases.busy(1));
    }
    assert_eq!(leases.finish(2, 1, true), Err(SsResult::Invalid));
    assert_eq!(leases.finish(1, 1, true), Ok(()));
    assert_eq!(leases.start(1, &window, &CAP, req), Err(SsResult::Busy));
    assert_eq!(leases.finish(0, 1, true), Ok(()));
    assert_eq!(leases.finish(0, 1, true), Err(SsResult::State));
    assert!(!leases.busy(1));
}

#[test]
fn fault_ring_preserves_all_fields_past_tick_wrap() {
    let mut log = FaultLog::<8>::new();
    assert!(matches!(log.get(0), Err(SsResult::Empty)));
    for n in 1u32..=17 {
        log.push(Fault {
            kind: n,
            app: n + 1,
            thread: n + 2,
            generation: n + 3,
            tick: (u32::MAX - 7).wrapping_add(n),
            pc: n + 5,
            sp: n + 6,
            status: n + 7,
            address: n + 8,
            exception_return: n + 9,
        });
    }
    for age in 0..8 {
        let f = log.get(age).unwrap();
        let n = 17 - age as u32;
        assert_eq!(
            [
                f.kind,
                f.app,
                f.thread,
                f.generation,
                f.tick,
                f.pc,
                f.sp,
                f.status,
                f.address,
                f.exception_return
            ],
            [
                n,
                n + 1,
                n + 2,
                n + 3,
                (u32::MAX - 7).wrapping_add(n),
                n + 5,
                n + 6,
                n + 7,
                n + 8,
                n + 9
            ]
        );
    }
    assert!(matches!(log.get(8), Err(SsResult::Invalid)));
    assert!(matches!(log.get(usize::MAX), Err(SsResult::Invalid)));
}

use ss_core::{Region, SsResult};
use ss_kernel::protection::*;

#[test]
fn region_size_alignment_and_xn() {
    let r = Region {
        base: 0x2000_0000,
        size: 0x4000,
    };
    let guard = MpuRegion::encode(r, Access::Guard).unwrap();
    assert_eq!(guard.rasr >> 24, 17);
    assert_eq!(MpuRegion::encode(r, Access::Data).unwrap().rasr >> 24, 19);
    assert_eq!(MpuRegion::encode(r, Access::Code).unwrap().rasr >> 24, 6);
    for (base, size) in [(0, 16), (0x2000_1000, 0x4000), (0x2000_0000, 3072)] {
        assert_eq!(
            MpuRegion::encode(Region { base, size }, Access::Data),
            Err(SsResult::Invalid)
        );
    }
}
#[test]
fn authority_and_dma_lifetime() {
    let p = Capability {
        owner: 1,
        device: 4,
        rights: READ | DMA | RESET,
        first: 2,
        last: 4,
        exclusive: false,
    };
    assert_eq!(p.check(1, 4, RESET, 2, 2), Err(SsResult::Denied));
    let w = DmaWindow {
        private: Region {
            base: 0x2000,
            size: 1024,
        },
        reachable: Region {
            base: 0x2200,
            size: 4096,
        },
        cache_line: 32,
        coherent: false,
    };
    let r = DmaRequest {
        owner: 1,
        device: 4,
        endpoint: 3,
        address: 0x2200,
        length: 64,
        device_writes_memory: true,
    };
    for bad in [
        DmaRequest { owner: 2, ..r },
        DmaRequest {
            address: 0x2000,
            ..r
        },
        DmaRequest { endpoint: 5, ..r },
        DmaRequest {
            length: u32::MAX,
            ..r
        },
        DmaRequest {
            device_writes_memory: false,
            ..r
        },
    ] {
        assert_eq!(w.check(&p, bad), Err(SsResult::Denied));
    }
    assert_eq!(
        w.check(&p, DmaRequest { length: 31, ..r }),
        Err(SsResult::Invalid)
    );
    let mut leases = DmaLeases::<2>::new();
    leases.start(0, &w, &p, r).unwrap();
    assert_eq!(leases.start(1, &w, &p, r), Err(SsResult::Busy));
    assert_eq!(leases.finish(0, 2, true), Err(SsResult::Denied));
    assert_eq!(leases.finish(0, 1, false), Err(SsResult::Busy));
    assert!(leases.busy(1));
    leases.finish(0, 1, true).unwrap();
    assert!(!leases.busy(1));
}
#[test]
fn fault_history_wraps_and_orders() {
    let mut f = FaultLog::<3>::new();
    assert!(f.get(0).is_err());
    for kind in 0..11 {
        f.push(Fault {
            kind,
            ..Fault::default()
        });
    }
    assert_eq!(f.get(0).unwrap().kind, 10);
    assert_eq!(f.get(2).unwrap().kind, 8);
    assert!(f.get(3).is_err());
}

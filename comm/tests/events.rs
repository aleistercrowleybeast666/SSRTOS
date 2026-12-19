use ss_comm::{EventLink, EventRoutes, Flags, Match};
use ss_core::SsResult;

const fn edge(source: u8, target: u8, mask: u32, bits: u32, all: bool) -> EventLink {
    EventLink {
        source,
        target,
        mask,
        bits,
        all: all as u16,
    }
}

#[test]
fn reject_bad_orders_and_ranges() {
    let first = edge(0, 1, 1, 2, false);
    for bad in [
        edge(1, 0, 1, 1, false),
        edge(2, 0, 1, 1, true),
        edge(1, 1, 1, 1, false),
        edge(1, 3, 1, 1, false),
        edge(3, 2, 1, 1, false),
        edge(1, 2, 0, 1, true),
        edge(1, 2, 1, 0, false),
        EventLink { all: 2, ..first },
    ] {
        assert!(matches!(
            EventRoutes::<3, 2>::new([first, bad]),
            Err(SsResult::Invalid)
        ));
    }
    assert!(EventRoutes::<0, 0>::new([]).is_err());
    assert!(EventRoutes::<257, 0>::new([]).is_err());
    assert!(EventRoutes::<2, 513>::new([first; 513]).is_err());
}

#[test]
fn fan_in_old_flags_repost_no_spurious_edges() {
    let routes = EventRoutes::<5, 5>::new([
        edge(4, 1, 3, 1, false),
        edge(4, 2, 2, 8, false),
        edge(1, 0, 1, 4, true),
        edge(2, 0, 8, 2, true),
        edge(0, 3, 6, 1 << 31, true),
    ])
    .unwrap();
    let mut flags = [Flags::new(); 5];
    let mut posted = [u32::MAX; 5];
    routes.post(&mut flags, &mut posted, 4, 1).unwrap();
    assert_eq!(posted, [4, 1, 0, 0, 1]);
    routes.post(&mut flags, &mut posted, 2, 8).unwrap();
    assert_eq!(posted, [2, 0, 8, 1 << 31, 0]);
    assert_eq!(flags[3].take(1 << 31, Match::Any, true), Ok(1 << 31));
    routes.post(&mut flags, &mut posted, 0, 8).unwrap();
    assert_eq!(posted, [8, 0, 0, 0, 0]);
    assert_eq!(flags[3].bits(), 0);
    routes.post(&mut flags, &mut posted, 4, 3).unwrap();
    assert_eq!(posted, [6, 1, 8, 1 << 31, 3]);
    assert_eq!(flags[0].take(6, Match::All, true), Ok(6));
    routes.post(&mut flags, &mut posted, 4, 1).unwrap();
    assert_eq!(posted, [4, 1, 0, 0, 1]);
    let saved = flags.map(|v| v.bits());
    assert_eq!(
        routes.post(&mut flags, &mut posted, 5, 1),
        Err(SsResult::Invalid)
    );
    assert_eq!(
        routes.post(&mut flags, &mut posted, 4, 0),
        Err(SsResult::Invalid)
    );
    assert_eq!(saved, flags.map(|v| v.bits()));
    assert_eq!(posted, [4, 1, 0, 0, 1]);
}

#[test]
fn longest_chain_without_recursion() {
    let links = core::array::from_fn(|i| edge(i as u8, (i + 1) as u8, 1, 1, false));
    let routes = EventRoutes::<256, 255>::new(links).unwrap();
    let mut flags = [Flags::new(); 256];
    let mut posted = [0; 256];
    routes.post(&mut flags, &mut posted, 0, 1).unwrap();
    assert_eq!(posted, [1; 256]);
    routes.post(&mut flags, &mut posted, 255, 1).unwrap();
    assert_eq!(posted[..255], [0; 255]);
    assert_eq!(posted[255], 1);
}

#[test]
fn compare_sequential_to_all_edges_at_once() {
    // Independent, simultaneous reference. The source value for each edge
    // is frozen through an entire iteration. A DAG of 8 nodes is stable
    // within 8 rounds regardless of the order used to scan the edges.
    let mut state = 0x4752_1831u32;
    let mut random = || {
        state = state.wrapping_mul(1664525).wrapping_add(1013904223);
        state ^ (state >> 13)
    };
    for _ in 0..128 {
        let map = [6u8, 1, 5, 3, 4, 0, 7, 2];
        let links: [EventLink; 28] = core::array::from_fn(|i| {
            let src = i / 4;
            let dst = src + 1 + random() as usize % (7 - src);
            edge(
                map[src],
                map[dst],
                1 + (random() % 31),
                1 + (random() % 31),
                random() & 1 != 0,
            )
        });
        let chain = EventRoutes::<8, 28>::new(links).unwrap();
        let mut flags = [Flags::new(); 8];
        let mut touched = [0; 8];
        for _ in 0..128 {
            let root = random() as usize % 8;
            let set = 1 + (random() % 31);
            let old = flags.map(|f| f.bits());
            let mut start = [0u32; 8];
            start[root] = set;
            let mut pending = start;
            for _ in 0..8 {
                let mut new = start;
                for link in links.iter().rev() {
                    let src = link.source as usize;
                    let hit = (pending[src] & link.mask).count_ones();
                    let latched = ((pending[src] | old[src]) & link.mask).count_ones();
                    if hit > 0 && (link.all == 0 || latched == link.mask.count_ones()) {
                        new[link.target as usize] |= link.bits;
                    }
                }
                pending = new;
            }
            chain.post(&mut flags, &mut touched, root, set).unwrap();
            assert_eq!(pending, touched);
            for (i, f) in flags.iter_mut().enumerate() {
                assert_eq!(f.bits(), old[i] | pending[i]);
                f.clear(random() & 31);
            }
        }
    }
}

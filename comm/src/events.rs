//! A topologically ordered, immutable program. The builder has already
//! separated applications. Each post is one bounded, indivisible transaction.
use crate::Flags;
use ss_core::{Ss, SsResult};

#[derive(Clone, Copy, Debug)]
#[repr(C)]
pub struct EventLink {
    pub source: u8,
    pub target: u8,
    pub all: u16,
    pub mask: u32,
    pub bits: u32,
}
const _: () = assert!(core::mem::size_of::<EventLink>() == 12);

/// E is the number of event objects, L is the number of edges. A transparent
/// representation lets the independent ELF checker read the active table.
#[repr(transparent)]
pub struct EventRoutes<const E: usize, const L: usize>([EventLink; L]);

impl<const E: usize, const L: usize> EventRoutes<E, L> {
    /// Evaluated once in a static initializer. A later link must not write to
    /// any earlier source, so all inputs have arrived before a source is read.
    pub const fn new(links: [EventLink; L]) -> Ss<Self> {
        if E == 0 || E > 256 || L > 512 {
            return Err(SsResult::Invalid);
        }
        let mut used = [false; E];
        let mut i = 0;
        while i < L {
            let edge = links[i];
            let src = edge.source as usize;
            let dst = edge.target as usize;
            if src >= E
                || dst >= E
                || src == dst
                || used[dst]
                || edge.all > 1
                || edge.mask == 0
                || edge.bits == 0
            {
                return Err(SsResult::Invalid);
            }
            used[src] = true;
            i += 1;
        }
        Ok(Self(links))
    }

    /// Each link needs a relevant post in *this* transaction. An All link
    /// may combine these bits with older, still-latched flags. Reposting an
    /// already set bit is intentional. Clear and consume never emit events.
    pub fn post(&self, flags: &mut [Flags; E], posted: &mut [u32; E], root: usize, set: u32) -> Ss {
        if root >= E || set == 0 {
            return Err(SsResult::Invalid);
        }
        posted.fill(0);
        posted[root] = set;
        flags[root].post(set);
        for link in &self.0 {
            let src = usize::from(link.source);
            if posted[src] & link.mask == 0 {
                continue;
            }
            if link.all != 0 && flags[src].bits() & link.mask != link.mask {
                continue;
            }
            let dst = usize::from(link.target);
            flags[dst].post(link.bits);
            posted[dst] |= link.bits;
        }
        Ok(())
    }
}

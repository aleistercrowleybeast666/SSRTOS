//! Script observations from the peripheral side. No access to private service or driver fields.
use crate::bus::{Bus, Controller, BLOCK, OFFSET, Q, VALUE};
use ss_driver::media::Command;
use std::ops::Range;

#[derive(Debug)]
pub enum Poll {
    SdIssue(u8, u32),
    SdReply(u8, u32),
    SdSend,
    SdReceive(u8),
    SdEnd,
    NorIssue(u8, Option<u32>),
    NorReply(Vec<u8>),
    NorDrain,
}

impl Poll {
    pub fn reply(&self) -> bool {
        matches!(self, Self::SdReply(..) | Self::NorReply(_))
    }
    pub fn can_error(&self) -> bool {
        !matches!(self, Self::SdIssue(..) | Self::NorIssue(..))
    }
    pub fn apply(&self, h: Controller, b: &Bus) {
        use Poll::*;
        let base = h.base();
        let status = match self {
            SdIssue(..) | NorIssue(..) => 0,
            SdReply(cmd, r) => {
                b.set(base + 0x10, u32::from(*cmd));
                b.set(base + 0x14, *r);
                if *cmd == 9 {
                    b.set(base + 0x18, 9 << 16);
                    b.set(base + 0x1c, 0x2020_0000);
                }
                if *cmd == 0 {
                    128
                } else {
                    64
                }
            }
            SdSend => 1 << 14,
            SdReceive(i) => {
                b.supply([u32::from_le_bytes([*i; 4]); 8]);
                if h == Controller::F407 {
                    1 << 21
                } else {
                    1 << 15
                }
            }
            SdEnd => {
                b.set(base + 0x30, 0);
                if h == Controller::F407 {
                    0x500
                } else {
                    0x100
                }
            }
            NorReply(bytes) => {
                b.supply(bytes.iter().copied().map(u32::from));
                2 | ((bytes.len() as u32) << 8)
            }
            NorDrain => 2,
        };
        b.set(h.status(), status);
    }

    pub fn check(&self, h: Controller, b: &Bus) {
        use Poll::*;
        if h != Controller::Nor {
            let base = h.base();
            let issued = b.written(base + 12);
            if let SdIssue(cmd, arg) = self {
                assert_eq!(issued.len(), 1);
                assert_eq!(issued[0] & 63, u32::from(*cmd));
                assert_eq!(b.written(base + 8), [*arg]);
            } else {
                assert!(issued.is_empty());
            }
            let words = b.written(base + 0x80);
            if matches!(self, SdSend) {
                assert_eq!(words, [u32::from_le_bytes([VALUE; 4]); 8]);
            } else {
                assert!(words.is_empty());
            }
            return;
        }
        let instructions = b.written(Q + 20);
        if let NorIssue(code, address) = self {
            assert_eq!(instructions.len(), 1);
            assert_eq!(instructions[0] & 255, u32::from(*code));
            assert_eq!(
                b.written(Q + 24),
                address.iter().copied().collect::<Vec<_>>()
            );
        } else {
            assert!(instructions.is_empty());
        }
        let programmed = b.written(Q + 32);
        if matches!(self, NorIssue(2, _)) {
            assert_eq!(programmed, [u32::from(VALUE); 32]);
        } else {
            assert!(programmed.is_empty());
        }
    }
}

pub struct Plan {
    pub warm: bool,
    pub polls: Vec<Poll>,
    // At entry to poll i, a write may already have affected the medium.
    // NOR includes the interval starting with WREN, before program/erase.
    pub unconfirmed: Range<usize>,
}

fn sd(cmd: Command) -> Plan {
    let mut polls = Vec::new();
    let rca = 1 << 16;
    for (op, arg, reply) in [
        (0, 0, 0),
        (8, 0x1aa, 0x1aa),
        (55, 0, 32),
        (41, 0x4030_0000, 0xff8000),
        (55, 0, 32),
        (41, 0x4030_0000, 0xc0ff_8000),
        (2, 0, 0),
        (3, 0, rca | 0x700),
        (9, rca, 0x4000_0000),
        (7, rca, 0x700),
        (13, rca, 0x900),
    ] {
        polls.push(Poll::SdIssue(op, arg));
        polls.push(Poll::SdReply(op, reply));
    }
    let mut unconfirmed = 0..0;
    if cmd == Command::Read {
        polls.push(Poll::SdIssue(17, BLOCK));
        polls.push(Poll::SdReply(17, 0x900));
        polls.extend((0..16).map(Poll::SdReceive));
        polls.push(Poll::SdEnd);
    } else {
        assert_eq!(cmd, Command::Program);
        polls.push(Poll::SdIssue(24, BLOCK));
        let issued = polls.len();
        polls.push(Poll::SdReply(24, 0x900));
        polls.extend((0..16).map(|_| Poll::SdSend));
        polls.push(Poll::SdEnd);
        for reply in [7 << 9, 0x900] {
            polls.push(Poll::SdIssue(13, rca));
            polls.push(Poll::SdReply(13, reply));
        }
        unconfirmed = issued..polls.len();
    }
    Plan {
        warm: false,
        polls,
        unconfirmed,
    }
}

fn transfer(polls: &mut Vec<Poll>, cmd: u8, address: Option<u32>, data: &[u8]) {
    polls.push(Poll::NorIssue(cmd, address));
    polls.push(Poll::NorReply(data.to_vec()));
    polls.push(Poll::NorDrain);
}
fn nor(cmd: Command) -> Plan {
    let mut polls = Vec::new();
    transfer(&mut polls, 5, None, &[0]);
    transfer(&mut polls, 0x9f, None, &[0xef, 0x40, 0x17]);
    if cmd == Command::Read {
        transfer(&mut polls, 3, Some(OFFSET), &[0x96; 32]);
        return Plan {
            warm: false,
            polls,
            unconfirmed: 0..0,
        };
    }
    transfer(&mut polls, 0x35, None, &[0]);
    if cmd == Command::Program {
        transfer(&mut polls, 3, Some(OFFSET), &[255; 32]);
    }
    let enabled = polls.len() + 1;
    transfer(&mut polls, 6, None, &[]);
    transfer(&mut polls, 5, None, &[2]);
    let op = if cmd == Command::Program { 2 } else { 0x20 };
    transfer(&mut polls, op, Some(OFFSET), &[]);
    transfer(&mut polls, 5, None, &[1]);
    transfer(&mut polls, 5, None, &[0]);
    let confirmed = polls.len();
    if cmd == Command::Program {
        transfer(&mut polls, 3, Some(OFFSET), &[VALUE; 32]);
    } else {
        for index in 0..128 {
            transfer(&mut polls, 3, Some(OFFSET + 32 * index), &[255; 32]);
        }
    }
    Plan {
        warm: false,
        polls,
        unconfirmed: enabled..confirmed,
    }
}

pub fn plan(h: Controller, cmd: Command) -> Plan {
    if h == Controller::Nor {
        nor(cmd)
    } else {
        sd(cmd)
    }
}

pub fn warm_sd(cmd: Command) -> Plan {
    let mut path = sd(cmd);
    path.warm = true;
    let start = path
        .polls
        .iter()
        .position(|p| matches!(p, Poll::SdIssue(13, _)))
        .unwrap();
    path.polls.drain(..start);
    if !path.unconfirmed.is_empty() {
        path.unconfirmed = path.unconfirmed.start - start..path.unconfirmed.end - start;
    }
    path
}

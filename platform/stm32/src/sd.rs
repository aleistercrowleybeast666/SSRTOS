//! One block at a time in 1-bit SD mode. No command is supplied by
//! the caller. The driver owns the deadline and must abort any failed or
//! cancelled operation before a new request is admitted.
use super::{f407, h743, Registers};
use ss_core::{reached, Ss, SsResult, Tick};

const ARG: u32 = 0x08;
const CMD: u32 = 0x0c;
const RESPCMD: u32 = 0x10;
const RESP1: u32 = 0x14;
const RESP2: u32 = 0x18;
const RESP3: u32 = 0x1c;
const DTIMER: u32 = 0x24;
const DLEN: u32 = 0x28;
const DCTRL: u32 = 0x2c;
const DCOUNT: u32 = 0x30;
const STA: u32 = 0x34;
const ICR: u32 = 0x38;
const FIFO: u32 = 0x80;

const CCRCFAIL: u32 = 1;
const CMDREND: u32 = 1 << 6;
const CMDSENT: u32 = 1 << 7;
const DATAEND: u32 = 1 << 8;
const DBCKEND: u32 = 1 << 10;
const POWER_MASK: u32 = 0x0030_0000; // 3.2 to 3.4 volts
const R1_ERRORS: u32 = 0xffff_e008; // includes CARD_IS_LOCKED
const WORDS_PER_POLL: usize = 8;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Host {
    F407,
    H743,
}

impl Host {
    const fn base(self) -> u32 {
        match self {
            Self::F407 => f407::SD,
            Self::H743 => h743::SD,
        }
    }

    fn active(self, status: u32) -> bool {
        status
            & match self {
                Self::F407 => 7 << 11, // CMDACT, TXACT, RXACT
                Self::H743 => 3 << 12, // DPSMACT, CPSMACT
            }
            != 0
    }

    // RXFIFOE alone is not a data-ready signal on the H743 reference.
    // Full sectors are divisible into exact eight-word bursts.
    fn available(self, status: u32) -> bool {
        match self {
            Self::F407 => status & (1 << 21) != 0, // RXDAVL
            Self::H743 => status & (1 << 15) != 0, // RXFIFOHF, eight valid words
        }
    }

    // DATAEND plus the exact host and software counts is authoritative
    // for H743. DBCKEND is not raised for every H743 single-block transfer.
    // The caller separately checks errors, activity and any remaining FIFO.
    fn complete(self, io: &mut impl Registers, status: u32, filled: usize) -> bool {
        status & DATAEND != 0
            && filled == 512
            && (self == Self::H743 || status & DBCKEND != 0)
            && io.read(self.base() + DCOUNT) == 0
    }

    fn errors(self, status: u32, command: Command) -> Ss {
        if status & 0x0c != 0 {
            return Err(SsResult::Timeout);
        }
        // DCRCFAIL, TXUNDERR, RXOVERR, STBITERR (v1) or DHOLD (v2).
        // Only the v1 response to ACMD41 can signal a missing R3 CRC.
        if status & 0x232 != 0
            || (self == Self::H743 && status & (1 << 11) != 0)
            || (status & CCRCFAIL != 0 && !(self == Self::F407 && command == Command::Power))
        {
            return Err(SsResult::Io);
        }
        Ok(())
    }

    fn issue(self, io: &mut impl Registers, command: Command, arg: u32) {
        let base = self.base();
        io.write(base + ICR, if self == Self::F407 { 0x7ff } else { 0xfff });
        let response = match command {
            Command::Idle => 0,
            Command::Cid | Command::Csd => 3,
            Command::Power if self == Self::H743 => 2, // short, no CRC
            _ => 1,
        };
        let mut flags = match self {
            Self::F407 => (1 << 10) | (response << 6),
            Self::H743 => (1 << 12) | (response << 8),
        };
        #[cfg(any(test, feature = "sd-write"))]
        let sending = command == Command::Program;
        #[cfg(not(any(test, feature = "sd-write")))]
        let sending = false;
        if command == Command::Read || sending {
            io.write(base + DCTRL, 0);
            // 200 ms of card clock in either profile.
            let clocks = if self == Self::F407 && f407::SD_NAMED {
                10_000
            } else {
                40_000
            };
            io.write(base + DTIMER, clocks);
            io.write(base + DLEN, 512);
            let mut ctrl = (9 << 4) | if sending { 0 } else { 2 }; // one 512 byte block
            match self {
                Self::F407 => ctrl |= 1,       // DTEN
                Self::H743 => flags |= 1 << 6, // CMDTRANS
            }
            // SDIO starts a transmit when DTEN is set. Wait for CMD24's
            // response first. SDMMC has CMDTRANS to synchronize both.
            if !sending || self != Self::F407 {
                io.write(base + DCTRL, ctrl);
            }
        }
        io.write(base + ARG, arg);
        io.write(base + CMD, flags | command as u32);
    }

    // Pulse only the card host reset. This flushes both FIFOs and both
    // machines without reprogramming PLLs or changing any other device.
    fn reset(self, io: &mut impl Registers) -> Ss {
        let (reg, mask, clock) = match self {
            Self::F407 => (f407::RCC + 0x24, 1 << 11, f407::SD_START),
            Self::H743 => (h743::RCC + 0x7c, 1 << 16, h743::SD_START),
        };
        io.update(reg, 0, mask);
        io.fence();
        let asserted = io.read(reg) & mask != 0;
        io.update(reg, mask, 0);
        io.fence();
        if !asserted || io.read(reg) & mask != 0 || self.active(io.read(self.base() + STA)) {
            return Err(SsResult::Busy);
        }
        io.write(self.base() + 4, clock);
        io.write(self.base(), 3);
        io.fence();
        Ok(())
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[repr(u8)]
enum Command {
    Idle = 0,
    Cid = 2,
    Address = 3,
    Select = 7,
    Interface = 8,
    Csd = 9,
    Status = 13,
    Read = 17,
    #[cfg(any(test, feature = "sd-write"))]
    Program = 24,
    Power = 41,
    App = 55,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Phase {
    Cold,
    Issue(Command, Tick),
    Wait(Command),
    Data,
    #[cfg(any(test, feature = "sd-write"))]
    Transmit,
    Complete,
    Failed,
}

#[cfg(any(test, feature = "sd-write"))]
#[derive(Debug, Clone, Copy, Eq, PartialEq)]
enum WritePhase {
    None,
    Staged,
    Issued,
    Verify,
}

/// Exactly one internal staging block. Only a successful `poll` exposes it.
pub struct Reader {
    host: Host,
    phase: Phase,
    lba: u32,
    rca: u32,
    last_lba: u32,
    filled: usize,
    buffer: [u8; 512],
    #[cfg(any(test, feature = "sd-write"))]
    write: WritePhase,
}

impl Reader {
    pub const fn new(host: Host) -> Self {
        Self {
            host,
            phase: Phase::Cold,
            lba: 0,
            rca: 0,
            last_lba: 0,
            filled: 0,
            buffer: [0; 512],
            #[cfg(any(test, feature = "sd-write"))]
            write: WritePhase::None,
        }
    }

    /// Clock source and IO pads must already be configured. A complete
    /// guard tick covers the arbitrary phase of the first call.
    pub fn begin(&mut self, lba: u32, now: Tick, tick_hz: u32) -> Ss {
        if !(100..=10_000).contains(&tick_hz) {
            return Err(SsResult::Invalid);
        }
        let next = match self.phase {
            Phase::Cold => {
                // More than 74 SD clocks and at least 2 ms after power-up.
                Phase::Issue(Command::Idle, now.wrapping_add(1 + tick_hz.div_ceil(500)))
            }
            Phase::Complete if lba > self.last_lba => return Err(SsResult::Invalid),
            Phase::Complete => Phase::Issue(Command::Status, now.wrapping_add(2)),
            Phase::Failed => return Err(SsResult::State),
            _ => return Err(SsResult::Busy),
        };
        self.lba = lba;
        self.filled = 0;
        self.phase = next;
        Ok(())
    }

    pub fn abort(&mut self, io: &mut impl Registers) -> Ss {
        self.phase = Phase::Failed;
        self.host.reset(io)?;
        #[cfg(any(test, feature = "sd-write"))]
        {
            // A host reset is not a proof that a card finished programming.
            if matches!(self.write, WritePhase::Issued | WritePhase::Verify) {
                return Err(SsResult::Fault);
            }
            self.write = WritePhase::None;
        }
        self.phase = Phase::Cold;
        self.filled = 0;
        self.rca = 0;
        self.last_lba = 0;
        Ok(())
    }

    /// A single state transition or at most eight FIFO words per call.
    /// The outer transaction supplies a finite tick timeout, including
    /// repeated ACMD41 attempts and waits for the card to become ready.
    pub fn poll(&mut self, io: &mut impl Registers, now: Tick) -> Ss<Option<&[u8; 512]>> {
        if let Err(e) = self.step(io, now) {
            self.phase = Phase::Failed;
            return Err(e);
        }
        Ok((self.phase == Phase::Complete).then_some(&self.buffer))
    }

    fn step(&mut self, io: &mut impl Registers, now: Tick) -> Ss {
        use Command::*;
        let b = self.host.base();
        match self.phase {
            Phase::Issue(cmd, deadline) => {
                if !reached(now, deadline) {
                    return Ok(());
                }
                let sr = io.read(b + STA);
                if self.host.active(sr) || (self.host == Host::H743 && sr & (1 << 20) != 0) {
                    return Ok(());
                }
                let arg = match cmd {
                    Interface => 0x1aa,
                    Power => (1 << 30) | POWER_MASK,
                    Csd | Select | Status => self.rca,
                    Read => self.lba,
                    #[cfg(any(test, feature = "sd-write"))]
                    Program => {
                        self.write = WritePhase::Issued;
                        self.lba
                    }
                    Idle | Cid | Address | App => 0,
                };
                if self.host == Host::F407 && f407::SD_NAMED && cmd == Select {
                    // Only switch while both host state machines are inactive.
                    io.write(b + 4, (1 << 8) | 254);
                }
                self.host.issue(io, cmd, arg);
                self.phase = Phase::Wait(cmd);
            }
            Phase::Wait(cmd) => {
                let sr = io.read(b + STA);
                self.host.errors(sr, cmd)?;
                let ready = match cmd {
                    Idle => CMDSENT,
                    Power if self.host == Host::F407 => CMDREND | CCRCFAIL,
                    _ => CMDREND,
                };
                if sr & ready == 0 {
                    return Ok(());
                }
                if !matches!(cmd, Idle | Power | Cid | Csd)
                    && io.read(b + RESPCMD) & 63 != cmd as u32
                {
                    return Err(SsResult::Io);
                }
                let r = if cmd == Idle { 0 } else { io.read(b + RESP1) };
                if matches!(cmd, App | Select | Status | Read) && r & R1_ERRORS != 0 {
                    return Err(SsResult::Io);
                }
                let next = match cmd {
                    Idle => Interface,
                    Interface if r & 0xfff == 0x1aa => App,
                    Interface => return Err(SsResult::Unsupported),
                    App if r & (1 << 5) != 0 => Power,
                    App => return Err(SsResult::Io),
                    Power if r & (1 << 31) == 0 => App,
                    Power if r & POWER_MASK != 0 && r & (1 << 30) != 0 && r & (1 << 24) == 0 => Cid,
                    Power => return Err(SsResult::Unsupported),
                    Cid => Address,
                    Address if r & 0xe000 == 0 && r >> 16 != 0 => {
                        self.rca = r & 0xffff_0000;
                        Csd
                    }
                    Address => return Err(SsResult::Io),
                    Csd => {
                        // RESP1..4 contain bits [127:96] .. [31:0]. Store an
                        // inclusive endpoint so even 2^32 sectors fit u32.
                        let mid = io.read(b + RESP2);
                        let size = ((mid & 63) << 16) | (io.read(b + RESP3) >> 16);
                        if r >> 30 != 1 || (mid >> 16) & 15 != 9 || size < 0x1010 {
                            return Err(SsResult::Unsupported);
                        }
                        self.last_lba = (size << 10) | 1023;
                        if self.lba > self.last_lba {
                            return Err(SsResult::Invalid);
                        }
                        Select
                    }
                    Select => Status,
                    #[cfg(any(test, feature = "sd-write"))]
                    Status if r & 0x1f00 == 0x900 && self.write == WritePhase::Verify => {
                        self.write = WritePhase::None;
                        self.phase = Phase::Complete;
                        return Ok(());
                    }
                    #[cfg(any(test, feature = "sd-write"))]
                    Status if r & 0x1f00 == 0x900 && self.write == WritePhase::Staged => Program,
                    Status if r & 0x1f00 == 0x900 => Read,
                    Status if matches!((r >> 9) & 15, 4..=7) => Status,
                    Status => return Err(SsResult::Io),
                    #[cfg(any(test, feature = "sd-write"))]
                    Program => {
                        if r & R1_ERRORS != 0 {
                            return Err(SsResult::Io);
                        }
                        if self.host == Host::F407 {
                            io.write(b + DCTRL, (9 << 4) | 1);
                        }
                        self.phase = Phase::Transmit;
                        return self.transmit(io, now);
                    }
                    Read => {
                        self.phase = Phase::Data;
                        return Ok(());
                    }
                };
                self.phase = Phase::Issue(next, now.wrapping_add(2));
            }
            Phase::Data => self.receive(io)?,
            #[cfg(any(test, feature = "sd-write"))]
            Phase::Transmit => self.transmit(io, now)?,

            _ => return Err(SsResult::State),
        }
        Ok(())
    }

    #[cfg(any(test, feature = "sd-write"))]
    fn transmit(&mut self, io: &mut impl Registers, now: Tick) -> Ss {
        let base = self.host.base();
        let status = io.read(base + STA);
        self.host.errors(status, Command::Program)?;
        if status & DATAEND != 0 {
            if self.host.active(status) {
                return Ok(());
            }
            if !self.host.complete(io, status, self.filled) {
                return Err(SsResult::Io);
            }
            io.write(base + DCTRL, 0);
            io.write(
                base + ICR,
                if self.host == Host::F407 {
                    0x7ff
                } else {
                    0xfff
                },
            );
            self.write = WritePhase::Verify;
            self.phase = Phase::Issue(Command::Status, now.wrapping_add(2));
        } else if status & (1 << 14) != 0 && self.filled < 512 {
            // TXFIFOHE guarantees room for eight words on both reference hosts.
            for _ in 0..WORDS_PER_POLL {
                let word = self.buffer[self.filled..self.filled + 4]
                    .try_into()
                    .map_err(|_| SsResult::Invalid)?;
                io.write(base + FIFO, u32::from_le_bytes(word));
                self.filled += 4;
            }
        }
        Ok(())
    }

    fn receive(&mut self, io: &mut impl Registers) -> Ss {
        let base = self.host.base();
        let mut sr = io.read(base + STA);
        for index in 0..WORDS_PER_POLL {
            self.host.errors(sr, Command::Read)?;
            // Once H7 indicates half full, consume the entire guaranteed burst.
            if (index == 0 || self.host == Host::F407) && !self.host.available(sr) {
                break;
            }
            if self.filled >= self.buffer.len() {
                return Err(SsResult::Overflow);
            }
            let word = io.read(base + FIFO).to_le_bytes();
            self.buffer[self.filled..self.filled + 4].copy_from_slice(&word);
            self.filled += 4;
            sr = io.read(base + STA);
        }
        self.host.errors(sr, Command::Read)?;
        if sr & DATAEND != 0 && !self.host.available(sr) && !self.host.active(sr) {
            if !self.host.complete(io, sr, self.filled) {
                return Err(SsResult::Io);
            }
            io.write(base + DCTRL, 0);
            io.write(
                base + ICR,
                if self.host == Host::F407 {
                    0x7ff
                } else {
                    0xfff
                },
            );
            self.phase = Phase::Complete;
        }
        Ok(())
    }
}

/// Privileged bus adapter for the platform-independent transaction owner.
pub struct Port<R> {
    io: R,
    reader: Reader,
}
impl<R: Registers> Port<R> {
    pub const fn new(host: Host, io: R) -> Self {
        Self {
            io,
            reader: Reader::new(host),
        }
    }
}

impl<R: Registers> ss_driver::sector::Hardware for Port<R> {
    fn start(&mut self, lba: u32, now: Tick, tick_hz: u32) -> Ss {
        self.reader.begin(lba, now, tick_hz)
    }
    fn poll(&mut self, now: Tick) -> Ss<Option<&[u8; 512]>> {
        self.reader.poll(&mut self.io, now)
    }
    fn abort(&mut self) -> Ss {
        self.reader.abort(&mut self.io)
    }
}

#[cfg(any(test, feature = "sd-media"))]
impl<R: Registers> ss_driver::media::Hardware<512> for Port<R> {
    fn start(
        &mut self,
        command: ss_driver::media::Command,
        address: u32,
        _input: Option<&[u8; 512]>,
        now: Tick,
        hz: u32,
    ) -> Ss {
        match command {
            ss_driver::media::Command::Read => self.reader.begin(address, now, hz),
            #[cfg(any(test, feature = "sd-write"))]
            ss_driver::media::Command::Program => {
                let data = _input.ok_or(SsResult::Invalid)?;
                self.reader.begin(address, now, hz)?;
                self.reader.buffer.copy_from_slice(data);
                self.reader.write = WritePhase::Staged;
                Ok(())
            }
            _ => Err(SsResult::Unsupported),
        }
    }
    fn poll(&mut self, now: Tick) -> Ss<Option<&[u8; 512]>> {
        self.reader.poll(&mut self.io, now)
    }
    fn abort(&mut self) -> Ss {
        self.reader.abort(&mut self.io)
    }
}

#[cfg(test)]
mod tests;

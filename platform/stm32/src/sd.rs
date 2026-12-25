//! SDHC/SDXC in 1-bit or negotiated 4-bit SD mode, with an optional bounded CMD18/CMD25 stream. No command is supplied by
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
    #[cfg(any(test, feature = "sdmmc2"))]
    H743Second,
}

impl Host {
    const fn base(self) -> u32 {
        match self {
            Self::F407 => f407::SD,
            Self::H743 => h743::SD,
            #[cfg(any(test, feature = "sdmmc2"))]
            Self::H743Second => h743::SD2,
        }
    }

    fn active(self, status: u32) -> bool {
        status
            & match self {
                Self::F407 => 7 << 11, // CMDACT, TXACT, RXACT
                _ => 3 << 12,          // DPSMACT, CPSMACT
            }
            != 0
    }

    // RXFIFOE alone is not a data-ready signal on the H743 reference.
    // Full sectors are divisible into exact eight-word bursts.
    fn available(self, status: u32) -> bool {
        match self {
            Self::F407 => status & (1 << 21) != 0, // RXDAVL
            _ => status & (1 << 15) != 0,          // RXFIFOHF, eight valid words
        }
    }

    // DATAEND plus the exact host and software counts is authoritative
    // for H743. DBCKEND is not raised for every H743 single-block transfer.
    // The caller separately checks errors, activity and any remaining FIFO.
    fn complete(self, io: &mut impl Registers, status: u32, filled: usize, bytes: usize) -> bool {
        status & DATAEND != 0
            && filled == bytes
            && (self != Self::F407 || status & DBCKEND != 0)
            && io.read(self.base() + DCOUNT) == 0
    }

    fn errors(self, status: u32, command: Command) -> Ss {
        if status & 0x0c != 0 {
            return Err(SsResult::Timeout);
        }
        // DCRCFAIL, TXUNDERR, RXOVERR, STBITERR (v1) or DHOLD (v2).
        // Only the v1 response to ACMD41 can signal a missing R3 CRC.
        if status & 0x232 != 0
            || (self != Self::F407 && status & ((1 << 11) | (1 << 27)) != 0)
            || (status & CCRCFAIL != 0 && !(self == Self::F407 && command == Command::Power))
        {
            return Err(SsResult::Io);
        }
        Ok(())
    }

    fn clock<R: Registers>(self, _: &R) -> &'static super::media_clock::Words {
        use super::media_clock::Fixed;
        match self {
            Self::F407 => &Fixed::<R>::SDIO,
            Self::H743 => &Fixed::<R>::SDMMC,
            #[cfg(any(test, feature = "sdmmc2"))]
            Self::H743Second => &Fixed::<R>::SDMMC2,
        }
    }
    #[cfg(any(test, feature = "sd-idma"))]
    #[inline(always)]
    fn accelerated<R: Registers>(self) -> bool {
        #[cfg(any(test, feature = "sdmmc2"))]
        if self == Self::H743Second {
            return R::CARD2_DATA_DIV != 0;
        }
        R::CARD_DATA_DIV != 0
    }
    fn prepare(self, io: &mut impl Registers, command: Command, bytes: usize) -> Ss<u32> {
        let base = self.base();
        io.write(base + ICR, if self == Self::F407 { 0x7ff } else { 0xfff });
        let response = match command {
            Command::Idle => 0,
            Command::Cid | Command::Csd => 3,
            Command::Power if self != Self::F407 => 2, // short, no CRC
            _ => 1,
        };
        let mut flags = match self {
            Self::F407 => (1 << 10) | (response << 6),
            _ => (1 << 12) | (response << 8),
        };
        #[cfg(any(test, feature = "sd-write"))]
        let sending = command == Command::Program;
        #[cfg(not(any(test, feature = "sd-write")))]
        let sending = false;
        if command == Command::Stop && self != Self::F407 {
            flags |= 1 << 7;
        }
        #[cfg(any(test, feature = "sd-wide"))]
        if command == Command::Scr {
            // The card is still in one-bit mode. SCR is eight bytes,
            // independent of sector size and any reserved IDMA window.
            io.write(base + DCTRL, 0);
            io.write(base + DTIMER, 40_000);
            io.write(base + DLEN, 8);
            let mut ctrl = (3 << 4) | 2;
            match self {
                Self::F407 => ctrl |= 1,
                _ => flags |= 1 << 6,
            }
            io.write(base + DCTRL, ctrl);
        }
        if command == Command::Read || sending {
            io.write(base + DCTRL, 0);
            // 200 ms per block at the divided data clock.
            let clocks = self.clock(io).timeout;
            if clocks == 0 {
                return Err(SsResult::State);
            }
            io.write(base + DTIMER, clocks * (bytes / 512) as u32);
            io.write(base + DLEN, bytes as u32);
            let mut ctrl = (9 << 4) | if sending { 0 } else { 2 }; // 512-byte block size
            match self {
                Self::F407 => ctrl |= 1, // DTEN
                _ => flags |= 1 << 6,    // CMDTRANS
            }
            // SDIO starts a transmit when DTEN is set. Wait for CMD24/25's
            // response first. SDMMC has CMDTRANS to synchronize both.
            if !sending || self != Self::F407 {
                io.write(base + DCTRL, ctrl);
            }
        }
        Ok(flags | command.index(bytes))
    }

    // Pulse only the card host reset. This flushes both FIFOs and both
    // machines without reprogramming PLLs or changing any other device.
    fn reset(self, io: &mut impl Registers) -> Ss {
        let clock = self.clock(io).startup;
        if clock == 0 {
            return Err(SsResult::State);
        }
        let (reg, mask) = match self {
            Self::F407 => (f407::RCC + 0x24, 1 << 11),
            Self::H743 => (
                crate::silicon::h743::SDMMC1_RESET,
                1 << crate::silicon::h743::SDMMC1_BIT,
            ),
            #[cfg(any(test, feature = "sdmmc2"))]
            Self::H743Second => (
                crate::silicon::h743::SDMMC2_RESET,
                1 << crate::silicon::h743::SDMMC2_BIT,
            ),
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
        if io.read(self.base() + 4) != clock {
            return Err(SsResult::Io);
        }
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
    Stop = 12,
    Status = 13,
    Read = 17,
    #[cfg(any(test, feature = "sd-write"))]
    Program = 24,
    Power = 41,
    App = 55,
    #[cfg(any(test, feature = "sd-wide"))]
    Scr = 51,
    #[cfg(any(test, feature = "sd-wide"))]
    Width = 6,
}
impl Command {
    fn index(self, bytes: usize) -> u32 {
        match self {
            Self::Read if bytes > 512 => 18,
            #[cfg(any(test, feature = "sd-write"))]
            Self::Program if bytes > 512 => 25,
            _ => self as u32,
        }
    }
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Phase {
    Cold,
    Issue(Command, Tick),
    Wait(Command),
    #[cfg(any(test, feature = "sd-wide"))]
    Capabilities,
    #[cfg(any(test, feature = "sd-wide"))]
    Switch,
    #[cfg(all(any(test, feature = "sd-idma"), any(test, feature = "sd-write")))]
    Upload,
    #[cfg(any(test, feature = "sd-idma"))]
    Download,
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

/// The legacy reader always operates on exactly one sector.
pub type Reader = Stream<512>;

/// Trusted staging has a compile-time size. The service releases only the
/// requested prefix, after all data, stop and status checks have passed.
pub struct Stream<const N: usize> {
    #[cfg(any(test, feature = "sd-wide"))]
    width: wide::Width,
    host: Host,
    phase: Phase,
    lba: u32,
    rca: u32,
    last_lba: u32,
    filled: usize,
    bytes: usize,
    stopping: bool,
    buffer: [u8; N],
    #[cfg(any(test, feature = "sd-idma"))]
    dma: Option<idma::Session>,
    #[cfg(any(test, feature = "sd-idma"))]
    data_clock: bool,
    #[cfg(any(test, feature = "sd-write"))]
    write: WritePhase,
}

impl<const N: usize> Stream<N> {
    pub const fn new(host: Host) -> Self {
        Self {
            host,
            phase: Phase::Cold,
            #[cfg(any(test, feature = "sd-wide"))]
            width: wide::Width::Single,
            lba: 0,
            rca: 0,
            last_lba: 0,
            filled: 0,
            bytes: 512,
            stopping: false,
            buffer: [0; N],
            #[cfg(any(test, feature = "sd-idma"))]
            dma: None,
            #[cfg(any(test, feature = "sd-idma"))]
            data_clock: false,
            #[cfg(any(test, feature = "sd-write"))]
            write: WritePhase::None,
        }
    }

    /// Clock source and IO pads must already be configured. A complete
    /// guard tick covers the arbitrary phase of the first call.
    pub fn begin(&mut self, lba: u32, now: Tick, tick_hz: u32) -> Ss {
        self.start(lba, 512, now, tick_hz)
    }
    fn start(&mut self, lba: u32, bytes: usize, now: Tick, tick_hz: u32) -> Ss {
        if bytes > N
            || bytes == 0
            || bytes > 2048
            || !bytes.is_multiple_of(512)
            || !(100..=10_000).contains(&tick_hz)
        {
            return Err(SsResult::Invalid);
        }
        let last = lba
            .checked_add((bytes / 512 - 1) as u32)
            .ok_or(SsResult::Invalid)?;
        let next = match self.phase {
            Phase::Cold => {
                // More than 74 SD clocks and at least 2 ms after power-up.
                Phase::Issue(Command::Idle, now.wrapping_add(1 + tick_hz.div_ceil(500)))
            }
            Phase::Complete if last > self.last_lba => return Err(SsResult::Invalid),
            Phase::Complete => Phase::Issue(Command::Status, now.wrapping_add(2)),
            Phase::Failed => return Err(SsResult::State),
            _ => return Err(SsResult::Busy),
        };
        self.lba = lba;
        self.bytes = bytes;
        self.stopping = false;
        self.filled = 0;
        self.phase = next;
        Ok(())
    }

    pub fn abort(&mut self, io: &mut impl Registers) -> Ss {
        self.phase = Phase::Failed;
        self.host.reset(io)?;
        // A peripheral reset alone proves neither that a card stopped an
        // open transfer nor that AHB writes are drained. Retain staging.
        #[cfg(any(test, feature = "sd-idma"))]
        if self.dma.as_ref().is_some_and(idma::Session::owned) {
            return Err(SsResult::Fault);
        }
        if self.stopping {
            return Err(SsResult::Fault);
        }
        #[cfg(any(test, feature = "sd-idma"))]
        {
            self.dma = None;
            self.data_clock = false;
        }
        #[cfg(any(test, feature = "sd-write"))]
        {
            // A host reset is not a proof that a card finished programming.
            if matches!(self.write, WritePhase::Issued | WritePhase::Verify) {
                return Err(SsResult::Fault);
            }
            self.write = WritePhase::None;
        }
        self.phase = Phase::Cold;
        #[cfg(any(test, feature = "sd-wide"))]
        if self.width != wide::Width::Single {
            self.width = wide::Width::Requested;
        }
        self.filled = 0;
        self.rca = 0;
        self.last_lba = 0;
        Ok(())
    }

    /// A single state transition or at most eight FIFO words per call.
    /// The outer transaction supplies a finite tick timeout, including
    /// repeated ACMD41 attempts and waits for the card to become ready.
    pub fn poll(&mut self, io: &mut impl Registers, now: Tick) -> Ss<Option<&[u8; N]>> {
        if let Err(e) = self.step(io, now) {
            self.phase = Phase::Failed;
            return Err(e);
        }
        Ok((self.phase == Phase::Complete).then_some(&self.buffer))
    }

    fn step<R: Registers>(&mut self, io: &mut R, now: Tick) -> Ss {
        use Command::*;
        let b = self.host.base();
        match self.phase {
            Phase::Issue(cmd, deadline) => {
                if !reached(now, deadline) {
                    return Ok(());
                }
                let sr = io.read(b + STA);
                if self.host.active(sr) || (self.host != Host::F407 && sr & (1 << 20) != 0) {
                    return Ok(());
                }
                let arg = match cmd {
                    Interface => 0x1aa,
                    Power => (1 << 30) | POWER_MASK,
                    Csd | Select | Status => self.rca,
                    Read => self.lba,
                    #[cfg(any(test, feature = "sd-write"))]
                    Program => self.lba,
                    App => self.rca,
                    #[cfg(any(test, feature = "sd-wide"))]
                    Scr => 0,
                    #[cfg(any(test, feature = "sd-wide"))]
                    Width => 2,
                    Idle | Cid | Address | Stop => 0,
                };
                if self.host == Host::F407 && f407::SD_NAMED && cmd == Select {
                    // Only switch while both host state machines are inactive.
                    let active = self.host.clock(io).data;
                    if active == 0 {
                        return Err(SsResult::State);
                    }
                    io.write(b + 4, active);
                    if io.read(b + 4) != active {
                        return Err(SsResult::Io);
                    }
                }
                self.send(io, cmd, arg)?;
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
                    && io.read(b + RESPCMD) & 63 != cmd.index(self.bytes)
                {
                    return Err(SsResult::Io);
                }
                let r = if cmd == Idle { 0 } else { io.read(b + RESP1) };
                if matches!(cmd, App | Select | Status | Read | Stop) && r & R1_ERRORS != 0 {
                    return Err(SsResult::Io);
                }
                let next = match cmd {
                    Idle => Interface,
                    Interface if r & 0xfff == 0x1aa => App,
                    Interface => return Err(SsResult::Unsupported),
                    #[cfg(any(test, feature = "sd-wide"))]
                    App if self.rca != 0 && r & (1 << 5) != 0 => match self.width {
                        wide::Width::Requested => Scr,
                        wide::Width::Offered => Width,
                        _ => return Err(SsResult::State),
                    },
                    #[cfg(any(test, feature = "sd-wide"))]
                    Scr | Width => {
                        if r & R1_ERRORS != 0 || r & 32 == 0 {
                            return Err(SsResult::Io);
                        }
                        self.phase = if cmd == Scr {
                            Phase::Capabilities
                        } else {
                            Phase::Switch
                        };
                        return Ok(());
                    }
                    App if r & (1 << 5) != 0 && self.rca == 0 => Power,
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
                        // The clocked IDMA profile uses SD default speed, not
                        // CMD6 high-speed switching. CSD[103:96] must report
                        // the default 25 MHz coding after CMD0.
                        #[cfg(any(test, feature = "sd-idma"))]
                        if self.host.accelerated::<R>() && r & 255 != 0x32 {
                            return Err(SsResult::Unsupported);
                        }
                        // RESP1..4 contain bits [127:96] .. [31:0]. Store an
                        // inclusive endpoint so even 2^32 sectors fit u32.
                        let mid = io.read(b + RESP2);
                        let size = ((mid & 63) << 16) | (io.read(b + RESP3) >> 16);
                        if r >> 30 != 1 || (mid >> 16) & 15 != 9 || size < 0x1010 {
                            return Err(SsResult::Unsupported);
                        }
                        self.last_lba = (size << 10) | 1023;
                        if self.lba + (self.bytes / 512 - 1) as u32 > self.last_lba {
                            return Err(SsResult::Invalid);
                        }
                        Select
                    }
                    Select | Stop => Status,
                    #[cfg(any(test, feature = "sd-wide"))]
                    Status if r & 0x1f00 == 0x900 && self.width == wide::Width::Requested => App,
                    Status if r & 0x1f00 == 0x900 && self.stopping => {
                        self.stopping = false;
                        #[cfg(any(test, feature = "sd-write"))]
                        if self.write == WritePhase::Verify {
                            self.write = WritePhase::None;
                            self.phase = Phase::Complete;
                            return Ok(());
                        }
                        self.publish();
                        return Ok(());
                    }
                    #[cfg(any(test, feature = "sd-write"))]
                    Status if r & 0x1f00 == 0x900 && self.write == WritePhase::Verify => {
                        self.write = WritePhase::None;
                        self.phase = Phase::Complete;
                        return Ok(());
                    }
                    #[cfg(any(test, feature = "sd-write"))]
                    Status if r & 0x1f00 == 0x900 && self.write == WritePhase::Staged => {
                        #[cfg(any(test, feature = "sd-idma"))]
                        if self.dma.is_some() {
                            self.phase = Phase::Upload;
                            return Ok(());
                        }
                        Program
                    }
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
            #[cfg(any(test, feature = "sd-wide"))]
            Phase::Capabilities | Phase::Switch => self.negotiate(io, now)?,
            Phase::Data => self.receive(io, now)?,
            #[cfg(all(any(test, feature = "sd-idma"), any(test, feature = "sd-write")))]
            Phase::Upload => {
                let dma = self.dma.as_mut().ok_or(SsResult::State)?;
                if dma.upload(io, &self.buffer[..self.bytes])? {
                    self.phase = Phase::Issue(Command::Program, now);
                }
            }
            #[cfg(any(test, feature = "sd-idma"))]
            Phase::Download => {
                let dma = self.dma.as_mut().ok_or(SsResult::State)?;
                if dma.download(io, &mut self.buffer[..self.bytes])? {
                    self.phase = Phase::Complete;
                }
            }
            #[cfg(any(test, feature = "sd-write"))]
            Phase::Transmit => self.transmit(io, now)?,

            _ => return Err(SsResult::State),
        }
        Ok(())
    }

    fn send<R: Registers>(&mut self, io: &mut R, cmd: Command, arg: u32) -> Ss {
        let data = match cmd {
            Command::Read => true,
            #[cfg(any(test, feature = "sd-write"))]
            Command::Program => true,
            _ => false,
        };
        #[cfg(any(test, feature = "sd-idma"))]
        if self.host.accelerated::<R>() && data {
            self.select_data_clock(io)?;
        }
        let flags = self.host.prepare(io, cmd, self.bytes)?;
        if data {
            #[cfg(any(test, feature = "sd-idma"))]
            if let Some(s) = self.dma.as_mut() {
                s.arm(io, self.bytes, cmd == Command::Read)?;
            }
            self.stopping = self.bytes > 512;
            #[cfg(any(test, feature = "sd-write"))]
            if cmd == Command::Program {
                // Clock readback and DMA setup may still reject the
                // request. No media write was issued before this point.
                self.write = WritePhase::Issued;
            }
        }
        io.write(self.host.base() + ARG, arg);
        io.write(self.host.base() + CMD, flags);
        self.phase = Phase::Wait(cmd);
        Ok(())
    }
    fn publish(&mut self) {
        #[cfg(any(test, feature = "sd-idma"))]
        if self.dma.is_some() {
            self.phase = Phase::Download;
            return;
        }
        self.phase = Phase::Complete;
    }
    fn end_data(&mut self, io: &mut impl Registers, status: u32, now: Tick, sending: bool) -> Ss {
        let b = self.host.base();
        #[cfg(any(test, feature = "sd-idma"))]
        if self.dma.is_some() {
            self.filled = self.bytes;
        }
        if !self.host.complete(io, status, self.filled, self.bytes) {
            return Err(SsResult::Io);
        }
        #[cfg(any(test, feature = "sd-idma"))]
        if let Some(s) = self.dma.as_mut() {
            s.finish(io)?;
        }
        io.write(b + DCTRL, 0);
        io.write(
            b + ICR,
            if self.host == Host::F407 {
                0x7ff
            } else {
                0xfff
            },
        );
        #[cfg(any(test, feature = "sd-write"))]
        if sending {
            self.write = WritePhase::Verify;
        }
        if self.stopping {
            // Do not wait for DAT0 before issuing the mandatory stop.
            self.send(io, Command::Stop, 0)?;
        } else if sending {
            self.phase = Phase::Issue(Command::Status, now.wrapping_add(2));
        } else {
            self.publish();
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
            return self.end_data(io, status, now, true);
        } else if status & (1 << 14) != 0 && self.filled < self.bytes {
            #[cfg(any(test, feature = "sd-idma"))]
            if self.dma.is_some() {
                return Ok(());
            }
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

    fn receive(&mut self, io: &mut impl Registers, now: Tick) -> Ss {
        let base = self.host.base();
        let mut sr = io.read(base + STA);
        #[cfg(any(test, feature = "sd-idma"))]
        if self.dma.is_some() {
            self.host.errors(sr, Command::Read)?;
            if sr & DATAEND != 0 && !self.host.active(sr) {
                if self.host.available(sr) {
                    return Err(SsResult::Io);
                }
                return self.end_data(io, sr, now, false);
            }
            return Ok(());
        }
        for index in 0..WORDS_PER_POLL {
            self.host.errors(sr, Command::Read)?;
            // Once H7 indicates half full, consume the entire guaranteed burst.
            if (index == 0 || self.host == Host::F407) && !self.host.available(sr) {
                break;
            }
            if self.filled >= self.bytes {
                return Err(SsResult::Overflow);
            }
            let word = io.read(base + FIFO).to_le_bytes();
            self.buffer[self.filled..self.filled + 4].copy_from_slice(&word);
            self.filled += 4;
            sr = io.read(base + STA);
        }
        self.host.errors(sr, Command::Read)?;
        if sr & DATAEND != 0 && !self.host.available(sr) && !self.host.active(sr) {
            return self.end_data(io, sr, now, false);
        }
        Ok(())
    }
}

/// Privileged bus adapter for the platform-independent transaction owner.
pub type Port<R> = Card<R, 512>;

/// Only the board adapter can supply the address of the dedicated window.
/// PIO has no registered address and never enables the IDMA.
pub trait Window {
    fn base(&self) -> Option<u32>;
}
pub struct Pio;
impl Window for Pio {
    fn base(&self) -> Option<u32> {
        None
    }
}

pub struct Card<R, const N: usize, W = Pio> {
    io: R,
    reader: Stream<N>,
    _window: W,
}
impl<R: Registers, const N: usize> Card<R, N> {
    pub const fn new(host: Host, io: R) -> Self {
        Self {
            io,
            reader: Stream::new(host),
            _window: Pio,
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

#[cfg(any(test, feature = "sd-idma"))]
mod idma;
#[cfg(any(test, feature = "sd-wide"))]
mod wide;
#[cfg(any(test, feature = "sd-idma"))]
impl<R: Registers, const N: usize, W: Window> Card<R, N, W> {
    pub const fn with_window(io: R, window: W) -> Self {
        Self::with_host_window(Host::H743, io, window)
    }
    pub const fn with_host_window(host: Host, io: R, window: W) -> Self {
        Self {
            io,
            _window: window,
            reader: Stream::new(host),
        }
    }
}

#[cfg(any(test, feature = "sd-media"))]
impl<R: Registers, const N: usize, W: Window> Card<R, N, W> {
    fn begin(
        &mut self,
        command: ss_driver::media::Command,
        address: u32,
        bytes: usize,
        input: Option<&[u8]>,
        now: Tick,
        hz: u32,
    ) -> Ss {
        let _data = match command {
            ss_driver::media::Command::Read if input.is_none() => None::<&[u8]>,
            #[cfg(any(test, feature = "sd-write"))]
            ss_driver::media::Command::Program => Some(
                input
                    .filter(|b| b.len() == bytes)
                    .ok_or(SsResult::Invalid)?,
            ),
            _ => return Err(SsResult::Unsupported),
        };
        #[cfg(any(test, feature = "sd-idma"))]
        let dma = self
            ._window
            .base()
            .map(|a| idma::Session::new(self.reader.host, a, N))
            .transpose()?;
        self.reader.start(address, bytes, now, hz)?;
        #[cfg(any(test, feature = "sd-idma"))]
        {
            self.reader.dma = dma;
            if let Some(session) = self.reader.dma.as_mut() {
                session.check_idle(&mut self.io)?;
            }
        }
        #[cfg(any(test, feature = "sd-write"))]
        if let Some(data) = _data {
            self.reader.buffer[..bytes].copy_from_slice(data);
            self.reader.write = WritePhase::Staged;
        }
        Ok(())
    }
}

#[cfg(any(test, feature = "sd-media"))]
impl<R: Registers, const N: usize, W: Window> ss_driver::media::Hardware<N> for Card<R, N, W> {
    fn start(
        &mut self,
        command: ss_driver::media::Command,
        address: u32,
        input: Option<&[u8; N]>,
        now: Tick,
        hz: u32,
    ) -> Ss {
        self.begin(command, address, N, input.map(|b| b.as_slice()), now, hz)
    }
    fn start_range(&mut self, op: ss_driver::media::RangeCall<'_>, hz: u32) -> Ss {
        self.begin(
            op.request.command,
            op.request.address,
            op.bytes,
            op.input,
            op.now,
            hz,
        )
    }
    fn poll(&mut self, now: Tick) -> Ss<Option<&[u8; N]>> {
        self.reader.poll(&mut self.io, now)
    }
    fn abort(&mut self) -> Ss {
        self.reader.abort(&mut self.io)
    }
}

#[cfg(test)]
mod tests;

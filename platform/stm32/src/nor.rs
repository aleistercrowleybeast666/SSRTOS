//! STM32H743 QUADSPI bank 1, W25Q64JV indirect 1-1-1 SDR. One instruction
//! or one completion per call. No memory mapping, DMA or supplied opcodes.
use super::Registers;
use ss_core::{Ss, SsResult, Tick};
use ss_driver::media::{Command, Hardware};

const CR: u32 = 0x5200_5000;
const DCR: u32 = CR + 4;
const SR: u32 = CR + 8;
const FCR: u32 = CR + 12;
const DLR: u32 = CR + 16;
const CCR: u32 = CR + 20;
const AR: u32 = CR + 24;
const DR: u32 = CR + 32;
const LEVEL: u32 = 63 << 8;
const BUSY: u32 = 1 << 5;
const SINGLE: u32 = 1 << 8;
const ADDRESS: u32 = (1 << 10) | (2 << 12);
const READ: u32 = (1 << 26) | (1 << 24);
const WRITE_ENABLED: bool = cfg!(any(test, feature = "nor-write"));

#[derive(Clone, Copy, Eq, PartialEq, Debug)]
enum Step {
    Status,
    Identity,
    Data,
    #[cfg(any(test, feature = "nor-write"))]
    Modify(Write),
}

#[cfg(any(test, feature = "nor-write"))]
#[derive(Clone, Copy, Eq, PartialEq, Debug)]
enum Write {
    Protection,
    Blank,
    Enable,
    Check,
    Submit,
    Busy,
    Verify,
}

#[derive(Clone, Copy, Eq, PartialEq, Debug)]
enum Phase {
    Idle,
    Issue(Step),
    Wait(Step),
    Drain(Step),
}

pub struct Port<R> {
    io: R,
    phase: Phase,
    address: u32,
    command: Command,
    data: [u8; 32],
    // Set *before* WREN and cleared only on a confirmed WIP=0, WEL=0.
    uncertain: bool,
    #[cfg(any(test, feature = "nor-write"))]
    program: [u8; 32],
    #[cfg(any(test, feature = "nor-write"))]
    verified: u32,
}
impl<R: Registers> Port<R> {
    pub const fn new(io: R) -> Self {
        Self {
            io,
            phase: Phase::Idle,
            address: 0,
            command: Command::Read,
            data: [0; 32],
            uncertain: false,
            #[cfg(any(test, feature = "nor-write"))]
            program: [0; 32],
            #[cfg(any(test, feature = "nor-write"))]
            verified: 0,
        }
    }
    fn ready(&mut self) -> bool {
        self.io.read(SR) & (BUSY | LEVEL) == 0
            && super::media_clock::Fixed::<R>::QUAD != 0
            && self.io.read(CR) == super::media_clock::Fixed::<R>::QUAD
            && self.io.read(DCR) == (22 << 16) | (7 << 8)
    }
    fn read(&mut self, opcode: u32, n: u32, address: Option<u32>) {
        self.io.write(DLR, n - 1);
        self.io.write(
            CCR,
            SINGLE | READ | opcode | if address.is_some() { ADDRESS } else { 0 },
        );
        if let Some(address) = address {
            self.io.write(AR, address);
        }
    }
    fn issue(&mut self, s: Step) -> Ss {
        if !self.ready() {
            return Err(SsResult::Busy);
        }
        self.io.write(FCR, 0x1b);
        match s {
            Step::Status => self.read(5, 1, None),
            Step::Identity => self.read(0x9f, 3, None),
            Step::Data => self.read(3, 32, Some(self.address)),
            #[cfg(any(test, feature = "nor-write"))]
            Step::Modify(w) => self.issue_write(w),
        }
        self.phase = Phase::Wait(s);
        Ok(())
    }
    fn count(s: Step) -> u32 {
        match s {
            Step::Identity => 3,
            Step::Data => 32,
            #[cfg(any(test, feature = "nor-write"))]
            Step::Modify(Write::Enable | Write::Submit) => 0,
            #[cfg(any(test, feature = "nor-write"))]
            Step::Modify(Write::Blank | Write::Verify) => 32,
            _ => 1,
        }
    }
    fn take(&mut self, s: Step) -> Ss {
        let sr = self.io.read(SR);
        if sr & 1 != 0 {
            return Err(SsResult::Io);
        }
        if sr & 2 == 0 {
            return Ok(());
        }
        let n = Self::count(s);
        if sr & LEVEL != n << 8 {
            return Err(SsResult::Io);
        }
        for b in &mut self.data[..n as usize] {
            *b = self.io.read_byte(DR);
        }
        self.phase = Phase::Drain(s);
        Ok(())
    }
    fn next(&mut self, s: Step) -> Ss<Phase> {
        match s {
            Step::Status if self.data[0] & 1 != 0 => Ok(Phase::Issue(Step::Status)),
            Step::Status if self.data[0] & 2 != 0 => {
                self.uncertain = true;
                Err(SsResult::Fault)
            }
            Step::Status => Ok(Phase::Issue(Step::Identity)),
            Step::Identity if self.data[..3] != [0xef, 0x40, 0x17] => Err(SsResult::Unsupported),
            Step::Identity if self.command == Command::Read => Ok(Phase::Issue(Step::Data)),
            #[cfg(any(test, feature = "nor-write"))]
            Step::Identity => Ok(Phase::Issue(Step::Modify(Write::Protection))),
            #[cfg(not(any(test, feature = "nor-write")))]
            Step::Identity => Err(SsResult::Denied),
            Step::Data => Ok(Phase::Idle),
            #[cfg(any(test, feature = "nor-write"))]
            Step::Modify(w) => self.next_write(w),
        }
    }
}

#[cfg(any(test, feature = "nor-write"))]
impl<R: Registers> Port<R> {
    fn issue_write(&mut self, w: Write) {
        use Write::*;
        match w {
            Protection => self.read(0x35, 1, None),
            Blank => self.read(3, 32, Some(self.address)),
            Enable => {
                self.uncertain = true;
                self.io.write(CCR, SINGLE | 6);
            }
            Check | Busy => self.read(5, 1, None),
            Submit if self.command == Command::Erase => {
                self.io.write(CCR, SINGLE | ADDRESS | 0x20);
                self.io.write(AR, self.address);
            }
            Submit => {
                self.io.write(DLR, 31);
                self.io.write(CCR, SINGLE | ADDRESS | (1 << 24) | 2);
                self.io.write(AR, self.address);
                // A checked empty FIFO holds exactly this one chunk.
                for &b in &self.program {
                    self.io.write_byte(DR, b);
                }
            }
            Verify => self.read(3, 32, Some(self.address + self.verified)),
        }
    }
    fn next_write(&mut self, w: Write) -> Ss<Phase> {
        use Write::*;
        let status = self.data[0];
        let next = match w {
            Protection if status & 0x40 != 0 => return Err(SsResult::Denied),
            Protection if self.command == Command::Program => Blank,
            Protection => Enable,
            // Do not attempt an implicit sector erase or a 0 -> 1 transition.
            Blank
                if self
                    .data
                    .iter()
                    .zip(self.program)
                    .any(|(&old, new)| old & new != new) =>
            {
                return Err(SsResult::Full)
            }
            Blank => Enable,
            Enable => Check,
            Check if status & 0x7f == 2 => Submit,
            Check => return Err(SsResult::Io),
            Submit => Busy,
            Busy if status & 1 != 0 => Busy,
            Busy if status & 2 != 0 => return Err(SsResult::Fault),
            Busy => {
                self.uncertain = false;
                Verify
            }
            Verify if self.command == Command::Program => {
                return if self.data == self.program {
                    Ok(Phase::Idle)
                } else {
                    Err(SsResult::Io)
                };
            }
            Verify if self.data != [255; 32] => return Err(SsResult::Io),
            Verify => {
                self.verified += 32;
                if self.verified == 4096 {
                    return Ok(Phase::Idle);
                }
                Verify
            }
        };
        Ok(Phase::Issue(Step::Modify(next)))
    }
}

impl<R: Registers> Hardware<32> for Port<R> {
    fn start(
        &mut self,
        command: Command,
        address: u32,
        input: Option<&[u8; 32]>,
        _now: Tick,
        _hz: u32,
    ) -> Ss {
        if self.phase != Phase::Idle || self.uncertain {
            return Err(SsResult::Busy);
        }
        if address >= 8 * 1024 * 1024
            || !address.is_multiple_of(if command == Command::Erase { 4096 } else { 32 })
            || input.is_some() != (command == Command::Program)
        {
            return Err(SsResult::Invalid);
        }
        if command != Command::Read && !WRITE_ENABLED {
            return Err(SsResult::Denied);
        }
        #[cfg(any(test, feature = "nor-write"))]
        {
            self.verified = 0;
            if let Some(bytes) = input {
                self.program = *bytes;
            }
        }
        self.address = address;
        self.command = command;
        self.phase = Phase::Issue(Step::Status);
        Ok(())
    }

    fn poll(&mut self, _now: Tick) -> Ss<Option<&[u8; 32]>> {
        match self.phase {
            Phase::Idle => return Err(SsResult::State),
            Phase::Issue(s) => self.issue(s)?,
            Phase::Wait(s) => self.take(s)?,
            Phase::Drain(s) => {
                let sr = self.io.read(SR);
                if sr & 1 != 0 {
                    return Err(SsResult::Io);
                }
                if sr & (BUSY | LEVEL) != 0 {
                    return Ok(None);
                }
                self.io.write(FCR, 0x1b);
                if s == Step::Status && self.command != Command::Read && self.data[0] & 0x7c != 0 {
                    return Err(SsResult::Denied);
                }
                self.phase = self.next(s)?;
            }
        }
        Ok((self.phase == Phase::Idle).then_some(&self.data))
    }
    fn abort(&mut self) -> Ss {
        if self.io.read(SR) & (BUSY | LEVEL) != 0 {
            self.io.update(CR, 0, 2);
            self.io.fence();
        }
        if self.uncertain || !self.ready() {
            return Err(SsResult::Fault);
        }
        self.io.write(FCR, 0x1b);
        self.phase = Phase::Idle;
        Ok(())
    }
}

#[cfg(test)]
mod tests;

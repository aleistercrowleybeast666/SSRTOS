//! QUADSPI bank 1, W25Q64JV indirect 1-1-1 SDR. At most one instruction
//! or one completion per call. No memory mapping, DMA or supplied opcodes.
//! One logical 32-byte request spans two complete operations on a 16-byte FIFO.
use super::{quad::Block as Q, Registers};
use ss_core::{Ss, SsResult, Tick};
use ss_driver::media::{Command, Hardware};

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

pub struct Port<R, const G4: bool = false> {
    io: R,
    phase: Phase,
    address: u32,
    command: Command,
    data: [u8; 32],
    offset: u8,
    // Set before WREN. A split program stays uncertain across *both*
    // halves until WIP and WEL are clear and readback confirms completion.
    uncertain: bool,
    #[cfg(any(test, feature = "nor-write"))]
    program: [u8; 32],
    #[cfg(any(test, feature = "nor-write"))]
    verified: u32,
}
impl<R: Registers, const G4: bool> Port<R, G4> {
    pub const fn new(io: R) -> Self {
        Self {
            io,
            phase: Phase::Idle,
            address: 0,
            command: Command::Read,
            data: [0; 32],
            uncertain: false,
            offset: 0,
            #[cfg(any(test, feature = "nor-write"))]
            program: [0; 32],
            #[cfg(any(test, feature = "nor-write"))]
            verified: 0,
        }
    }
    fn chunk_address(&self) -> u32 {
        if G4 {
            self.address + u32::from(self.offset)
        } else {
            self.address
        }
    }
    fn advance_chunk(&mut self) -> bool {
        if G4 && self.offset == 0 {
            self.offset = Q::<G4>::FIFO as u8;
            true
        } else {
            if G4 {
                self.offset = 0;
            }
            false
        }
    }
    fn ready(&mut self) -> bool {
        self.io.read(Q::<G4>::SR) & (Q::<G4>::BUSY | Q::<G4>::LEVEL) == 0
            && super::media_clock::Fixed::<R, G4>::QUAD != 0
            && self.io.read(Q::<G4>::CR) == super::media_clock::Fixed::<R, G4>::QUAD
            && self.io.read(Q::<G4>::DCR) == Q::<G4>::CONFIG
    }
    fn read(&mut self, opcode: u32, n: u32, address: Option<u32>) {
        self.io.write(Q::<G4>::DLR, n - 1);
        self.io.write(
            Q::<G4>::CCR,
            SINGLE | READ | opcode | if address.is_some() { ADDRESS } else { 0 },
        );
        if let Some(address) = address {
            self.io.write(Q::<G4>::AR, address);
        }
    }
    fn issue(&mut self, s: Step) -> Ss {
        if !self.ready() {
            return Err(SsResult::Busy);
        }
        self.io.write(Q::<G4>::FCR, 0x1b);
        match s {
            Step::Status => self.read(5, 1, None),
            Step::Identity => self.read(0x9f, 3, None),
            Step::Data => self.read(3, Q::<G4>::FIFO, Some(self.chunk_address())),
            #[cfg(any(test, feature = "nor-write"))]
            Step::Modify(w) => self.issue_write(w),
        }
        self.phase = Phase::Wait(s);
        Ok(())
    }
    fn count(s: Step) -> u32 {
        match s {
            Step::Identity => 3,
            Step::Data => Q::<G4>::FIFO,
            #[cfg(any(test, feature = "nor-write"))]
            Step::Modify(Write::Enable | Write::Submit) => 0,
            #[cfg(any(test, feature = "nor-write"))]
            Step::Modify(Write::Blank | Write::Verify) => Q::<G4>::FIFO,
            _ => 1,
        }
    }
    fn take(&mut self, s: Step) -> Ss {
        let sr = self.io.read(Q::<G4>::SR);
        if sr & 1 != 0 {
            return Err(SsResult::Io);
        }
        if sr & 2 == 0 {
            return Ok(());
        }
        let n = Self::count(s);
        if sr & Q::<G4>::LEVEL != n << 8 {
            return Err(SsResult::Io);
        }
        // Short status/ID replies always use index 0. Only payload
        // commands use a full FIFO, and only those advance the offset.
        let bytes = if G4 && n == Q::<G4>::FIFO && self.offset != 0 {
            &mut self.data[16..]
        } else {
            &mut self.data[..n as usize]
        };
        for b in bytes {
            *b = self.io.read_byte(Q::<G4>::DR);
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
            Step::Data if G4 && self.advance_chunk() => Ok(Phase::Issue(Step::Data)),
            Step::Data => Ok(Phase::Idle),
            #[cfg(any(test, feature = "nor-write"))]
            Step::Modify(w) => self.next_write(w),
        }
    }
}

#[cfg(any(test, feature = "nor-write"))]
impl<R: Registers, const G4: bool> Port<R, G4> {
    fn issue_write(&mut self, w: Write) {
        use Write::*;
        match w {
            Protection => self.read(0x35, 1, None),
            Blank => self.read(3, Q::<G4>::FIFO, Some(self.chunk_address())),
            Enable => {
                self.uncertain = true;
                self.io.write(Q::<G4>::CCR, SINGLE | 6);
            }
            Check | Busy => self.read(5, 1, None),
            Submit if self.command == Command::Erase => {
                self.io.write(Q::<G4>::CCR, SINGLE | ADDRESS | 0x20);
                self.io.write(Q::<G4>::AR, self.address);
            }
            Submit => {
                self.io.write(Q::<G4>::DLR, Q::<G4>::FIFO - 1);
                self.io
                    .write(Q::<G4>::CCR, SINGLE | ADDRESS | (1 << 24) | 2);
                self.io.write(Q::<G4>::AR, self.chunk_address());
                let bytes = if G4 {
                    if self.offset == 0 {
                        &self.program[..16]
                    } else {
                        &self.program[16..]
                    }
                } else {
                    &self.program[..]
                };
                for &b in bytes {
                    self.io.write_byte(Q::<G4>::DR, b);
                }
            }
            Verify => self.read(3, Q::<G4>::FIFO, Some(self.chunk_address() + self.verified)),
        }
    }
    fn next_write(&mut self, w: Write) -> Ss<Phase> {
        use Write::*;
        let status = self.data[0];
        let next = match w {
            Protection if status & 0x40 != 0 => return Err(SsResult::Denied),
            Protection if self.command == Command::Program => Blank,
            Protection => Enable,
            // Validate both halves before WREN. No first-half program
            // may be submitted if the second half would need an erase.
            Blank if G4 && self.advance_chunk() => Blank,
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
                if !G4 || self.command != Command::Program {
                    self.uncertain = false;
                }
                Verify
            }
            Verify if G4 && self.command == Command::Program => {
                let half = if self.offset == 0 { 0..16 } else { 16..32 };
                if self.data[half.clone()] != self.program[half] {
                    return Err(SsResult::Io);
                }
                if !self.advance_chunk() {
                    self.uncertain = false;
                    return Ok(Phase::Idle);
                }
                Enable
            }
            Verify if self.command == Command::Program => {
                return if self.data == self.program {
                    Ok(Phase::Idle)
                } else {
                    Err(SsResult::Io)
                };
            }
            Verify if G4 && self.advance_chunk() => Verify,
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

impl<R: Registers, const G4: bool> Hardware<32> for Port<R, G4> {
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
        self.offset = 0;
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
                let sr = self.io.read(Q::<G4>::SR);
                if sr & 1 != 0 {
                    return Err(SsResult::Io);
                }
                if sr & (Q::<G4>::BUSY | Q::<G4>::LEVEL) != 0 {
                    return Ok(None);
                }
                self.io.write(Q::<G4>::FCR, 0x1b);
                if s == Step::Status && self.command != Command::Read && self.data[0] & 0x7c != 0 {
                    return Err(SsResult::Denied);
                }
                self.phase = self.next(s)?;
            }
        }
        Ok((self.phase == Phase::Idle).then_some(&self.data))
    }
    fn abort(&mut self) -> Ss {
        if self.io.read(Q::<G4>::SR) & (Q::<G4>::BUSY | Q::<G4>::LEVEL) != 0 {
            self.io.update(Q::<G4>::CR, 0, 2);
            self.io.fence();
        }
        if self.uncertain || !self.ready() {
            return Err(SsResult::Fault);
        }
        self.io.write(Q::<G4>::FCR, 0x1b);
        self.phase = Phase::Idle;
        Ok(())
    }
}

#[cfg(test)]
mod tests;

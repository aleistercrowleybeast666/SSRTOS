//! Opt-in internal storage. One caller and one hardware command at a time.
//! A timeout stops reuse; it does not roll back programmed bits.
mod hw;
use super::Registers;
pub use hw::{F103, F407, G474, H743};
use ss_core::{Ss, SsResult};
const BASE: u32 = 0x0800_0000;
type Caller = (u16, u8);

pub trait FlashIo: Registers {
    fn read_half(&mut self, address: u32) -> u16;
    fn write_half(&mut self, address: u32, value: u16);
    fn instruction_barrier(&mut self);
}

#[derive(Clone, Copy)]
pub struct Region<'a, const IP: u8>(&'a [u32; 7]);
impl<'a, const IP: u8> Region<'a, IP> {
    /// [first byte, byte length, erase unit, program unit, bank 2,
    ///  rated capacity, timeout ticks]. Never supplied by the application.
    pub fn new(p: &'a [u32; 7], image: u32) -> Ss<Self> {
        let [start, bytes, erase, unit, second, total, timeout] = *p;
        let offset = start.checked_sub(BASE).ok_or(SsResult::Invalid)?;
        let end = offset.checked_add(bytes).ok_or(SsResult::Invalid)?;
        if image < 4096 || offset < image || bytes == 0 || end > total || timeout == 0 || second > 1
        {
            return Err(SsResult::Invalid);
        }
        let (block, program) = match IP {
            F103 if matches!(total, 65536 | 131072) && second == 0 => (1024, 2),
            F407 if matches!(total, 524288 | 1048576) && second == 0 => {
                let b = match (offset, end) {
                    (_, ..=65536) => 16384,
                    (65536, 131072) => 65536,
                    (131072.., _) => 131072,
                    _ => return Err(SsResult::Invalid),
                };
                (b, 4)
            }
            G474 if matches!(total, 131072 | 262144 | 524288)
                && (second == 0 && end <= total / 2
                    || second == 1 && total == 524288 && offset >= 262144) =>
            {
                (2048, 8)
            }
            H743 if matches!(total, 1048576 | 2097152)
                && (second == 0 && end <= total / 2
                    || second == 1 && total == 2097152 && offset >= 1048576) =>
            {
                (131072, 32)
            }
            _ => return Err(SsResult::Invalid),
        };
        if (erase, unit) != (block, program) || offset % block != 0 || bytes % block != 0 {
            return Err(SsResult::Invalid);
        }
        Ok(Self(p))
    }
    fn check(&self, addr: u32, size: u32) -> Ss {
        if size == 0 || addr % size != 0 {
            return Err(SsResult::Invalid);
        }
        if addr < self.0[0]
            || addr
                .checked_add(size)
                .is_none_or(|v| v > self.0[0] + self.0[1])
        {
            return Err(SsResult::Denied);
        }
        Ok(())
    }
}

#[derive(Clone, Copy)]
enum Phase {
    Idle,
    Busy,
    Verify,
    Failed(SsResult),
    // Timeout while the hardware is still busy. No reuse even if it
    // eventually accepts the lock. Ticks keep trying to close the gate.
    Draining,
    Isolated,
}
pub struct Session {
    caller: Option<Caller>,
    phase: Phase,
    remaining: u32,
    cache: u32,
    address: u32,
    end: u32,
    payload: [u32; 8],
    erase: bool,
}
impl Default for Session {
    fn default() -> Self {
        Self::new()
    }
}
impl Session {
    pub const fn new() -> Self {
        Self {
            caller: None,
            phase: Phase::Idle,
            remaining: 0,
            cache: 0,
            address: 0,
            end: 0,
            payload: [0; 8],
            erase: false,
        }
    }
    pub fn in_hardware(&self) -> bool {
        matches!(self.phase, Phase::Busy | Phase::Draining)
    }
    fn available(&self) -> Ss {
        match self.phase {
            Phase::Idle => Ok(()),
            Phase::Draining | Phase::Isolated => Err(SsResult::Fault),
            _ => Err(SsResult::Busy),
        }
    }
    pub fn read<const IP: u8>(&self, hw: Region<IP>, io: &mut impl FlashIo, addr: u32) -> Ss<u32> {
        hw.check(addr, 4)?;
        self.available()?;
        hw.idle(io)?;
        Ok(io.read(addr))
    }
    pub fn start<const IP: u8>(
        &mut self,
        hw: Region<IP>,
        io: &mut impl FlashIo,
        caller: Caller,
        addr: u32,
        program: Option<&[u32]>,
    ) -> Ss {
        self.available()?;
        let erase = program.is_none();
        let size = hw.0[if erase { 2 } else { 3 }];
        hw.check(addr, size)?;
        hw.idle(io)?;
        if let Some(words) = program {
            let count = size.div_ceil(4) as usize;
            if words.len() != count || (IP == F103 && words[0] > 65535) {
                return Err(SsResult::Invalid);
            }
            if IP == F103 {
                if words[0] == 65535 || io.read_half(addr) != 0xffff {
                    return Err(SsResult::State);
                }
            } else if words.iter().all(|v| *v == u32::MAX)
                || (0..size / 4).any(|i| io.read(addr + 4 * i) != u32::MAX)
            {
                return Err(SsResult::State);
            }
            self.payload[..count].copy_from_slice(words);
        }
        self.cache = hw.open(io)?;
        self.erase = erase;
        self.address = addr;
        self.end = addr + size;
        self.caller = Some(caller);
        self.remaining = hw.0[6];
        self.phase = Phase::Busy;
        if erase {
            hw.erase(io, addr)
        } else {
            hw.program(io, addr, &self.payload)
        }
        Ok(())
    }
    /// The periodic service releases the controller even if the client
    /// forgets to collect completion. It never scans an entire page.
    pub fn tick<const IP: u8>(&mut self, hw: Region<IP>, io: &mut impl Registers) {
        self.poll(hw, io, true);
    }
    fn poll<const IP: u8>(&mut self, hw: Region<IP>, io: &mut impl Registers, tick: bool) {
        match self.phase {
            Phase::Busy => match hw.finish(io, self.cache) {
                Ok(()) => self.phase = Phase::Verify,
                Err(SsResult::WouldBlock) => {
                    if tick {
                        self.remaining = self.remaining.saturating_sub(1);
                        if self.remaining == 0 {
                            self.phase = Phase::Draining;
                        }
                    }
                }
                Err(e) => self.phase = Phase::Failed(e),
            },
            Phase::Draining if hw.finish(io, self.cache) != Err(SsResult::WouldBlock) => {
                self.phase = if self.caller.is_none() {
                    Phase::Isolated
                } else {
                    Phase::Failed(SsResult::Timeout)
                };
            }
            _ => {}
        }
    }
    pub fn complete_try<const IP: u8>(
        &mut self,
        hw: Region<IP>,
        io: &mut impl FlashIo,
        caller: Caller,
    ) -> Ss {
        if self.caller != Some(caller) {
            return Err(SsResult::Stale);
        }
        self.poll(hw, io, false);
        let result = match self.phase {
            Phase::Verify => self.verify(io),
            Phase::Busy => Err(SsResult::WouldBlock),
            Phase::Failed(e) => Err(e),
            Phase::Draining => Err(SsResult::Timeout),
            _ => Err(SsResult::State),
        };
        if result != Err(SsResult::WouldBlock) {
            self.caller = None;
            self.payload.fill(0);
            if !matches!(self.phase, Phase::Draining) {
                self.phase = if result.is_ok() {
                    Phase::Idle
                } else {
                    Phase::Isolated
                };
            }
        }
        result
    }
    /// One programming unit or at most 128 erased bytes per user poll.
    fn verify(&mut self, io: &mut impl FlashIo) -> Ss {
        if !self.erase && self.end - self.address == 2 {
            return if u32::from(io.read_half(self.address)) == self.payload[0] {
                Ok(())
            } else {
                Err(SsResult::Io)
            };
        }
        for n in 0..32 {
            if self.address == self.end {
                break;
            }
            let expected = if self.erase {
                u32::MAX
            } else {
                *self.payload.get(n).ok_or(SsResult::State)?
            };
            if io.read(self.address) != expected {
                return Err(SsResult::Io);
            }
            self.address += 4;
        }
        if self.address == self.end {
            Ok(())
        } else {
            Err(SsResult::WouldBlock)
        }
    }
    pub fn pending(&self, app: u16, thread: Option<u8>) -> bool {
        self.caller
            .is_some_and(|(a, t)| app == a && thread.is_none_or(|id| id == t))
    }
    pub fn revoke<const IP: u8>(
        &mut self,
        hw: Region<IP>,
        io: &mut impl Registers,
        app: u16,
        thread: Option<u8>,
    ) -> Ss {
        if !self.pending(app, thread) {
            return Ok(());
        }
        self.poll(hw, io, false);
        self.caller = None;
        self.payload.fill(0);
        // Never imply cancellation or success for an uncollected write.
        self.phase = match self.phase {
            Phase::Busy | Phase::Draining => Phase::Draining,
            _ => Phase::Isolated,
        };
        Err(SsResult::Partial)
    }
}

#[cfg(test)]
mod tests;

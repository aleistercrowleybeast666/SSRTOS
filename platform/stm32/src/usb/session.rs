//! One endpoint set, one attached thread. The lease never contains user pointers.
use super::{Access, Command, Function, Ss, SsResult};

type Owner = (u16, u8);

pub struct Session {
    port: Function,
    owner: Option<Owner>,
    quarantine: bool,
}

impl Default for Session {
    fn default() -> Self {
        Self::new()
    }
}
impl Session {
    pub const fn new() -> Self {
        Self {
            port: Function::new(),
            owner: None,
            quarantine: false,
        }
    }

    pub fn pending(&self, app: u16, thread: Option<u8>) -> bool {
        self.owner
            .is_some_and(|(a, t)| a == app && thread.is_none_or(|v| t == v))
    }

    fn access(&self, caller: Owner) -> Ss {
        if self.owner != Some(caller) {
            return Err(SsResult::Denied);
        }
        if self.quarantine {
            return Err(SsResult::Io);
        }
        Ok(())
    }

    fn stop(&mut self, io: &mut impl Access) -> Ss {
        self.quarantine = true;
        self.port.detach(io)?;
        self.owner = None;
        self.quarantine = false;
        Ok(())
    }

    pub fn revoke(&mut self, io: &mut impl Access, app: u16, thread: Option<u8>) -> Ss {
        if self.pending(app, thread) {
            self.stop(io)?;
        }
        Ok(())
    }

    pub fn control(
        &mut self,
        io: &mut impl Access,
        caller: Owner,
        cmd: Command,
        arg: u32,
    ) -> Ss<u32> {
        if !cmd.accepts(arg) {
            return Err(SsResult::Invalid);
        }
        if cmd == Command::Attach {
            if self.owner.is_some() {
                return Err(SsResult::Busy);
            }
            self.owner = Some(caller);
            if let Err(e) = self.port.control(io, cmd, arg) {
                self.stop(io)?;
                return Err(e);
            }
            return Ok(0);
        }
        if cmd == Command::Detach && self.owner == Some(caller) {
            self.stop(io)?;
            return Ok(0);
        }
        self.access(caller)?;
        self.port.control(io, cmd, arg)
    }

    pub fn write(&self, io: &mut impl Access, caller: Owner, ep: u8, bytes: &[u8]) -> Ss {
        self.access(caller)?;
        self.port.write(io, ep, bytes)
    }

    pub fn read(&self, io: &mut impl Access, caller: Owner, ep: u8, bytes: &mut [u8]) -> Ss<usize> {
        self.access(caller)?;
        self.port.read(io, ep, bytes)
    }
}

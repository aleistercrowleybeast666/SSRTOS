//! RTC tickets never retain an application address.
use super::*;
use ss_stm32::rtc::{self, Hardware};
#[cfg(ss_c031)]
const HW: Hardware = rtc::C031;
#[cfg(ss_c071)]
const HW: Hardware = rtc::C071;
#[cfg(ss_g071)]
const HW: Hardware = rtc::G071;
#[cfg(ss_f103)]
const HW: Hardware = rtc::F103;
#[cfg(ss_f407)]
const HW: Hardware = rtc::F407;
#[cfg(ss_g474)]
const HW: Hardware = rtc::G474;
#[cfg(ss_h743)]
const HW: Hardware = rtc::H743;
pub(super) fn init() -> Ss {
    HW.sync(&mut Io)
}
impl Runtime {
    pub(crate) fn rtc_tick(&mut self) {
        self.driver.rtc.step(HW, &mut Io)
    }
    pub(super) fn revoke_rtc(&mut self, owner: u16, thread: Option<u8>) -> Ss {
        self.driver.rtc.revoke(HW, &mut Io, owner, thread)
    }
    pub(super) fn rtc_call(&mut self, frame: usize, op: u32, id: u16, b: u32) -> Ss<u32> {
        let d = *DEVICES.get(id as usize).ok_or(SsResult::Invalid)?;
        if !d.enabled || d.kind != Kind::Rtc {
            return Err(SsResult::Unsupported);
        }
        let owner = u16::from(THREADS[self.actual].app);
        let caller = (owner, self.actual as u8);
        let access = if op == 169 { 1 } else { 2 };
        if !GRANTS.iter().any(|g| {
            (access == 1 || g.exclusive && d.parameter >> 31 != 0)
                && g.check(owner, id, access, 0, 0).is_ok()
        }) {
            return Err(SsResult::Denied);
        }
        let hz = d.parameter & 0x7fffffff;
        match op {
            169 => {
                self.output_word(self.actual, frame, b as usize)?;
                let s = self.driver.rtc.read_try(HW, &mut Io, hz)?;
                write(b as usize, s);
            }
            170 => self.driver.rtc.start(HW, &mut Io, hz, caller, b)?,
            171 => self.driver.rtc.take(caller)?,
            _ => return Err(SsResult::Unsupported),
        }
        Ok(0)
    }
}

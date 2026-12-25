//! Static heartbeat. It reports tick progress only, never application health.
use super::*;
use ss_stm32::watchdog::{self, Hardware, APPLICATION, NONE};
#[cfg(ss_c031)]
const HW: Hardware = watchdog::C031;
#[cfg(ss_c071)]
const HW: Hardware = watchdog::C071;
#[cfg(ss_g071)]
const HW: Hardware = watchdog::G071;
#[cfg(ss_f103)]
const HW: Hardware = watchdog::F103;
#[cfg(ss_f407)]
const HW: Hardware = watchdog::F407;
#[cfg(ss_g474)]
const HW: Hardware = watchdog::G474;
#[cfg(ss_h743)]
const HW: Hardware = watchdog::H743;
const IDS: [usize; 2] = watchdog::indexes(&DEVICES);

pub(crate) fn arm() -> Ss {
    for id in IDS {
        if id != NONE {
            HW.arm(&mut Io, DEVICES[id])?;
        }
    }
    Ok(())
}
pub(crate) fn supervise() {
    for id in IDS {
        if id == NONE {
            continue;
        }
        let d = DEVICES[id];
        if d.parameter & APPLICATION == 0 {
            match HW.refresh(&mut Io, d, false) {
                Ok(()) | Err(SsResult::WouldBlock) => {}
                Err(_) => fatal(0x80a),
            }
        }
    }
}
impl Runtime {
    pub(super) fn watchdog_call(&mut self, frame: usize, op: u32, id: u16, b: u32) -> Ss<u32> {
        let d = *DEVICES.get(id as usize).ok_or(SsResult::Invalid)?;
        if !d.enabled || !matches!(d.kind, Kind::Iwdg | Kind::Wwdg) {
            return Err(SsResult::Unsupported);
        }
        let caller = u16::from(THREADS[self.actual].app);
        let access = if op == 167 { 1 } else { 2 };
        if !GRANTS
            .iter()
            .any(|g| (access == 1 || g.exclusive) && g.check(caller, id, access, 0, 0).is_ok())
        {
            return Err(SsResult::Denied);
        }
        if op == 167 {
            self.output_word(self.actual, frame, b as usize)?;
            let status = HW.status(&mut Io, d)?;
            write(b as usize, status);
        } else {
            HW.refresh(&mut Io, d, true)?;
        }
        Ok(0)
    }
}

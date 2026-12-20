//! USB full-speed CDC endpoint contract shared by the device and application.
//! EP0 control, EP1 interrupt IN and EP2 bulk OUT/IN. Endpoint addresses
//! include the USB direction bit. Only the listed commands cross the ABI.
use super::SsResult;

#[repr(u32)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Command {
    Attach = 1,
    Detach = 2,
    BusReset = 3,
    SetAddress = 4,
    Configure = 5,
    Stall = 6,
    Unstall = 7,
    Stalled = 8,
    Poll = 9,
    Suspend = 10,
    Resume = 11,
}

impl TryFrom<u32> for Command {
    type Error = SsResult;

    fn try_from(value: u32) -> Result<Self, Self::Error> {
        match value {
            1 => Ok(Self::Attach),
            2 => Ok(Self::Detach),
            3 => Ok(Self::BusReset),
            4 => Ok(Self::SetAddress),
            5 => Ok(Self::Configure),
            6 => Ok(Self::Stall),
            7 => Ok(Self::Unstall),
            8 => Ok(Self::Stalled),
            9 => Ok(Self::Poll),
            10 => Ok(Self::Suspend),
            11 => Ok(Self::Resume),
            _ => Err(SsResult::Invalid),
        }
    }
}

impl Command {
    pub const fn accepts(self, arg: u32) -> bool {
        match self {
            Self::SetAddress => arg <= 127,
            Self::Configure => arg <= 1,
            Self::Stall | Self::Unstall | Self::Stalled => {
                matches!(arg, 0x00 | 0x80 | 0x81 | 0x02 | 0x82)
            }
            _ => arg == 0,
        }
    }
}

pub const DATA_OUT: u32 = 0x05;
pub const IN_COMPLETE: u32 = 0x07 << 8;
pub const SETUP: u32 = 1 << 16;
pub const RESET: u32 = 1 << 24;
pub const SUSPEND: u32 = 1 << 25;
pub const RESUME: u32 = 1 << 26;

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn command_arguments_are_narrow() {
        for n in 0..256 {
            let parsed = Command::try_from(n);
            assert_eq!(parsed.is_ok(), (1..=11).contains(&n));
            if let Ok(cmd) = parsed {
                assert_eq!(cmd as u32, n);
                assert!(cmd.accepts(0));
                assert!(!cmd.accepts(u32::MAX));
            }
            assert_eq!(Command::SetAddress.accepts(n), n < 128);
            assert_eq!(Command::Configure.accepts(n), n < 2);
            for c in [Command::Stall, Command::Unstall, Command::Stalled] {
                assert_eq!(c.accepts(n), matches!(n, 0 | 2 | 128..=130));
            }
        }
    }
}

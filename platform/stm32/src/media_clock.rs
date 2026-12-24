//! Static host clocks. The same divider functions run in the configuration
//! compiler and in the adapter. No device controls its own PLL at run time
//! when a clock tree is supplied.
use super::Registers;

pub const fn qspi(kernel_hz: u32) -> Option<u32> {
    if kernel_hz == 0 || kernel_hz > 200_000_000 {
        return None;
    }
    Some(((kernel_hz.div_ceil(1_000_000) - 1) << 24) | 1)
}

pub(crate) const fn quad_control<R: Registers, const G4: bool>() -> Option<u32> {
    qspi(match R::SERIAL_HZ {
        Some(rates) => rates[2],
        None if G4 => super::silicon::g474::HSI,
        None => super::silicon::h743::HSI,
    })
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Card {
    pub startup: u32,
    pub data: u32,
    /// Rounded up to whole Hz. Data timers use the actual divided clock.
    pub startup_hz: u32,
    pub data_hz: u32,
}

impl Card {
    /// Request ceilings are in Hz. The F4 adapter uses even divisors to
    /// keep an even duty cycle, including slow PIO at the largest divisor.
    pub const fn sdio(kernel_hz: u32, named: bool, raw: bool) -> Option<Self> {
        if kernel_hz < 200_000 || kernel_hz > 50_000_000 {
            return None;
        }
        let max = if raw {
            400_000
        } else if named {
            100_000
        } else {
            200_000
        };
        let initial = even_divider(kernel_hz, max);
        let active = if named && !raw {
            even_divider(kernel_hz, 50_000)
        } else {
            initial
        };
        Some(Self {
            startup: (1 << 8) | (initial - 2),
            data: (1 << 8) | (active - 2),
            startup_hz: kernel_hz.div_ceil(initial),
            data_hz: kernel_hz.div_ceil(active),
        })
    }

    /// A nonzero divider selects the SDR formula kernel / (2 * CLKDIV).
    pub const fn sdmmc(kernel_hz: u32, raw: bool) -> Option<Self> {
        if kernel_hz < 400_000 || kernel_hz > 200_000_000 {
            return None;
        }
        let div = kernel_hz.div_ceil(400_000);
        let ctrl = div | if raw { 0 } else { 1 << 17 };
        let actual = kernel_hz.div_ceil(div * 2);
        Some(Self {
            startup: ctrl,
            data: ctrl,
            startup_hz: actual,
            data_hz: actual,
        })
    }

    pub const fn timeout(self) -> u32 {
        self.data_hz.div_ceil(5)
    }
}

const fn even_divider(hz: u32, ceiling: u32) -> u32 {
    let value = 2 * hz.div_ceil(2 * ceiling);
    if value > 256 {
        256
    } else {
        value
    }
}

pub(crate) const fn sdio<R: Registers>(raw: bool) -> Option<Card> {
    let named = super::f407::SD_NAMED && !raw;
    let hz = match R::CARD_KERNEL_HZ {
        Some(hz) => hz,
        None if R::BUS_HZ.is_some() => return None,
        None if named => 12_800_000,
        None => 48_000_000,
    };
    Card::sdio(hz, named, raw)
}

pub(crate) const fn sdmmc<R: Registers>(raw: bool) -> Option<Card> {
    let hz = match R::CARD_KERNEL_HZ {
        Some(hz) => hz,
        None if R::BUS_HZ.is_some() => return None,
        None => 32_000_000,
    };
    Card::sdmmc(hz, raw)
}

// Materialize three integers per selected controller as associated constants.
// In particular, a const fn called from ordinary code is not guaranteed to
// be evaluated at compile time in an unoptimized Protected image.
pub(crate) struct Words {
    pub startup: u32,
    #[cfg(any(test, feature = "sd-read"))]
    pub data: u32,
    #[cfg(any(test, feature = "sd-read"))]
    pub timeout: u32,
}
const fn words(card: Option<Card>) -> Words {
    match card {
        Some(clock) => Words {
            startup: clock.startup,
            #[cfg(any(test, feature = "sd-read"))]
            data: clock.data,
            #[cfg(any(test, feature = "sd-read"))]
            timeout: clock.timeout(),
        },
        // Neither adapter uses bypass. A zero startup word is always invalid.
        None => Words {
            startup: 0,
            #[cfg(any(test, feature = "sd-read"))]
            data: 0,
            #[cfg(any(test, feature = "sd-read"))]
            timeout: 0,
        },
    }
}

pub(crate) struct Fixed<R, const G4: bool = false>(core::marker::PhantomData<R>);
impl<R: Registers, const G4: bool> Fixed<R, G4> {
    pub const SDIO: Words = words(sdio::<R>(false));
    pub const SDIO_RAW: u32 = words(sdio::<R>(true)).startup;
    pub const SDMMC: Words = words(sdmmc::<R>(false));
    pub const SDMMC_RAW: u32 = words(sdmmc::<R>(true)).startup;
    pub const QUAD: u32 = match quad_control::<R, G4>() {
        Some(v) => v,
        None => 0,
    };
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn legacy_profiles_match_previous_register_values() {
        let p = Card::sdio(12_800_000, true, false).unwrap();
        assert_eq!(
            (p.startup, p.data, p.timeout()),
            (256 + 126, 256 + 254, 10_000)
        );
        assert_eq!(
            Card::sdio(48_000_000, false, true).unwrap().startup,
            256 + 118
        );
        assert_eq!(
            Card::sdio(48_000_000, false, false).unwrap().startup,
            256 + 238
        );
        assert_eq!(Card::sdmmc(32_000_000, true).unwrap().startup, 80);
        assert_eq!(
            Card::sdmmc(32_000_000, false).unwrap().startup,
            (1 << 17) + 80
        );
        assert_eq!(Card::sdmmc(32_000_000, false).unwrap().timeout(), 40_000);
    }

    #[test]
    fn non_default_kernels_respect_identification_and_field_limits() {
        for hz in [
            200_000, 400_000, 8_000_000, 12_800_001, 25_000_000, 25_600_001, 42_000_000,
            48_000_000, 50_000_000,
        ] {
            for (raw, named) in [(true, false), (false, false), (false, true)] {
                let c = Card::sdio(hz, named, raw).unwrap();
                assert!(c.startup_hz <= 400_000 && (raw || c.data_hz <= 200_000));
                assert_eq!(c.startup & !254, 256);
                assert_eq!(c.data & !254, 256);
                assert_eq!(hz.div_ceil(2 + (c.data & 255)), c.data_hz);
            }
        }
        assert_eq!(
            Card::sdio(48_000_000, true, false).unwrap().data_hz,
            187_500
        );
        for hz in [
            400_000,
            400_001,
            32_000_000,
            48_000_000,
            49_123_456,
            100_000_000,
            200_000_000,
        ] {
            let c = Card::sdmmc(hz, false).unwrap();
            assert_eq!(c.startup & !1023, 1 << 17);
            assert!((100_000..=200_000).contains(&c.startup_hz));
            assert_eq!(hz.div_ceil(2 * (c.data & 1023)), c.data_hz);
        }
        assert!(Card::sdio(50_000_001, false, false).is_none());
        assert!(Card::sdmmc(200_000_001, false).is_none());
        assert!(Card::sdmmc(0, false).is_none());
        assert!(qspi(0).is_none());
        assert!(qspi(200_000_001).is_none());
    }
}

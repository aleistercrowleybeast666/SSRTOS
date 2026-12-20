//! Optional libraries linked only into explicitly configured Standard apps.
#![no_std]
#![forbid(unsafe_code)]

#[cfg(feature = "fat")]
pub mod fat;
#[cfg(feature = "udp")]
pub mod udp;
#[cfg(feature = "update")]
pub mod update;
#[cfg(feature = "usb")]
pub mod usb;

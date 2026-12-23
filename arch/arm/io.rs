//! Privileged volatile register access. MMIO addresses are selected by
//! the pinned platform profile, never directly by application pointers.
use super::{barriers, read, read_volatile, write, write_volatile};
use ss_arm::Registers;

pub(super) struct Io;
impl Registers for Io {
    #[cfg(ss_clock_plan)]
    const BUS_HZ: Option<[u32; 4]> = Some(super::BUS_HZ);
    #[cfg(ss_clock_plan)]
    const SERIAL_HZ: Option<[u32; 3]> = Some(super::SERIAL_HZ);
    fn read(&mut self, a: u32) -> u32 {
        read(a as usize)
    }
    fn write(&mut self, a: u32, v: u32) {
        write(a as usize, v)
    }
    fn read_byte(&mut self, a: u32) -> u8 {
        unsafe { read_volatile(a as *const u8) }
    }
    fn write_byte(&mut self, a: u32, v: u8) {
        unsafe { write_volatile(a as *mut u8, v) }
    }
    fn fence(&mut self) {
        barriers()
    }
}


#[cfg(ss_iflash)]
impl ss_stm32::iflash::FlashIo for Io {
    fn read_half(&mut self,address:u32)->u16{
        // SAFETY: a family density constant or an aligned F1 halfword
        // inside the statically reviewed data partition.
        unsafe{read_volatile(address as *const u16)}
    }
    fn write_half(&mut self,address:u32,value:u16){
        // SAFETY: F1 program unit checked for alignment, ownership,
        // erased state and separation from the entire image.
        unsafe{write_volatile(address as *mut u16,value)}
    }
    fn instruction_barrier(&mut self){
        // SAFETY: G4 requires ISB between the two 32-bit stores.
        unsafe{core::arch::asm!("isb",options(nostack,preserves_flags))}
    }
}

#[cfg(ss_burst)]
#[repr(C, align(32))]
struct Lines([[u8; 64]; super::BURST_SLOTS]);
#[cfg(ss_burst)]
#[used]
#[link_section = ".bss.ss_burst_staging"]
#[export_name = "ss_burst_staging"]
static DMA_LINES: super::SingleCore<Lines> =
    super::SingleCore(super::UnsafeCell::new(Lines([[0; 64]; super::BURST_SLOTS])));

// Only generated peripheral data registers on naturally aligned boundaries.
#[cfg(ss_bus)]
impl ss_stm32::bus::FrameIo for Io {
    #[cfg(ss_burst)]
    fn dma_buffer(&self, index: u8) -> Option<u32> {
        (usize::from(index) < super::BURST_SLOTS)
            .then(|| DMA_LINES.0.get() as u32 + u32::from(index) * 64)
    }
    fn read_half(&mut self, a: u32) -> u16 {
        // SAFETY: the selected SPI IP places RXDR/DR at aligned offsets.
        unsafe { read_volatile(a as *const u16) }
    }
    fn write_half(&mut self, a: u32, value: u16) {
        // SAFETY: only a validated static SPI route supplies this address.
        unsafe { write_volatile(a as *mut u16, value) }
    }
}

#[cfg(ss_usb)]
impl ss_stm32::usb::Access for Io {
    const WORD_PMA:bool=cfg!(ss_c071);
    fn read_half(&mut self, a: u32) -> u16 {
        // SAFETY: only the driver's fixed USB halfword registers and PMA are passed.
        unsafe { read_volatile(a as *const u16) }
    }
    fn write_half(&mut self, a: u32, v: u16) {
        // SAFETY: aligned register or statically bounded PMA slot. No DMA.
        unsafe { write_volatile(a as *mut u16,v) }
    }
}

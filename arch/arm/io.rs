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
    #[cfg(ss_clock_plan)]
    const CARD_KERNEL_HZ: Option<u32> = Some(super::CARD_KERNEL_HZ);
    #[cfg(ss_card_idma)]
    const CARD_DATA_DIV: u16 = super::CARD_DATA_DIV;
    #[cfg(ss_card2_idma)]
    const CARD2_DATA_DIV: u16 = super::CARD2_DATA_DIV;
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
struct Lines<const N:usize>([[u8;64];N]);
#[cfg(ss_burst_main)]
#[used]
#[link_section = ".bss.ss_burst_staging"]
#[export_name = "ss_burst_staging"]
static DMA_LINES: super::SingleCore<Lines<{super::BURST_SLOTS}>> =
    super::SingleCore(super::UnsafeCell::new(Lines([[0; 64]; super::BURST_SLOTS])));

#[cfg(any(ss_bdma,ss_frame_main))]
#[repr(C,align(32))]
struct Windows<const N:usize>([u8;N]);

#[cfg(ss_frame_main)]
#[used]
#[link_section = ".bss.ss_frame_staging"]
#[export_name = "ss_frame_staging"]
static FRAMES:super::SingleCore<Windows<{super::FRAME_BYTES}>> =
    super::SingleCore(super::UnsafeCell::new(Windows([0;super::FRAME_BYTES])));

#[cfg(all(ss_bdma,not(ss_frame)))]
const D3_SPAN:usize=super::BDMA_SLOTS*64;
#[cfg(all(ss_bdma,ss_frame))]
const D3_SPAN:usize=super::BDMA_SLOTS*64+super::D3_EXTRA;

// Dedicated NOLOAD reservation. No reference to uninitialized SRAM4 is
// formed. init_bdma primes full ECC words before cache enable and clients.
#[cfg(ss_bdma)]
#[used]
#[link_section = ".ss.bdma"]
#[export_name = "ss_bdma_staging"]
static BDMA_LINES: super::SingleCore<core::mem::MaybeUninit<Windows<D3_SPAN>>> =
    super::SingleCore(super::UnsafeCell::new(core::mem::MaybeUninit::uninit()));

#[cfg(ss_bdma)]
pub(super) fn init_bdma() -> ss_core::Ss {
    #[cfg(ss_frame)]
    return ss_stm32::bus::burst::init_bdma_frames(&mut Io, BDMA_LINES.0.get() as u32,
        super::BDMA_SLOTS as u32,super::D3_EXTRA as u32);
    #[cfg(not(ss_frame))]
    ss_stm32::bus::burst::init_bdma(&mut Io,BDMA_LINES.0.get() as u32,
        (super::BDMA_SLOTS*64) as u32)
}

#[cfg(ss_dma2d)]
#[repr(C, align(32))]
struct Surface([u8; super::RASTER_BYTES]);
#[cfg(ss_dma2d)]
#[used]
#[link_section = ".bss.ss_raster_surface"]
#[export_name = "ss_raster_surface"]
static RASTER: super::SingleCore<Surface> =
    super::SingleCore(super::UnsafeCell::new(Surface([0; super::RASTER_BYTES])));

// Naturally aligned register accesses and private, prevalidated SRAM windows.
#[cfg(ss_bus)]
impl ss_stm32::bus::FrameIo for Io {
    #[cfg(ss_frame)]
    fn frame_window(&self,device:u16)->Option<ss_stm32::bus::frame::Window>{
        let &[_,n,tx,rx]=super::FRAME_PLAN.iter().find(|r|r[0]==u32::from(device))?;
        if !(65..=4096).contains(&n){return None}
        let address=|offset:u32|->Option<u32>{
            if offset==u32::MAX{return Some(0)}
            if offset&31!=0{return None}
            let d3=offset>>31!=0;
            let pos=offset&0x7fff_ffff;
            let end=pos.checked_add(n.next_multiple_of(32))?;
            if d3 {
                #[cfg(ss_bdma)]
                if end<=super::D3_EXTRA as u32 {
                    return (BDMA_LINES.0.get() as u32).checked_add(super::BDMA_SLOTS as u32*64+pos)
                }
            }else{
                #[cfg(ss_frame_main)]
                if end<=super::FRAME_BYTES as u32 {
                    return (FRAMES.0.get() as u32).checked_add(pos)
                }
            }
            None
        };
        Some(ss_stm32::bus::frame::Window{tx:address(tx)?,rx:address(rx)?,capacity:n as usize})
    }
    #[cfg(ss_dma2d)]
    fn raster_surface(&self) -> Option<(u32, u32)> {
        Some((RASTER.0.get() as u32, super::RASTER_BYTES as u32))
    }
    #[cfg(ss_burst)]
    fn dma_buffer(&self, index: u8) -> Option<u32> {
        let n=usize::from(index);
        #[cfg(ss_burst_main)]
        if n<super::BURST_SLOTS {
            return Some(DMA_LINES.0.get() as u32+u32::from(index)*64)
        }
        #[cfg(ss_bdma)]
        if let Some(offset)=n.checked_sub(super::BURST_SLOTS).filter(|n|*n<super::BDMA_SLOTS) {
            return Some(BDMA_LINES.0.get() as u32+offset as u32*64)
        }
        None
    }
    fn read_half(&mut self, a: u32) -> u16 {
        // SAFETY: the SPI register or validated RGB565 pixel is aligned.
        unsafe { read_volatile(a as *const u16) }
    }
    fn write_half(&mut self, a: u32, value: u16) {
        // SAFETY: validated static SPI route or owned RGB565 pixel.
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

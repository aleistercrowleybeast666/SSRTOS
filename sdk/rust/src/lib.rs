//! Typed application calls. The assembly veneers provide the actual ABI.
#![no_std]
extern "C" {
    fn ss_kernel_thread_exit() -> !;
    fn ss_kernel_fault_read(age: u32, fault: *mut Fault) -> i32;
    fn ss_kernel_time_now() -> u32;
    fn ss_kernel_job_complete() -> i32;
    fn ss_kernel_thread_budget(out: *mut Budget) -> i32;
    fn ss_kernel_thread_meter(out: *mut Meter) -> i32;
    fn ss_kernel_time_sleep(ticks: u32) -> i32;
    fn ss_kernel_thread_yield() -> i32;
    fn ss_kernel_thread_id() -> u16;
    fn ss_comm_notify_send(target: u16, bits: u32) -> i32;
    fn ss_comm_notify_wait(timeout: u32) -> i32;
    fn ss_comm_notify_take_try() -> u32;
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[repr(transparent)]
pub struct Error(pub i32);
pub use ss_core::{SsResult, FOREVER, INVALID_ID, MAX_INTERVAL};
impl Error {
    pub const INVALID: Self = Self(SsResult::Invalid as i32);
    pub const FULL: Self = Self(SsResult::Full as i32);
    pub const EMPTY: Self = Self(SsResult::Empty as i32);
    pub const TIMEOUT: Self = Self(SsResult::Timeout as i32);
    pub const DENIED: Self = Self(SsResult::Denied as i32);
    pub const BUSY: Self = Self(SsResult::Busy as i32);
    pub const STALE: Self = Self(SsResult::Stale as i32);
    pub const STATE: Self = Self(SsResult::State as i32);
    pub const OVERFLOW: Self = Self(SsResult::Overflow as i32);
    pub const CONTEXT: Self = Self(SsResult::Context as i32);
    pub const FAULT: Self = Self(SsResult::Fault as i32);
    pub const UNSUPPORTED: Self = Self(SsResult::Unsupported as i32);
    pub const EXHAUSTED: Self = Self(SsResult::Exhausted as i32);
    pub const OWNER_DIED: Self = Self(SsResult::OwnerDied as i32);
    pub const PARTIAL: Self = Self(SsResult::Partial as i32);
    pub const DEADLOCK: Self = Self(SsResult::Deadlock as i32);
    pub const CANCELLED: Self = Self(SsResult::Cancelled as i32);
    pub const WOULD_BLOCK: Self = Self(SsResult::WouldBlock as i32);
    pub const EXPIRED: Self = Self(SsResult::Expired as i32);
    pub const IO: Self = Self(SsResult::Io as i32);
}
pub type Result<T = ()> = core::result::Result<T, Error>;
fn checked(status: i32) -> Result {
    if status == 0 {
        Ok(())
    } else {
        Err(Error(status))
    }
}
/// Terminate a simulated firmware self-test with a numeric status.
/// Available only under the builder's simulation configuration.
#[cfg(ss_simulation)]
pub fn finish_test(code: u32) -> ! {
    extern "C" {
        fn ss_arch_simulation_end(code: u32) -> !;
    }
    // SAFETY: the ABI accepts any u32 and does not borrow user memory.
    unsafe { ss_arch_simulation_end(code) }
}

/// Raw register values from a retained MPU fault record. The numeric kind
/// and exception fields remain integers even when the port adds new codes.
#[repr(C)]
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Fault {
    pub kind: u32,
    pub app: u32,
    pub thread: u32,
    pub generation: u32,
    pub tick: u32,
    pub pc: u32,
    pub sp: u32,
    pub status: u32,
    pub address: u32,
    pub exception_return: u32,
}
const _: () = assert!(core::mem::size_of::<Fault>() == 40);

/// Terminate this thread. As with returning through the entry trampoline,
/// explicit exit itself does not run destructors for values still in scope.
pub fn exit() -> ! {
    // SAFETY: the entry has no arguments and never resumes this thread.
    unsafe { ss_kernel_thread_exit() }
}

/// Age zero selects the newest retained record. MPU images only.
pub fn fault(age: u32) -> Result<Fault> {
    let mut fault = Fault::default();
    // SAFETY: the kernel writes ten aligned words during this call only.
    checked(unsafe { ss_kernel_fault_read(age, &mut fault) })?;
    Ok(fault)
}

pub fn now() -> u32 {
    unsafe { ss_kernel_time_now() }
}
#[derive(Debug, Clone, Copy, Default)]
#[repr(C)]
pub struct Budget {
    pub thread_remaining: u32,
    pub app_remaining: u32,
    pub thread_exhaustions: u32,
    pub app_exhaustions: u32,
    pub missed_deadlines: u32,
    pub frame_phase: u32,
    pub thread_used_low: u32,
    pub app_used_low: u32,
}
/// Counts of settled intervals. The running interval is still open.
#[derive(Debug, Clone, Copy, Default)]
#[repr(C)]
pub struct Meter {
    pub counts_per_tick: u32,
    pub thread_counts_low: u32,
    pub thread_counts_high: u32,
    pub app_counts_low: u32,
    pub app_counts_high: u32,
    pub thread_partial: u32,
    pub app_partial: u32,
    pub thread_intervals: u32,
    pub app_intervals: u32,
    pub thread_peak_excess: u32,
    pub app_peak_excess: u32,
    pub app_budget_irqs: u32,
    pub app_peak_svc: u32,
}

pub fn meter() -> Result<Meter> {
    let mut value = Meter::default();
    // SAFETY: the kernel copies thirteen aligned words during this call.
    checked(unsafe { ss_kernel_thread_meter(&mut value) })?;
    Ok(value)
}

pub fn complete() -> Result {
    checked(unsafe { ss_kernel_job_complete() })
}
pub fn budget() -> Result<Budget> {
    let mut value = Budget::default();
    checked(unsafe { ss_kernel_thread_budget(&mut value) })?;
    Ok(value)
}
pub fn sleep(ticks: u32) -> Result {
    checked(unsafe { ss_kernel_time_sleep(ticks) })
}
pub fn yield_now() -> Result {
    checked(unsafe { ss_kernel_thread_yield() })
}
pub fn thread_id() -> u16 {
    unsafe { ss_kernel_thread_id() }
}
pub fn notify(target: u16, bits: u32) -> Result {
    checked(unsafe { ss_comm_notify_send(target, bits) })
}
pub fn wait(timeout: u32) -> Result {
    checked(unsafe { ss_comm_notify_wait(timeout) })
}
pub fn take() -> Option<core::num::NonZeroU32> {
    core::num::NonZeroU32::new(unsafe { ss_comm_notify_take_try() })
}

mod block;
pub mod dynamic;

pub mod comm {
    pub use super::block::Block;
    use super::{checked, Result};
    extern "C" {
        fn ss_comm_semaphore_take(id: u16, timeout: u32) -> i32;
        fn ss_comm_semaphore_give(id: u16) -> i32;
        fn ss_comm_mutex_lock(id: u16, timeout: u32) -> i32;
        fn ss_comm_mutex_unlock(id: u16) -> i32;
        fn ss_comm_mutex_repair(id: u16) -> i32;
        fn ss_comm_queue_send(id: u16, value: u32, timeout: u32) -> i32;
        fn ss_comm_queue_receive(id: u16, value: *mut u32, timeout: u32) -> i32;
        fn ss_comm_event_post(id: u16, bits: u32) -> i32;
        fn ss_comm_event_wait(id: u16, mask: u32, options: u32, timeout: u32) -> i32;
        fn ss_comm_event_clear(id: u16, bits: u32) -> i32;
        fn ss_comm_stream_write_try(id: u16, data: *const u8, len: u32, used: *mut u32) -> i32;
        fn ss_comm_stream_read_try(id: u16, data: *mut u8, len: u32, used: *mut u32) -> i32;
        fn ss_comm_message_send_try(id: u16, data: *const u8, len: u32) -> i32;
        fn ss_comm_message_receive_try(id: u16, data: *mut u8, len: u32, used: *mut u32) -> i32;
        fn ss_comm_waitset_wait(id: u16, ready: *mut u32, timeout: u32) -> i32;
    }
    pub const MAX_BYTES: usize = 256;

    fn count(len: usize) -> Result<u32> {
        if (1..=MAX_BYTES).contains(&len) {
            Ok(len as u32)
        } else {
            Err(super::Error::INVALID)
        }
    }

    /// Copy even a flash literal through the current stack. No application
    /// pointer is retained across a successful transfer or a failed one.
    #[inline(never)]
    pub fn write_stream(id: u16, data: &[u8]) -> Result<usize> {
        let len = count(data.len())?;
        let mut local = [0u8; MAX_BYTES];
        local[..data.len()].copy_from_slice(data);
        let mut used = 0;
        checked(unsafe { ss_comm_stream_write_try(id, local.as_ptr(), len, &mut used) })?;
        Ok(used as usize)
    }

    /// The output slice must be in the calling thread's active stack.
    pub fn read_stream(id: u16, out: &mut [u8]) -> Result<usize> {
        let len = count(out.len())?;
        let mut used = 0;
        checked(unsafe { ss_comm_stream_read_try(id, out.as_mut_ptr(), len, &mut used) })?;
        Ok(used as usize)
    }

    #[inline(never)]
    pub fn send_message(id: u16, data: &[u8]) -> Result {
        let len = count(data.len())?;
        let mut local = [0u8; MAX_BYTES];
        local[..data.len()].copy_from_slice(data);
        checked(unsafe { ss_comm_message_send_try(id, local.as_ptr(), len) })
    }

    #[must_use]
    #[derive(Clone, Copy, Debug, PartialEq, Eq)]
    pub enum MessageReceiveResult {
        Received(usize),
        TooSmall { required: usize },
        Failed(super::Error),
    }

    /// A short buffer leaves the entire message queued for a later attempt.
    pub fn receive_message(id: u16, out: &mut [u8]) -> MessageReceiveResult {
        let len = match count(out.len()) {
            Ok(value) => value,
            Err(e) => return MessageReceiveResult::Failed(e),
        };
        let mut used = 0;
        match checked(unsafe { ss_comm_message_receive_try(id, out.as_mut_ptr(), len, &mut used) })
        {
            Ok(()) => MessageReceiveResult::Received(used as usize),
            Err(super::Error::OVERFLOW) => MessageReceiveResult::TooSmall {
                required: used as usize,
            },
            Err(e) => MessageReceiveResult::Failed(e),
        }
    }

    /// Snapshot of readable members in configuration order, without consuming.
    pub fn wait_set(id: u16, timeout: u32) -> Result<u32> {
        let mut ready = 0;
        checked(unsafe { ss_comm_waitset_wait(id, &mut ready, timeout) })?;
        Ok(ready)
    }

    pub fn take(id: u16, timeout: u32) -> Result {
        checked(unsafe { ss_comm_semaphore_take(id, timeout) })
    }
    pub fn give(id: u16) -> Result {
        checked(unsafe { ss_comm_semaphore_give(id) })
    }
    pub fn lock(id: u16, timeout: u32) -> Result {
        checked(unsafe { ss_comm_mutex_lock(id, timeout) })
    }
    pub fn unlock(id: u16) -> Result {
        checked(unsafe { ss_comm_mutex_unlock(id) })
    }
    pub fn repair(id: u16) -> Result {
        checked(unsafe { ss_comm_mutex_repair(id) })
    }
    pub fn send(id: u16, value: u32, timeout: u32) -> Result {
        checked(unsafe { ss_comm_queue_send(id, value, timeout) })
    }
    pub fn receive(id: u16, timeout: u32) -> Result<u32> {
        let mut value = 0;
        checked(unsafe { ss_comm_queue_receive(id, &mut value, timeout) })?;
        Ok(value)
    }
    pub fn post(id: u16, bits: u32) -> Result {
        checked(unsafe { ss_comm_event_post(id, bits) })
    }
    pub fn clear(id: u16, bits: u32) -> Result {
        checked(unsafe { ss_comm_event_clear(id, bits) })
    }
    pub fn wait(id: u16, mask: u32, all: bool, consume: bool, timeout: u32) -> Result {
        checked(unsafe {
            ss_comm_event_wait(
                id,
                mask,
                u32::from(all) | (u32::from(consume) << 1),
                timeout,
            )
        })
    }
}

pub mod app {
    use super::{checked, Error, Result};
    #[repr(C)]
    #[derive(Debug, Default, Clone, Copy)]
    pub struct Delivery {
        pub delivered: u32,
        pub failed: u32,
        pub first_error: i32,
    }
    #[repr(C)]
    #[derive(Debug, Default, Clone, Copy)]
    pub struct Sample {
        pub value: u32,
        pub sequence: u32,
        pub tick_low: u32,
        pub tick_high: u32,
        pub generation: u32,
    }
    impl Sample {
        pub fn timestamp(self) -> u64 {
            (u64::from(self.tick_high) << 32) | u64::from(self.tick_low)
        }
    }
    #[repr(C)]
    #[derive(Debug, Default, Clone, Copy, PartialEq, Eq)]
    pub struct RecordInfo {
        pub sequence: u32,
        pub tick_low: u32,
        pub tick_high: u32,
        pub generation: u32,
        pub schema_version: u32,
    }
    const _: () = assert!(core::mem::size_of::<RecordInfo>() == 20);
    const _: () = assert!(core::mem::size_of::<Delivery>() == 12);
    impl RecordInfo {
        pub fn timestamp(self) -> u64 {
            (u64::from(self.tick_high) << 32) | u64::from(self.tick_low)
        }
    }
    extern "C" {
        fn ss_app_port_write_bytes(
            port: u16,
            data: *const u8,
            bytes: u32,
            report: *mut Delivery,
        ) -> i32;
        fn ss_app_port_read_bytes_try(
            port: u16,
            data: *mut u8,
            bytes: u32,
            info: *mut RecordInfo,
        ) -> i32;
        fn ss_app_port_write(port: u16, value: u32, result: *mut Delivery) -> i32;
        fn ss_app_port_read_try(port: u16, value: *mut Sample) -> i32;
        fn ss_app_port_wait(port: u16, timeout: u32) -> i32;
        fn ss_app_port_reply(port: u16, sequence: u32, value: u32) -> i32;
        fn ss_app_port_collect_try(port: u16, value: *mut Sample) -> i32;
    }
    /// Numeric state avoids assuming that a foreign discriminant is valid.
    #[repr(transparent)]
    #[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
    pub struct Phase(pub u32);
    impl Phase {
        pub const STOPPED: Self = Self(0);
        pub const STARTING: Self = Self(1);
        pub const RUNNING: Self = Self(2);
        pub const PAUSED: Self = Self(3);
        pub const STOPPING: Self = Self(4);
        pub const FAULTED: Self = Self(5);
    }

    #[repr(C)]
    #[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
    pub struct Status {
        pub phase: Phase,
        pub generation: u32,
        pub faults: u32,
    }
    const _: () = assert!(core::mem::size_of::<Status>() == 12);
    extern "C" {
        fn ss_app_start(app: u16) -> i32;
        fn ss_app_stop(app: u16) -> i32;
        fn ss_app_pause(app: u16) -> i32;
        fn ss_app_resume(app: u16) -> i32;
        fn ss_app_restart(app: u16) -> i32;
        fn ss_app_status(app: u16, status: *mut Status) -> i32;
    }
    // All lifecycle requests use the current caller's supervisor mask.
    // An accepted action is applied by the scheduler.
    pub fn start(app: u16) -> Result {
        checked(unsafe { ss_app_start(app) })
    }
    pub fn stop(app: u16) -> Result {
        checked(unsafe { ss_app_stop(app) })
    }
    pub fn pause(app: u16) -> Result {
        checked(unsafe { ss_app_pause(app) })
    }
    pub fn resume(app: u16) -> Result {
        checked(unsafe { ss_app_resume(app) })
    }
    pub fn restart(app: u16) -> Result {
        checked(unsafe { ss_app_restart(app) })
    }
    pub fn status(app: u16) -> Result<Status> {
        let mut value = Status::default();
        // SAFETY: the stack record lives until the synchronous copy returns.
        checked(unsafe { ss_app_status(app, &mut value) })?;
        Ok(value)
    }
    pub fn write(port: u16, value: u32) -> core::result::Result<Delivery, (Error, Delivery)> {
        let mut report = Delivery::default();
        match checked(unsafe { ss_app_port_write(port, value, &mut report) }) {
            Ok(()) => Ok(report),
            Err(e) => Err((e, report)),
        }
    }
    pub fn read(port: u16) -> Result<Sample> {
        let mut msg = Sample::default();
        checked(unsafe { ss_app_port_read_try(port, &mut msg) })?;
        Ok(msg)
    }
    /// A fixed record is copied synchronously from the caller's stack.
    /// On partial fanout the error carries all delivery masks.
    pub fn write_bytes(
        port: u16,
        data: &[u8],
    ) -> core::result::Result<Delivery, (Error, Delivery)> {
        let mut report = Delivery::default();
        if !(1..=ss_core::PORT_MESSAGE_MAX_BYTES).contains(&data.len()) {
            return Err((Error::INVALID, report));
        }
        // SAFETY: the slice and report are valid for this synchronous SVC.
        let code =
            unsafe { ss_app_port_write_bytes(port, data.as_ptr(), data.len() as u32, &mut report) };
        match checked(code) {
            Ok(()) => Ok(report),
            Err(e) => Err((e, report)),
        }
    }

    /// Exact length, stack storage. A size mismatch never consumes the FIFO.
    pub fn read_bytes(port: u16, data: &mut [u8]) -> Result<RecordInfo> {
        if !(1..=ss_core::PORT_MESSAGE_MAX_BYTES).contains(&data.len()) {
            return Err(Error::INVALID);
        }
        let mut info = RecordInfo::default();
        // SAFETY: both outputs are exclusive throughout the synchronous SVC.
        checked(unsafe {
            ss_app_port_read_bytes_try(port, data.as_mut_ptr(), data.len() as u32, &mut info)
        })?;
        Ok(info)
    }

    pub fn wait(port: u16, timeout: u32) -> Result {
        checked(unsafe { ss_app_port_wait(port, timeout) })
    }
    pub fn reply(port: u16, sequence: u32, value: u32) -> Result {
        checked(unsafe { ss_app_port_reply(port, sequence, value) })
    }
    pub fn collect(port: u16) -> Result<Sample> {
        let mut msg = Sample::default();
        checked(unsafe { ss_app_port_collect_try(port, &mut msg) })?;
        Ok(msg)
    }
}

pub mod driver {
    use super::{checked, Error, Result};
    #[repr(transparent)]
    #[derive(Clone, Copy, Debug)]
    pub struct Device(pub u16);
    pub use ss_core::usb::Command as UsbCommand;
    pub use ss_core::Region as SdramWindow;
    pub const LPTIM_PERIODIC:u32 = 1;
    pub const LPTIM_NOTIFY:u32 = 2;
    pub const LPTIM_NOTE:u32 = 1 << 30;
    #[repr(C)]
    #[derive(Default, Clone, Copy, Debug, PartialEq, Eq)]
    pub struct LptimSample {
        pub input_hz:u32,
        pub prescaler:u32,
        pub minimum_periodic:u32,
        pub default_counts:u32,
        pub state:u32,
        pub counts:u32,
        pub counter:u32,
        pub events:u32,
    }
    const _: () = assert!(core::mem::size_of::<LptimSample>() == 32);
    #[repr(C)]
    #[derive(Default, Clone, Copy, Debug, PartialEq, Eq)]
    pub struct FlashLayout {
        pub start: u32,
        pub bytes: u32,
        pub erase_bytes: u32,
        pub program_bytes: u32,
        /// 1 when the data partition is on a separate bank.
        pub rww: u32,
    }
    const _: () = assert!(core::mem::size_of::<FlashLayout>() == 20);

    /// One logical 32-byte NOR payload or a 4 KiB erase sector. Pass a
    /// byte address and keep it unchanged throughout the transaction.
    #[derive(Clone, Copy, Debug, PartialEq, Eq)]
    #[repr(u32)]
    pub enum NorAction {
        Read = 1, Program = 2, Erase = 3,
        PollRead = 257, PollProgram = 258, PollErase = 259,
        CancelRead = 513, CancelProgram = 514, CancelErase = 515,
    }

    /// Phases of a bounded, owner-only SD transfer.
    #[derive(Clone, Copy, Debug, PartialEq, Eq)]
    #[repr(u32)]
    pub enum CardAction {
        Read = 1, Program = 2,
        PollRead = 257, PollProgram = 258,
        CancelRead = 513, CancelProgram = 514,
    }

    /// Readable internal timer properties. Values are reported in
    /// microseconds, or as a boolean encoded by 0 and 1.
    #[derive(Clone, Copy, Debug, PartialEq, Eq)]
    #[repr(u32)]
    pub enum TimerField {
        PeriodUs = 0,
        PulseUs = 1,
        Running = 2,
        Compared = 3,
        Updated = 4,
    }

    #[repr(C)]
    #[derive(Clone, Copy, Debug)]
    pub struct CanFdPayload {
        pub length: u32,
        pub data: [u8; 64],
    }

    pub const CAN_EXTENDED: u32 = 1 << 31;
    pub const CAN_FD: u8 = 1;
    pub const CAN_BRS: u8 = 2;
    pub const CAN_ESI: u8 = 4;
    #[derive(Clone, Copy, Debug)]
    #[repr(C)]
    pub struct CanFrame {
        pub id: u32,
        pub length: u8,
        pub flags: u8,
        reserved: u16,
        pub data: [u8; 64],
    }
    impl CanFrame {
        pub const EMPTY: Self = Self {
            id: 0,
            length: 0,
            flags: 0,
            reserved: 0,
            data: [0; 64],
        };
        pub fn new(id: u32, flags: u8, data: &[u8]) -> Result<Self> {
            if data.len() > 64 {
                return Err(super::Error::INVALID);
            }
            let mut value = Self {
                id,
                flags,
                length: data.len() as u8,
                ..Self::EMPTY
            };
            value.data[..data.len()].copy_from_slice(data);
            Ok(value)
        }
        pub fn bytes(&self) -> &[u8] {
            &self.data[..self.length.min(64) as usize]
        }
    }
    #[derive(Clone, Copy, Debug, PartialEq, Eq, Default)]
    #[repr(transparent)]
    pub struct CanTxState(pub u32);
    impl CanTxState {
        pub const PENDING: Self = Self(0);
        pub const SENT: Self = Self(1);
        pub const ARBITRATION_LOST: Self = Self(2);
        pub const TX_ERROR: Self = Self(3);
        pub const CANCELLED: Self = Self(4);
        pub const TIMEOUT: Self = Self(5);
        pub const BUS_OFF: Self = Self(6);
        pub const DISTURBED: Self = Self(7);
        pub const CANCELLING: Self = Self(8);
        pub const ISOLATED: Self = Self(9);
        pub const RETRYING: Self = Self(10);
        pub fn terminal(self) -> bool {
            !matches!(self, Self::PENDING | Self::CANCELLING | Self::RETRYING)
        }
    }
    #[derive(Clone, Copy, Debug, Default)]
    #[repr(C)]
    pub struct CanTxStatus {
        pub state: CanTxState,
        pub submissions: u32,
        pub mailbox: u32,
        pub abort_cause: CanTxState,
    }
    #[derive(Clone, Copy, Debug, Default)]
    #[repr(C)]
    pub struct CanDiagnostics {
        pub flags: u32,
        pub pending_mask: u32,
        pub fifo0: u32,
        pub fifo1: u32,
        pub tx_error_count: u32,
        pub rx_error_count: u32,
        pub last_error: u32,
        pub protocol_status: u32,
    }
    pub const PACKET_BYTES: usize = 64;

    #[repr(u32)]
    #[derive(Clone, Copy)]
    pub enum Dma2dCommand {
        Fill = 0,
        Copy = 1,
        Upload = 2,
        Read = 3,
    }

    /// RGB565 coordinates and dimensions in pixels. Initialize unused fields to zero.
    #[repr(C)]
    #[derive(Clone, Copy, Default)]
    pub struct Dma2dRequest {
        pub generation: u32,
        pub x: u16,
        pub y: u16,
        pub width: u16,
        pub height: u16,
        pub source_x: u16,
        pub source_y: u16,
        pub color: u16,
        pub reserved: u16,
        pub pixels: [u16; 24],
    }
    const _: () = assert!(core::mem::size_of::<Dma2dRequest>() == 68);

    #[repr(C)]
    struct BusFrameRequest {
        tx_length: u32,
        rx_length: u32,
        generation: u32,
    }
    #[repr(C)]
    struct BusFrameWrite {
        offset: u32,
        length: u32,
        data: [u8; PACKET_BYTES],
    }
    /// One completed frame can span several replies. Offset and total count bytes.
    #[repr(C)]
    #[derive(Clone, Copy, Debug)]
    pub struct BusFrameReply {
        pub offset: u32,
        pub total: u32,
        length: u32,
        data: [u8; PACKET_BYTES],
    }
    impl BusFrameReply {
        pub fn bytes(&self) -> &[u8] {
            &self.data[..self.length as usize]
        }
        pub fn is_last(&self) -> bool {
            self.offset.checked_add(self.length) == Some(self.total)
        }
    }
    const _: () = assert!(core::mem::size_of::<BusFrameRequest>() == 12);
    const _: () = assert!(core::mem::size_of::<BusFrameWrite>() == 72);
    const _: () = assert!(core::mem::size_of::<BusFrameReply>() == 76);

    #[repr(C)]
    struct BusRequest {
        tx_length: u32,
        rx_length: u32,
        generation: u32,
        data: [u8; PACKET_BYTES],
    }
    impl BusRequest {
        fn new(tx: &[u8], receive: usize) -> Result<Self> {
            if tx.len() > PACKET_BYTES || receive > PACKET_BYTES || tx.len() + receive == 0 {
                return Err(super::Error::INVALID);
            }
            let mut request = Self {
                tx_length: tx.len() as u32,
                rx_length: receive as u32,
                generation: 0,
                data: [0; PACKET_BYTES],
            };
            request.data[..tx.len()].copy_from_slice(tx);
            Ok(request)
        }
    }

    #[repr(C)]
    #[derive(Clone, Copy, Debug)]
    pub struct DriverPacket {
        length: u32,
        data: [u8; PACKET_BYTES],
    }
    impl DriverPacket {
        fn empty() -> Self {
            Self {
                length: 0,
                data: [0; PACKET_BYTES],
            }
        }
        pub fn bytes(&self) -> &[u8] {
            &self.data[..self.length as usize]
        }
    }
    const _: () = assert!(core::mem::size_of::<BusRequest>() == 76);
    const _: () = assert!(core::mem::size_of::<DriverPacket>() == 68);

    extern "C" {
        fn ss_driver_nor_try(id:u16, code:u32, address:u32, data:*mut u8, bytes:u32)->i32;
        fn ss_driver_card_try(id:u16, code:u32, first:u32, blocks:u32, data:*mut u8)->i32;
        fn ss_driver_sdram_window(id:u16, rights:u32, range:*mut SdramWindow)->i32;
        fn ss_driver_sdram_read_word(id:u16, offset:u32, value:*mut u32)->i32;
        fn ss_driver_sdram_write_word(id:u16, offset:u32, value:u32)->i32;
        fn ss_driver_usb_control(id:u16,cmd:UsbCommand,arg:u32,value:*mut u32)->i32;
        fn ss_driver_usb_write_try(id:u16,address:u32,packet:*const DriverPacket)->i32;
        fn ss_driver_usb_read_try(id:u16,address:u32,capacity:u32,packet:*mut DriverPacket)->i32;
        fn ss_driver_rtc_read_try(id:u16,seconds:*mut u32)->i32;
        fn ss_driver_rtc_set_start(id:u16,seconds:u32)->i32;
        fn ss_driver_rtc_set_status(id:u16)->i32;
        fn ss_driver_watchdog_status(id:u16,status:*mut u32)->i32;
        fn ss_driver_watchdog_refresh_try(id:u16)->i32;
        fn ss_driver_i2c_recover_start(id: u16, timeout: u32, generation: *mut u32) -> i32;
        fn ss_driver_adc_scan_start(id: u16, timeout: u32, generation: *mut u32) -> i32;
        fn ss_driver_dma2d_start(id: u16, command: u32, request: *mut Dma2dRequest, timeout: u32) -> i32;
        fn ss_driver_uart_irq_start(id: u16, endpoint: u32, req: *mut BusRequest, timeout: u32) -> i32;
        fn ss_driver_uart_dma_start(id: u16, endpoint: u32, req: *mut BusRequest, timeout: u32) -> i32;
        fn ss_driver_spi_start(id: u16, cs: u32, req: *mut BusRequest, timeout: u32) -> i32;
        fn ss_driver_i2c_start(id: u16, address: u32, req: *mut BusRequest, timeout: u32) -> i32;
        fn ss_driver_bus_poll_try(id: u16, generation: u32, packet: *mut DriverPacket) -> i32;
        fn ss_driver_bus_cancel(id: u16, generation: u32) -> i32;
        fn ss_driver_bus_frame_start(id: u16, endpoint: u32, req: *mut BusFrameRequest, timeout: u32) -> i32;
        fn ss_driver_bus_frame_write(id: u16, generation: u32, part: *const BusFrameWrite) -> i32;
        fn ss_driver_bus_frame_read_try(id: u16, generation: u32, part: *mut BusFrameReply) -> i32;
        fn ss_driver_uart_read_try(id: u16, packet: *mut DriverPacket) -> i32;
        fn ss_driver_gpio_write(id: u16, pin: u32, high: u32) -> i32;
        fn ss_driver_gpio_edge_try(id:u16,pin:u32,level:*mut u32)->i32;
        fn ss_driver_gpio_read(id: u16, pin: u32, level: *mut u32) -> i32;
        fn ss_driver_uart_send_try(id: u16, byte: u32) -> i32;
        fn ss_driver_uart_receive_try(id: u16, byte: *mut u32) -> i32;
        fn ss_driver_spi_transfer(id: u16, cs: u32, tx: u32, rx: *mut u32) -> i32;
        fn ss_driver_spi_transfer_word(id: u16, cs: u32, tx: u32, rx: *mut u32) -> i32;
        fn ss_driver_i2c_read(id: u16, address: u32, reg: u32, value: *mut u32) -> i32;
        fn ss_driver_i2c_write(id: u16, address: u32, reg: u32, value: u32) -> i32;
        fn ss_driver_can_submit_try(
            id: u16,
            frame: *const CanFrame,
            timeout: u32,
            ticket: *mut u32,
        ) -> i32;
        fn ss_driver_can_status(id: u16, ticket: u32, status: *mut CanTxStatus) -> i32;
        fn ss_driver_can_cancel(id: u16, ticket: u32) -> i32;
        fn ss_driver_can_read_try(id: u16, fifo: u32, frame: *mut CanFrame) -> i32;
        fn ss_driver_can_diagnostics(id: u16, report: *mut CanDiagnostics) -> i32;
        fn ss_driver_can_recover(id: u16) -> i32;
        fn ss_driver_can_send(id: u16, frame: u32, data: u32) -> i32;
        fn ss_driver_can_receive_try(id: u16, frame: u32, data: *mut u32) -> i32;
        fn ss_driver_fdcan_send_try(id: u16, frame: u32, data: *const u8, len: u32) -> i32;
        fn ss_driver_fdcan_receive_try(id: u16, frame: u32, out: *mut CanFdPayload) -> i32;
        fn ss_driver_adc_read(id: u16, channel: u32, sample: *mut u32) -> i32;
        fn ss_driver_uart_lin_send_break_try(id: u16) -> i32;
        fn ss_driver_uart_lin_take_break_try(id: u16) -> i32;
        fn ss_driver_uart_tx_complete_try(id: u16) -> i32;
        fn ss_driver_dac_write(id: u16, channel: u32, value: u32) -> i32;
        fn ss_driver_dac_write_pair(id: u16, first: u32, second: u32) -> i32;
        fn ss_driver_pwm_write(id: u16, channel: u32, pulse: u32) -> i32;
        fn ss_driver_qspi_identify(id: u16, index: u32, value: *mut u32) -> i32;
        fn ss_driver_timer_capture_try(id:u16,channel:u32,value:*mut u32)->i32;
        fn ss_driver_timer_read(id: u16, ticks: *mut u32) -> i32;
        fn ss_driver_timer_configure(id: u16, period_us: u32) -> i32;
        fn ss_driver_timer_run(id: u16, running: u32) -> i32;
        fn ss_driver_timer_reset(id: u16) -> i32;
        fn ss_driver_timer_query(id: u16, field: u32, value: *mut u32) -> i32;
    }
    pub mod rights {
        pub const READ: u32 = 1;
        pub const WRITE: u32 = 2;
        pub const CONFIGURE: u32 = 4;
        pub const MANAGE: u32 = 8;
        pub const RESET: u32 = 16;
        pub const DMA: u32 = 32;
    }

    extern "C" {
        fn ss_driver_device_check(device: u16, rights: u32, first: u32, last: u32) -> i32;
        fn ss_driver_lptim_start(id:u16,counts:u32,flags:u32,timeout_ticks:u32)->i32;
        fn ss_driver_lptim_sample(id:u16,sample:*mut LptimSample)->i32;
        fn ss_driver_lptim_take(id:u16,events:*mut u32)->i32;
        fn ss_driver_lptim_cancel(id:u16)->i32;
        fn ss_driver_flash_layout(id:u16, layout:*mut FlashLayout)->i32;
        fn ss_driver_flash_data_read(id:u16, address:u32, out:*mut u32)->i32;
        fn ss_driver_flash_erase_start(id:u16, address:u32)->i32;
        fn ss_driver_flash_program_start(id:u16, address:u32, data:*const u32, words:u32)->i32;
        fn ss_driver_flash_complete_try(id:u16)->i32;
        fn ss_driver_flash_read(id: u16, address: u32, out: *mut u32) -> i32;
        fn ss_driver_sd_read_try(id: u16, lba: u32, block: *mut u8) -> i32;
        fn ss_driver_sdio_command(id: u16, index: u32, arg: u32, out: *mut u32) -> i32;
        fn ss_driver_uart_transmit_async(id: u16, source: *const u8, len: u32, timeout: u32)
            -> i32;
        fn ss_driver_uart_completion_try(id: u16) -> i32;
    }
    impl Device {
        /// MPU grant query. A query never replaces the check at use.
        pub fn check(self, rights: u32, first: u32, last: u32) -> Result {
            checked(unsafe { ss_driver_device_check(self.0, rights, first, last) })
        }
        /// Standard flat mapping only. Rights 1 = read, 2 = write, 3 = both.
        pub fn sdram_window(self, rights: u32, offset: u32, size: u32) -> Result<SdramWindow> {
            let mut range = SdramWindow { base: offset, size };
            // SAFETY: repr(C) region exists for the entire synchronous call.
            checked(unsafe { ss_driver_sdram_window(self.0, rights, &mut range) })?;
            Ok(range)
        }
        pub fn sdram_read_word(self, offset: u32) -> Result<u32> {
            let mut value = 0;
            // SAFETY: aligned word stays live throughout the C adapter.
            checked(unsafe { ss_driver_sdram_read_word(self.0, offset, &mut value) })?;
            Ok(value)
        }
        pub fn sdram_write_word(self, offset: u32, value: u32) -> Result {
            // SAFETY: copy-only arguments. The SDK checks the full destination span.
            checked(unsafe { ss_driver_sdram_write_word(self.0, offset, value) })
        }
        /// Use counts=0 to choose the static period. A lease always has an end.
        pub fn lptim_start(self, counts:u32, flags:u32, timeout_ticks:u32) -> Result {
            // SAFETY: the SVC checks all scalar arguments and the notification slot.
            checked(unsafe { ss_driver_lptim_start(self.0, counts, flags, timeout_ticks) })
        }
        pub fn lptim_sample(self) -> Result<LptimSample> {
            let mut sample=LptimSample::default();
            // SAFETY: the aligned repr(C) sample is live throughout the call.
            checked(unsafe { ss_driver_lptim_sample(self.0,&mut sample) })?;
            Ok(sample)
        }
        pub fn lptim_take(self) -> Result<u32> {
            let mut events=0;
            // SAFETY: the SVC copies one checked word synchronously.
            checked(unsafe { ss_driver_lptim_take(self.0,&mut events) })?;
            Ok(events)
        }
        pub fn lptim_cancel(self) -> Result {
            // SAFETY: scalar device id, ownership checked on the target.
            checked(unsafe { ss_driver_lptim_cancel(self.0) })
        }
        /// Geometry of the separately authorized data area.
        pub fn flash_layout(self) -> Result<FlashLayout> {
            let mut region = FlashLayout::default();
            // SAFETY: exclusive, aligned five-word record lives across the call.
            checked(unsafe { ss_driver_flash_layout(self.0, &mut region) })?;
            Ok(region)
        }
        pub fn flash_data_read(self, address: u32) -> Result<u32> {
            let mut value = 0;
            // SAFETY: the checked driver copies one word into a live local.
            checked(unsafe { ss_driver_flash_data_read(self.0, address, &mut value) })?;
            Ok(value)
        }
        /// Submit exactly one erase unit at an absolute page/sector start.
        pub fn flash_erase_start(self, address: u32) -> Result {
            // SAFETY: scalar arguments. The driver checks the entire unit.
            checked(unsafe { ss_driver_flash_erase_start(self.0, address) })
        }
        /// One program unit. Pass one zero-extended halfword for F1.
        pub fn flash_program_start(self, address: u32, words: &[u32]) -> Result {
            if !matches!(words.len(), 1|2|8) {
                return Err(Error::INVALID);
            }
            let mut data = [0; 8];
            data[..words.len()].copy_from_slice(words);
            // SAFETY: the driver copies the checked stack slice before returning.
            checked(unsafe { ss_driver_flash_program_start(self.0, address, data.as_ptr(), words.len() as u32) })
        }
        /// Collect a terminal result or retry after WOULD_BLOCK.
        pub fn flash_complete_try(self) -> Result {
            // SAFETY: device ID only. The issuing thread must match.
            checked(unsafe { ss_driver_flash_complete_try(self.0) })
        }
        pub fn flash_read(self, address: u32) -> Result<u32> {
            let mut out = 0;
            // SAFETY: the address is an endpoint checked by the driver.
            checked(unsafe { ss_driver_flash_read(self.0, address, &mut out) })?;
            Ok(out)
        }
        /// Poll the same sector until success or a terminal error.
        /// The destination must be on this thread's stack.
        pub fn sd_read_try(self, lba: u32, block: &mut [u8; 512]) -> Result<()> {
            // SAFETY: exclusive borrow covers the synchronous copy, and
            // no application pointer survives the syscall.
            checked(unsafe { ss_driver_sd_read_try(self.0, lba, block.as_mut_ptr()) })
        }
        pub fn sdio_command(self, index: u8, arg: u32) -> Result<u32> {
            let mut out = 0;
            // SAFETY: response is a single caller-owned stack word.
            checked(unsafe { ss_driver_sdio_command(self.0, index.into(), arg, &mut out) })?;
            Ok(out)
        }
        /// Submit at most 64 bytes. The kernel takes its own staging copy.
        pub fn transmit_async(self, bytes: &[u8], timeout: u32) -> Result {
            if !(1..=64).contains(&bytes.len()) {
                return Err(super::Error::INVALID);
            }
            let mut local = [0u8; 64];
            local[..bytes.len()].copy_from_slice(bytes);
            // SAFETY: the SVC copies synchronously; DMA never owns this pointer.
            checked(unsafe {
                ss_driver_uart_transmit_async(self.0, local.as_ptr(), bytes.len() as u32, timeout)
            })
        }
        pub fn completion_try(self) -> Result {
            checked(unsafe { ss_driver_uart_completion_try(self.0) })
        }
        pub fn set_pin(self, pin: u8, high: bool) -> Result {
            checked(unsafe { ss_driver_gpio_write(self.0, pin.into(), high.into()) })
        }
        /// Arm or consume an EXTI sample. Edges coalesce until consumption.
        pub fn gpio_edge_try(self,pin:u8)->Result<bool>{
            let mut value=0;
            // SAFETY: only the typed local output is writable during this call.
            checked(unsafe{ss_driver_gpio_edge_try(self.0,pin.into(),&mut value)})?;
            Ok(value!=0)
        }
        pub fn pin(self, pin: u8) -> Result<bool> {
            let mut v = 0;
            checked(unsafe { ss_driver_gpio_read(self.0, pin.into(), &mut v) })?;
            Ok(v != 0)
        }
        /// Polling transfer for a configured 7, 8 or 9 data bit UART.
        pub fn uart_send_word(self, v: u16) -> Result {
            checked(unsafe { ss_driver_uart_send_try(self.0, v.into()) })
        }
        pub fn uart_receive_word(self) -> Result<u16> {
            let mut v = 0;
            checked(unsafe { ss_driver_uart_receive_try(self.0, &mut v) })?;
            Ok(v as u16)
        }
        pub fn send_byte(self, v: u8) -> Result {
            checked(unsafe { ss_driver_uart_send_try(self.0, v.into()) })
        }
        pub fn receive_byte(self) -> Result<u8> {
            let mut v = 0;
            checked(unsafe { ss_driver_uart_receive_try(self.0, &mut v) })?;
            u8::try_from(v).map_err(|_| super::Error::OVERFLOW)
        }
        /// Advance one owner-only serial NOR phase. Provide a live stack
        /// block only at Program start or PollRead. No implicit erase.
        pub fn nor_try(self, action: NorAction, address: u32, data: Option<&mut [u8; 32]>) -> Result {
            let (ptr, bytes) = match (action, data) {
                (NorAction::Program | NorAction::PollRead, Some(buf)) => (buf.as_mut_ptr(), 32),
                (NorAction::Program | NorAction::PollRead, None) | (_, Some(_)) => return Err(Error::INVALID),
                (_, None) => (core::ptr::null_mut(), 0),
            };
            // SAFETY: the C bridge verifies this is the generated NOR
            // owner's device before dispatch. A 32-byte block must never
            // reach a card path which would expect a 512-byte sector.
            // The copy is synchronous and retains no application pointer.
            checked(unsafe { ss_driver_nor_try(self.0, action as u32, address, ptr, bytes) })
        }

        /// Supply a stack slice for Program and PollRead only. Match the
        /// original sector and count on each subsequent poll or cancel.
        pub fn card_try(self, action: CardAction, first: u32, blocks: u8, data: Option<&mut [u8]>) -> Result {
            if !(1..=4).contains(&blocks) || first.checked_add(u32::from(blocks)-1).is_none() {
                return Err(super::Error::INVALID);
            }
            let ptr = match (action,data) {
                (CardAction::Program | CardAction::PollRead,Some(buf)) if buf.len()==usize::from(blocks)*512 => buf.as_mut_ptr(),
                (CardAction::Read | CardAction::PollProgram | CardAction::CancelRead | CardAction::CancelProgram,None) => core::ptr::null_mut(),
                _ => return Err(super::Error::INVALID),
            };
            // SAFETY: the slice is exclusive and exactly matches the copy
            // extent. The driver copies synchronously, retaining no pointer.
            checked(unsafe { ss_driver_card_try(self.0, action as u32, first, blocks.into(), ptr) })
        }
        /// Coherent UTC seconds in the range 2000..2099.
        pub fn usb_control(self, command: UsbCommand, arg: u32) -> Result<u32> {
            let mut value = 0;
            // SAFETY: live aligned stack word, synchronous return.
            checked(unsafe { ss_driver_usb_control(self.0, command, arg, &mut value) })?;
            Ok(value)
        }
        pub fn usb_write_try(self, address: u8, data: &[u8]) -> Result {
            if data.len() > PACKET_BYTES { return Err(Error::OVERFLOW) }
            let mut packet = DriverPacket::empty();
            packet.length = data.len() as u32;
            packet.data[..data.len()].copy_from_slice(data);
            // SAFETY: the driver consumes the bounded prefix without retaining a pointer.
            checked(unsafe { ss_driver_usb_write_try(self.0, address.into(), &packet) })
        }
        pub fn usb_read_try(self, address: u8, capacity: u8) -> Result<DriverPacket> {
            let mut packet = DriverPacket::empty();
            // SAFETY: fixed output record, driver validates capacity <= 64.
            checked(unsafe { ss_driver_usb_read_try(self.0, address.into(), capacity.into(), &mut packet) })?;
            if packet.length > u32::from(capacity) || packet.length > PACKET_BYTES as u32 {return Err(Error::IO)}
            Ok(packet)
        }
        pub fn rtc_read_try(self)->Result<u32>{
            let mut v=0;
            // SAFETY: output lives through this synchronous call.
            checked(unsafe {ss_driver_rtc_read_try(self.0,&mut v)})?;
            Ok(v)
        }
        /// Submit a bounded update. Wait for rtc_set_status before resubmitting.
        pub fn rtc_set_start(self,seconds:u32)->Result{
            // SAFETY: scalar arguments are validated by the RTC service.
            checked(unsafe {ss_driver_rtc_set_start(self.0,seconds)})
        }
        /// Consume completion from the submitting thread.
        pub fn rtc_set_status(self)->Result{
            // SAFETY: handle, owner and thread are checked by the service.
            checked(unsafe {ss_driver_rtc_set_status(self.0)})
        }
        /// IWDG_SR[2:0] or WWDG_CR[7:0]. IWDG does not expose its live counter.
        pub fn watchdog_status(self)->Result<u32>{
            let mut v=0;
            // SAFETY: writable local word lives throughout the synchronous call.
            checked(unsafe { ss_driver_watchdog_status(self.0,&mut v) })?;
            Ok(v)
        }
        /// Exclusive application-owned refresh in Standard only.
        pub fn watchdog_refresh_try(self)->Result{
            // SAFETY: device handle is a scalar, rechecked against the grant table.
            checked(unsafe {ss_driver_watchdog_refresh_try(self.0)})
        }
        /// Explicit single-master bus recovery, at most one step per kernel tick.
        pub fn i2c_recover_start(self, timeout: u32) -> Result<u32> {
            let mut generation = 0;
            // SAFETY: output is a writable stack word for this call.
            checked(unsafe { ss_driver_i2c_recover_start(self.0,timeout,&mut generation) })?;
            Ok(generation)
        }
        /// Collect a static ADC sequence. Poll the ticket for little-endian u16 samples.
        pub fn adc_scan_start(self, timeout: u32) -> Result<u32> {
            let mut generation = 0;
            // SAFETY: output is a writable stack word for this call.
            checked(unsafe { ss_driver_adc_scan_start(self.0,timeout,&mut generation) })?;
            Ok(generation)
        }
        /// Full fill before access. Copy non-overlapping rectangles, upload up to
        /// 24 pixels or poll for up to 32 little-endian pixels from a single row.
        pub fn dma2d_start(self, command: Dma2dCommand, mut request: Dma2dRequest, timeout: u32) -> Result<u32> {
            // SAFETY: writable local copy, checked layout, synchronous copy in SVC.
            checked(unsafe { ss_driver_dma2d_start(self.0, command as u32, &mut request, timeout) })?;
            Ok(request.generation)
        }
        /// Interrupt UART. TX plus RX limit <= 64 bytes. With idle=1 the receiver
        /// may return a nonempty prefix. Nine-bit frames use little-endian pairs.
        /// Completion includes the last stop bit of TX.
        pub fn uart_irq_start(self, tx: &[u8], receive: usize, timeout: u32) -> Result<u32> {
            let mut request = BusRequest::new(tx, receive)?;
            // SAFETY: the kernel copies the request during the call.
            checked(unsafe { ss_driver_uart_irq_start(self.0,0,&mut request,timeout) })?;
            Ok(request.generation)
        }
        /// UART DMA. The kernel copies TX and can deliver a short IDLE-terminated RX.
        /// Nine-bit payloads use little-endian pairs and even byte counts.
        pub fn uart_dma_start(self, tx: &[u8], receive: usize, timeout: u32) -> Result<u32> {
            let mut request = BusRequest::new(tx, receive)?;
            // SAFETY: stack storage is borrowed only during the synchronous copy.
            checked(unsafe { ss_driver_uart_dma_start(self.0,0,&mut request,timeout) })?;
            Ok(request.generation)
        }
        /// Start 1..=64 full-duplex bytes under one active-low select.
        pub fn spi_start(self, cs: u8, tx: &[u8], timeout: u32) -> Result<u32> {
            self.spi_exchange_start(cs,tx,tx.len(),timeout)
        }
        /// Full duplex has equal byte counts. In single-wire mode select
        /// exactly one direction, with no transmit bytes on reception.
        pub fn spi_exchange_start(self,cs:u8,tx:&[u8],receive:usize,timeout:u32)->Result<u32>{
            let mut request = BusRequest::new(tx, receive)?;
            // SAFETY: the service copies only the initialized request prefix.
            checked(unsafe { ss_driver_spi_start(self.0, cs.into(), &mut request, timeout) })?;
            Ok(request.generation)
        }
        /// Write, read, or write then read using a repeated START.
        pub fn i2c_start(
            self,
            address: u8,
            tx: &[u8],
            receive: usize,
            timeout: u32,
        ) -> Result<u32> {
            self.i2c_start_at(address.into(),tx,receive,timeout)
        }
        /// Use an unshifted address in the statically configured 7- or 10-bit namespace.
        pub fn i2c_start_at(self, address:u16, tx:&[u8], receive:usize, timeout:u32)->Result<u32>{
            let mut request = BusRequest::new(tx, receive)?;
            // SAFETY: request storage is borrowed only for this synchronous copy.
            checked(unsafe { ss_driver_i2c_start(self.0, address.into(), &mut request, timeout) })?;
            Ok(request.generation)
        }
        /// Reserve one SPI, I2C or UART request up to the configured frame_bytes.
        /// Endpoint selects CS, an unshifted address or UART endpoint zero.
        /// Upload, wire activity and draining together share one tick deadline.
        pub fn bus_frame_start(self, endpoint: u32, tx: usize, rx: usize, timeout: u32) -> Result<u32> {
            if tx > 4096 || rx > 4096 || tx + rx == 0 {
                return Err(super::Error::INVALID);
            }
            let mut req = BusFrameRequest {tx_length: tx as u32, rx_length: rx as u32, generation: 0};
            // SAFETY: the selected instance is resolved in the kernel. Only
            // the stack record is borrowed until the synchronous copy returns.
            checked(unsafe { ss_driver_bus_frame_start(self.0, endpoint, &mut req, timeout) })?;
            Ok(req.generation)
        }
        /// Append 1..64 bytes at the next offset. The final write starts I/O.
        pub fn bus_frame_write(self, generation: u32, offset: usize, bytes: &[u8]) -> Result {
            if bytes.is_empty() || bytes.len() > PACKET_BYTES || offset > 4096 - bytes.len() {
                return Err(super::Error::INVALID);
            }
            let mut part = BusFrameWrite {offset:offset as u32, length:bytes.len() as u32, data:[0;PACKET_BYTES]};
            part.data[..bytes.len()].copy_from_slice(bytes);
            // SAFETY: a fully initialized local copy is read before return.
            checked(unsafe { ss_driver_bus_frame_write(self.0, generation, &part) })
        }
        /// Retry WOULD_BLOCK, then collect sequential chunks until is_last().
        /// A TX-only completion returns one empty reply. Cancel with bus_cancel.
        pub fn bus_frame_read_try(self, generation: u32) -> Result<BusFrameReply> {
            let mut part = BusFrameReply {offset:0, total:0, length:0, data:[0;PACKET_BYTES]};
            // SAFETY: the SVC checks the complete reply and only writes the
            // declared prefix on success. The reply stays on this stack.
            checked(unsafe { ss_driver_bus_frame_read_try(self.0, generation, &mut part) })?;
            if part.length as usize > PACKET_BYTES || part.total>4096
                || part.offset.checked_add(part.length).is_none_or(|n| n>part.total) {
                return Err(super::Error::INVALID);
            }
            Ok(part)
        }
        /// Advance one event. Retry WOULD_BLOCK with the original generation.
        pub fn bus_poll_try(self, generation: u32) -> Result<DriverPacket> {
            let mut packet = DriverPacket::empty();
            // SAFETY: the output record lives through the SVC and is not retained.
            checked(unsafe { ss_driver_bus_poll_try(self.0, generation, &mut packet) })?;
            Ok(packet)
        }
        /// Cancel a stepped transaction from the issuing thread.
        pub fn bus_cancel(self, generation: u32) -> Result {
            checked(unsafe { ss_driver_bus_cancel(self.0, generation) })
        }
        /// Read buffered IRQ bytes or a completed circular DMA half (32 bytes).
        /// Handle overflow and line errors before continuing the sequence.
        pub fn uart_read_try(self) -> Result<DriverPacket> {
            let mut packet = DriverPacket::empty();
            // SAFETY: the service copies at most PACKET_BYTES and a length.
            checked(unsafe { ss_driver_uart_read_try(self.0, &mut packet) })?;
            Ok(packet)
        }
        pub fn spi_byte(self, cs: u8, tx: u8) -> Result<u8> {
            let mut v = 0;
            checked(unsafe { ss_driver_spi_transfer(self.0, cs.into(), tx.into(), &mut v) })?;
            Ok(v as u8)
        }
        pub fn spi_word(self, cs: u8, tx: u16) -> Result<u16> {
            let mut v = 0;
            checked(unsafe { ss_driver_spi_transfer_word(self.0, cs.into(), tx.into(), &mut v) })?;
            Ok(v as u16)
        }
        pub fn read_register(self, address: u8, reg: u8) -> Result<u8> {
            let mut v = 0;
            checked(unsafe { ss_driver_i2c_read(self.0, address.into(), reg.into(), &mut v) })?;
            Ok(v as u8)
        }
        pub fn write_register(self, address: u8, reg: u8, v: u8) -> Result {
            checked(unsafe { ss_driver_i2c_write(self.0, address.into(), reg.into(), v.into()) })
        }
        pub fn can_submit_try(self, frame: CanFrame, timeout: u32) -> Result<u32> {
            let mut token = 0;
            checked(unsafe { ss_driver_can_submit_try(self.0, &frame, timeout, &mut token) })?;
            Ok(token)
        }
        pub fn can_status(self, ticket: u32) -> Result<CanTxStatus> {
            let mut result = CanTxStatus::default();
            checked(unsafe { ss_driver_can_status(self.0, ticket, &mut result) })?;
            Ok(result)
        }
        pub fn can_cancel(self, ticket: u32) -> Result {
            checked(unsafe { ss_driver_can_cancel(self.0, ticket) })
        }
        pub fn can_read_try(self, fifo: u32) -> Result<CanFrame> {
            let mut frame = CanFrame::EMPTY;
            checked(unsafe { ss_driver_can_read_try(self.0, fifo, &mut frame) })?;
            Ok(frame)
        }
        pub fn can_diagnostics(self) -> Result<CanDiagnostics> {
            let mut result = CanDiagnostics::default();
            checked(unsafe { ss_driver_can_diagnostics(self.0, &mut result) })?;
            Ok(result)
        }
        pub fn can_recover(self) -> Result {
            checked(unsafe { ss_driver_can_recover(self.0) })
        }
        pub fn can_send(self, id: u16, data: u32) -> Result {
            checked(unsafe { ss_driver_can_send(self.0, id.into(), data) })
        }
        pub fn can_receive(self, id: u16) -> Result<u32> {
            let mut v = 0;
            checked(unsafe { ss_driver_can_receive_try(self.0, id.into(), &mut v) })?;
            Ok(v)
        }
        pub fn fdcan_send(self, id: u16, data: &[u8]) -> Result {
            if data.len() > 64 {
                return Err(super::Error::INVALID);
            }
            let mut local = [0u8; 64];
            local[..data.len()].copy_from_slice(data);
            checked(unsafe {
                ss_driver_fdcan_send_try(self.0, id.into(), local.as_ptr(), data.len() as u32)
            })
        }
        pub fn fdcan_receive(self, id: u16) -> Result<CanFdPayload> {
            let mut output = CanFdPayload {
                length: 0,
                data: [0; 64],
            };
            checked(unsafe { ss_driver_fdcan_receive_try(self.0, id.into(), &mut output) })?;
            Ok(output)
        }
        /// Index 0 gives the JEDEC ID. Indices 1..=64 read SFDP words.
        pub fn qspi_identify(self, index: u8) -> Result<u32> {
            let mut value = 0;
            checked(unsafe { ss_driver_qspi_identify(self.0, index.into(), &mut value) })?;
            Ok(value)
        }
        /// On a staged controller, retry WOULD_BLOCK on the same thread and
        /// channel. Only a successful call returns the completed sample.
        pub fn adc(self, ch: u8) -> Result<u16> {
            let mut v = 0;
            checked(unsafe { ss_driver_adc_read(self.0, ch.into(), &mut v) })?;
            Ok(v as u16)
        }
        pub fn lin_send_break_try(self) -> Result {
            checked(unsafe { ss_driver_uart_lin_send_break_try(self.0) })
        }
        pub fn lin_take_break_try(self) -> Result {
            checked(unsafe { ss_driver_uart_lin_take_break_try(self.0) })
        }
        pub fn uart_tx_complete_try(self) -> Result {
            checked(unsafe { ss_driver_uart_tx_complete_try(self.0) })
        }
        pub fn dac_pair(self, first: u16, second: u16) -> Result {
            checked(unsafe { ss_driver_dac_write_pair(self.0, first.into(), second.into()) })
        }
        pub fn dac(self, ch: u8, v: u16) -> Result {
            checked(unsafe { ss_driver_dac_write(self.0, ch.into(), v.into()) })
        }
        pub fn timer_configure(self, period_us: u32) -> Result {
            checked(unsafe { ss_driver_timer_configure(self.0, period_us) })
        }
        pub fn timer_run(self, running: bool) -> Result {
            checked(unsafe { ss_driver_timer_run(self.0, u32::from(running)) })
        }
        pub fn timer_reset(self) -> Result {
            checked(unsafe { ss_driver_timer_reset(self.0) })
        }
        pub fn timer_query(self, field: TimerField) -> Result<u32> {
            let mut value = 0;
            checked(unsafe { ss_driver_timer_query(self.0, field as u32, &mut value) })?;
            Ok(value)
        }
        pub fn pwm(self, ch: u8, pulse_us: u32) -> Result {
            checked(unsafe { ss_driver_pwm_write(self.0, ch.into(), pulse_us) })
        }
        pub fn timer_capture_try(self,ch:u8)->Result<u32>{
            let mut value=0;
            // SAFETY: the result is copied only to this stack word during the SVC.
            checked(unsafe{ss_driver_timer_capture_try(self.0,ch.into(),&mut value)})?;
            Ok(value)
        }
        pub fn timer(self) -> Result<u32> {
            let mut v = 0;
            checked(unsafe { ss_driver_timer_read(self.0, &mut v) })?;
            Ok(v)
        }
    }
}

pub mod service {
    use super::{checked, Result};
    #[repr(C)]
    #[derive(Clone, Copy, Debug, Default)]
    pub struct Work {
        pub key: u32,
        pub releases: u32,
        pub events: u32,
    }
    #[repr(C)]
    #[derive(Clone, Copy, Debug, Default)]
    pub struct Record {
        pub tick: u32,
        pub source: u32,
        pub level: u32,
        pub code: u32,
        pub value: u32,
        pub overwritten: u32,
    }
    #[repr(C)]
    #[derive(Clone, Copy, Debug, Default)]
    pub struct Request {
        pub ticket: u32,
        pub command: u32,
        pub argument: u32,
    }
    extern "C" {
        fn ss_service_debug_publish() -> i32;
        fn ss_service_log_write(level: u32, code: u32, value: u32) -> i32;
        fn ss_service_log_read(app: u16, age: u32, out: *mut Record) -> i32;
        fn ss_service_watchdog_feed() -> i32;
        fn ss_service_watchdog_status(mask: *mut u32) -> i32;
        fn ss_service_work_submit(key: u32, delay: u32, period: u32, filter: u32) -> i32;
        fn ss_service_work_signal(events: u32) -> i32;
        fn ss_service_work_cancel(key: u32) -> i32;
        fn ss_service_work_take_try(work: *mut Work) -> i32;
        fn ss_service_parameter_get(id: u16, value: *mut u32) -> i32;
        fn ss_service_parameter_set(id: u16, value: u32) -> i32;
        fn ss_service_command_take_try(command: *mut Request) -> i32;
        fn ss_service_command_reply(ticket: u32, status: i32, value: u32) -> i32;
    }
    use core::ffi::{c_char, CStr};

    #[repr(u32)]
    #[derive(Clone, Copy, Debug, PartialEq, Eq)]
    pub enum Query {
        Application = 0,
        Thread,
        Budget,
        Bus,
        Time,
        /// Per app: capacity, used, ready, periodic, event-triggered.
        Work,
        /// Per app: capacity, retained records, overwritten records, log level.
        Log,
        /// Index 0: capacity, retained records, overwritten records, enabled.
        Trace,
        /// Per app: monitored, period, remaining ticks, expired.
        Watchdog,
    }
    #[repr(u32)]
    #[derive(Clone, Copy, Debug, PartialEq, Eq)]
    pub enum Control {
        Start = 0,
        Stop,
        Pause,
        Resume,
        Restart,
    }
    #[repr(C)]
    #[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
    pub struct Response {
        pub status: i32,
        pub value: u32,
    }

    const _: () = assert!(core::mem::size_of::<Response>() == 8);
    const _: () = assert!(core::mem::size_of::<Record>() == 24);
    const _: () = assert!(core::mem::size_of::<Request>() == 12);

    extern "C" {
        fn ss_service_shell_execute(line: *const c_char, out: *mut c_char, capacity: u32) -> i32;
        fn ss_service_shell_query(kind: u32, index: u32, out: *mut [u32; 8]) -> i32;
        fn ss_service_shell_control(app: u16, action: u32) -> i32;
        fn ss_service_log_level_set(level: u32) -> i32;
        fn ss_service_trace_enable(enabled: u32) -> i32;
        fn ss_service_trace_read(age: u32, out: *mut Record) -> i32;
        fn ss_service_command_submit_try(id: u16, argument: u32, ticket: *mut u32) -> i32;
        fn ss_service_command_collect_try(ticket: u32, response: *mut Response) -> i32;
        fn ss_service_fs_read(name: *const c_char, offset: u32, out: *mut u8, len: u32) -> i32;
    }
    /// Execute in the configured console application. Some commands wait
    /// for a remote response. The result borrows the caller's output.
    pub fn shell_execute<'a>(line: &CStr, out: &'a mut [u8]) -> Result<&'a CStr> {
        if out.is_empty() {
            return Err(super::Error::INVALID);
        }
        let capacity = u32::try_from(out.len()).map_err(|_| super::Error::OVERFLOW)?;
        // SAFETY: CStr is terminated. Output is disjoint, exclusively borrowed
        // for this call, and its capacity includes the trailing NUL.
        checked(unsafe {
            ss_service_shell_execute(line.as_ptr(), out.as_mut_ptr().cast(), capacity)
        })?;
        CStr::from_bytes_until_nul(out).map_err(|_| super::Error::FAULT)
    }
    pub fn shell_query(kind: Query, index: u32) -> Result<[u32; 8]> {
        let mut fields = [0; 8];
        // SAFETY: the output is exactly the eight words of SsSnapshot.
        checked(unsafe { ss_service_shell_query(kind as u32, index, &mut fields) })?;
        Ok(fields)
    }
    pub fn shell_control(app: u16, action: Control) -> Result {
        checked(unsafe { ss_service_shell_control(app, action as u32) })
    }
    pub fn set_log_level(level: u8) -> Result {
        checked(unsafe { ss_service_log_level_set(level.into()) })
    }
    pub fn trace_enable(enabled: bool) -> Result {
        checked(unsafe { ss_service_trace_enable(enabled.into()) })
    }
    pub fn trace_read(age: u32) -> Result<Record> {
        let mut record = Record::default();
        // SAFETY: one writable record on the current thread's stack.
        checked(unsafe { ss_service_trace_read(age, &mut record) })?;
        Ok(record)
    }
    pub fn command_submit_try(id: u16, argument: u32) -> Result<u32> {
        let mut ticket = 0;
        checked(unsafe { ss_service_command_submit_try(id, argument, &mut ticket) })?;
        Ok(ticket)
    }
    /// Successful collection does not imply that the remote command
    /// succeeded. Check Response.status before using the returned value.
    pub fn command_collect_try(ticket: u32) -> Result<Response> {
        let mut response = Response::default();
        checked(unsafe { ss_service_command_collect_try(ticket, &mut response) })?;
        Ok(response)
    }
    /// Copy exactly out.len() bytes from the console's ROM file.
    pub fn fs_read(name: &CStr, offset: u32, out: &mut [u8]) -> Result {
        let len = u32::try_from(out.len()).map_err(|_| super::Error::OVERFLOW)?;
        // SAFETY: the C implementation checks file bounds and copies len bytes.
        checked(unsafe { ss_service_fs_read(name.as_ptr(), offset, out.as_mut_ptr(), len) })
    }
    /// Publish one read-only snapshot from the configured console (Standard only).
    pub fn debug_publish() -> Result {
        checked(unsafe { ss_service_debug_publish() })
    }
    pub fn log(level: u32, code: u32, value: u32) -> Result {
        checked(unsafe { ss_service_log_write(level, code, value) })
    }
    pub fn read_log(owner: u16, age: u32) -> Result<Record> {
        let mut r = Record::default();
        checked(unsafe { ss_service_log_read(owner, age, &mut r) })?;
        Ok(r)
    }
    pub fn feed() -> Result {
        checked(unsafe { ss_service_watchdog_feed() })
    }
    pub fn alarms() -> Result<u32> {
        let mut mask = 0;
        checked(unsafe { ss_service_watchdog_status(&mut mask) })?;
        Ok(mask)
    }
    pub fn submit(key: u32, delay: u32, period: u32, filter: u32) -> Result {
        checked(unsafe { ss_service_work_submit(key, delay, period, filter) })
    }
    pub fn signal(events: u32) -> Result {
        checked(unsafe { ss_service_work_signal(events) })
    }
    pub fn cancel(key: u32) -> Result {
        checked(unsafe { ss_service_work_cancel(key) })
    }
    pub fn take() -> Result<Work> {
        let mut w = Work::default();
        checked(unsafe { ss_service_work_take_try(&mut w) })?;
        Ok(w)
    }
    pub fn parameter(id: u16) -> Result<u32> {
        let mut value = 0;
        checked(unsafe { ss_service_parameter_get(id, &mut value) })?;
        Ok(value)
    }
    pub fn set_parameter(id: u16, value: u32) -> Result {
        checked(unsafe { ss_service_parameter_set(id, value) })
    }
    pub fn request() -> Result<Request> {
        let mut req = Request::default();
        checked(unsafe { ss_service_command_take_try(&mut req) })?;
        Ok(req)
    }
    pub fn reply(request: Request, reply: Result<u32>) -> Result {
        let (status, value) = match reply {
            Ok(v) => (0, v),
            Err(e) => (e.0, 0),
        };
        checked(unsafe { ss_service_command_reply(request.ticket, status, value) })
    }
}

/// Optional services for applications with named storage instances.
pub mod storage;

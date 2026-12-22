#![no_std]
use ss::storage::{self, Backend, Operation, Phase, StorageResult};
include!(env!("SS_APP_CONFIG"));

struct Memory([u8; STORAGE_BUFFER_BYTES]);

impl Backend for Memory {
    fn step(&mut self, phase: Phase, op: &Operation, out: &mut [u8; 32]) -> StorageResult {
        if phase != Phase::Begin || op.file != 0 || op.length > 32 {
            return StorageResult::INVALID;
        }
        let start = op.offset as usize;
        let n = op.length as usize;
        let Some(bytes) = self.0.get_mut(start..start.saturating_add(n)) else {
            return StorageResult::NO_SPACE;
        };
        match op.action {
            Operation::READ => out[..n].copy_from_slice(bytes),
            Operation::WRITE => bytes.copy_from_slice(&op.data[..n]),
            _ => return StorageResult::INVALID,
        }
        StorageResult::OK
    }
}

#[no_mangle]
pub extern "C" fn Card_Run() -> ! {
    let mut memory = Memory([0; STORAGE_BUFFER_BYTES]);
    loop {
        let _ = storage::advance_try(&mut memory);
        let _ = ss::complete();
    }
}

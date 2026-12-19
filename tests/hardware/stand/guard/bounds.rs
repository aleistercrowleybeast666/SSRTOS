#![no_std]

#[no_mangle]
pub extern "C" fn Bounds_Run() {
    let values = [1u16, 3, 5, 7, 9, 11, 13, 15];
    // Exercise the partition panic handler with a checked Rust operation.
    let end = core::hint::black_box(values.len());
    core::hint::black_box(values[end]);
}

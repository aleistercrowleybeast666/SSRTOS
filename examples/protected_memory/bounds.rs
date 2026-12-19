#![no_std]

#[no_mangle]
pub extern "C" fn Bounds_Run() {
    let values = [1u16, 3, 5, 7, 9, 11, 13, 15];
    #[cfg(ss_simulation)]
    {
        // A safe Rust bounds check invokes the partition's panic handler.
        // No unchecked read is performed.
        let index = core::hint::black_box(values.len());
        ss::finish_test(u32::from(values[index]));
    }
    #[cfg(not(ss_simulation))]
    loop {
        let index = ss::now() as usize % values.len();
        core::hint::black_box(values[index]);
        if ss::complete().is_err() {
            return;
        }
    }
}

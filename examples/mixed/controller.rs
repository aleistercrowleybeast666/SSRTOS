#![no_std]

extern "C" {
    fn Servo_ClampCommand(value: i32) -> i32;
}

// C calls this function. Intermediate saturation keeps extreme inputs
// defined across optimization levels and both language boundaries.
#[no_mangle]
pub extern "C" fn Control_ComputeOutput(target: i32, actual: i32) -> i32 {
    let value = target.saturating_sub(actual).saturating_mul(3);
    // SAFETY: the linked C function has the declared fixed-width ABI.
    // It accepts every i32 and has no pointer or global-state arguments.
    unsafe { Servo_ClampCommand(value) }
}

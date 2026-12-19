#![no_std]

// A ring of eight measurements. Keeping the sum makes each update O(1).
struct Mean {
    samples: [u16; 8],
    next: usize,
    total: u32,
}
impl Mean {
    fn insert(&mut self, reading: u16) -> u32 {
        self.total -= u32::from(self.samples[self.next]);
        self.samples[self.next] = reading;
        self.total += u32::from(reading);
        self.next = (self.next + 1) % self.samples.len();
        self.total / self.samples.len() as u32
    }
}

fn measure() -> ss::Result<u32> {
    let mut filter = Mean {
        samples: [0; 8],
        next: 0,
        total: 0,
    };
    let mut value = 0;
    for n in 1..=40 {
        value = filter.insert(n * 2);
        let tick = ss::now();
        ss::sleep(2)?;
        if ss::now().wrapping_sub(tick) < 2 {
            return Err(ss::Error::STATE);
        }
    }
    Ok(value)
}

#[no_mangle]
pub extern "C" fn Filter_Run() -> ! {
    loop {
        let status = match measure() {
            Ok(73) => 0,
            Ok(_) => 1,
            Err(_) => 2,
        };
        #[cfg(ss_simulation)]
        ss::finish_test(status);
        #[cfg(not(ss_simulation))]
        {
            core::hint::black_box(status);
            let _ = ss::sleep(100);
        }
    }
}

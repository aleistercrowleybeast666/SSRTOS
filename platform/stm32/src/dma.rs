//! One dedicated USART TX route per supported board. No IRQ line is shared.
//! Controller quiescence releases SRAM. It does not drain the UART shifter.
use super::{ip, Registers};
use ss_core::{Ss, SsResult};

const DMAT: u32 = 1 << 7;
// The request has already been disconnected. Only the local stream EN
// acknowledgment is admissible here. On timeout the caller keeps the lease.
const STOP_SAMPLES: usize = if cfg!(feature = "guarded-control") {
    64
} else {
    2048
};
const ENABLE: u32 = 1;
const NVIC_ISPR0: u32 = 0xe000_e200;
const NVIC_ICPR0: u32 = 0xe000_e280;

pub(super) struct TxRoute {
    pub request: u32,
    pub control: u32,
    pub status: u32,
    pub clear: u32,
    pub flags: u32,
    pub interrupts: u32,
    pub irq: u32,
}

impl TxRoute {
    /// A disabled stream alone is insufficient while a request, sticky
    /// status bit or old pending interrupt can still be observed.
    pub fn idle(&self, io: &mut impl Registers) -> bool {
        io.read(self.request) & DMAT == 0
            && io.read(self.control) & (ENABLE | self.interrupts) == 0
            && io.read(self.status) & self.flags == 0
            && io.read(NVIC_ISPR0 + (self.irq / 32) * 4) & (1 << (self.irq % 32)) == 0
    }

    /// The serialized owner alone may disable and drain this channel.
    /// Keep the loan outstanding on every failure, including failed W1C.
    pub fn stop(&self, io: &mut impl Registers) -> Ss {
        io.update(self.request, DMAT, 0);
        io.update(self.control, ENABLE, 0);
        ip::wait_samples::<STOP_SAMPLES>(io, self.control, ENABLE, 0)?;
        io.update(self.control, self.interrupts, 0);
        io.write(self.clear, self.flags);
        io.fence();
        io.write(NVIC_ICPR0 + (self.irq / 32) * 4, 1 << (self.irq % 32));
        io.fence();
        if !self.idle(io) {
            return Err(SsResult::Busy);
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    extern crate std;
    use super::*;
    use crate::model::Model;

    // Exercise an unrelated pending interrupt and another stream's flags.
    const TX: TxRoute = TxRoute {
        request: 0x100,
        control: 0x200,
        status: 0x300,
        clear: 0x304,
        flags: 0x3d << 16,
        interrupts: 0x1e,
        irq: 17,
    };
    fn active() -> Model {
        let mut io = Model::default();
        io.w1c.insert(TX.clear, TX.status);
        io.w1c.insert(NVIC_ICPR0, NVIC_ISPR0);
        io.map.insert(TX.request, DMAT | 1);
        io.map.insert(TX.control, ENABLE | TX.interrupts | (1 << 6));
        io.map.insert(TX.status, TX.flags | 0x20);
        io.map.insert(NVIC_ISPR0, (1 << TX.irq) | 1);
        io
    }

    #[test]
    fn drain_does_not_acknowledge_another_irq_or_stream() {
        let mut io = active();
        assert!(!TX.idle(&mut io));
        TX.stop(&mut io).unwrap();
        assert!(TX.idle(&mut io));
        assert_eq!(io.read(TX.request), 1);
        assert_eq!(io.read(TX.control), 1 << 6);
        assert_eq!(io.read(TX.status), 0x20);
        assert_eq!(io.read(NVIC_ISPR0), 1);
        let writes = io
            .trace
            .iter()
            .map(|(a, _)| *a)
            .collect::<std::vec::Vec<_>>();
        assert_eq!(
            writes,
            [TX.request, TX.control, TX.control, TX.clear, NVIC_ICPR0]
        );
    }

    #[test]
    fn failed_acknowledgements_and_residual_requests_prevent_reuse() {
        for reg in [TX.clear, NVIC_ICPR0] {
            let mut io = active();
            io.w1c.remove(&reg);
            assert_eq!(TX.stop(&mut io), Err(SsResult::Busy));
            assert!(!TX.idle(&mut io));
        }
        for (reg, bit) in [
            (TX.request, DMAT),
            (TX.control, 1),
            (TX.control, 2),
            (TX.status, 1 << 21),
            (NVIC_ISPR0, 1 << TX.irq),
        ] {
            let mut io = Model::default();
            io.map.insert(reg, bit);
            assert!(!TX.idle(&mut io));
        }
    }

    #[test]
    fn accepts_the_final_disable_acknowledgment_without_transferring_ownership_early() {
        let mut io = active();
        // The first control read belongs to the EN read-modify-write.
        io.sequence.insert(
            TX.control,
            std::iter::repeat_n(ENABLE, STOP_SAMPLES).collect(),
        );
        TX.stop(&mut io).unwrap();
        assert!(TX.idle(&mut io));
    }

    #[test]
    fn stuck_stream_times_out_without_clearing_the_evidence() {
        let mut io = active();
        io.sequence.insert(
            TX.control,
            std::iter::repeat_n(ENABLE, STOP_SAMPLES + 1).collect(),
        );
        assert_eq!(TX.stop(&mut io), Err(SsResult::Timeout));
        assert_eq!(io.reads, STOP_SAMPLES + 2);
        assert_eq!(io.writes, 2);
        assert!(!TX.idle(&mut io));
    }
}

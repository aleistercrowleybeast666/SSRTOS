use super::*;
#[test]
fn spi_target_dma_needs_preload_both_tc_and_nss_before_publishing() {
    for (hw, map, plan, tx, rx, tx_flag, rx_flag) in [
        (
            f103::SPI2,
            F103,
            [0, 1, 5, 0, 4, 0, 0, 1],
            f103::DMA1 + 8 + 80,
            f103::DMA1 + 8 + 60,
            (f103::DMA1, 2 << 16),
            (f103::DMA1, 2 << 12),
        ),
        (
            f407::SPI2,
            F407,
            [0, 1, 5, 0, 4, 0, 0, 1],
            f407::DMA1 + 16 + 96,
            f407::DMA1 + 16 + 72,
            (f407::DMA1 + 4, 32),
            (f407::DMA1, 32 << 22),
        ),
        (
            g474::SPI2,
            G474,
            [0, 1, 1, 13, 2, 12, 0, 1],
            g474::DMA1 + 8,
            g474::DMA1 + 28,
            (g474::DMA1, 2),
            (g474::DMA1, 32),
        ),
        (
            h743::SPI2,
            H743,
            [0, 1, 1, 40, 2, 39, 0, 1],
            h743::DMA1 + 16,
            h743::DMA1 + 40,
            (h743::DMA1, 32),
            (h743::DMA1, 32 << 6),
        ),
    ] {
        // SPI2 PB12 on each family. The F4 GPIOA address aliases a DMA
        // request register on G4, so never share that numeric address.
        let idr = match map {
            F103 => f103::GPIOA + 0x400 + 8,
            F407 => f407::GPIOA + 0x400 + 16,
            G474 => g474::GPIOA + 0x400 + 16,
            H743 => h743::GPIOA + 0x400 + 16,
            _ => unreachable!(),
        };
        let v3 = hw.ip == Ip::Spi3;
        let p = Route {
            hw,
            words: [
                16_000_000,
                if v3 { 7 << 16 | 7 } else { 0 },
                if hw.ip == Ip::Spi2 { 0x1700 } else { 0 },
                0,
                idr,
                8 | crate::native::SPI_TARGET | 12 << 8,
            ],
        };
        let b = hw.base;
        let sr = b + if v3 { 20 } else { 8 };
        for fault in 0..4 {
            let mut c = fixture(map, &p, &plan);
            if v3 {
                c.io.w1c.insert(b + 24, sr);
                c.io.write(0xe000_ed14, 1 << 16);
            }
            p.init(&mut c.io).unwrap();
            c.io.map.insert(idr, 1 << 12);
            if fault != 0 {
                c.io.sequence.insert(tx + 4, [2, 1].into());
            }
            let status = c.start(request(Bus::Spi, 2), &[7, 11]);
            if fault == 0 {
                assert_eq!(
                    status,
                    Err(SsResult::Timeout),
                    "base {:x} trace {:x?}",
                    b,
                    c.io.trace
                );
                c.abort().unwrap();
                assert!(!c.burst.active());
                continue;
            }
            status.unwrap();
            c.io.map.insert(idr, 0);
            if fault == 1 {
                c.io.map.insert(sr, 64);
                assert_eq!(c.step(), Err(SsResult::Io));
                c.io.map.insert(sr, 0);
                c.io.sequence.insert(tx, [1; 33].into());
                assert_eq!(c.abort(), Err(SsResult::Timeout));
                assert!(c.burst.active());
                c.abort().unwrap();
                assert!(!c.burst.active());
                continue;
            }
            c.io.write(tx_flag.0, tx_flag.1);
            c.io.write(tx + 4, 0);
            assert_eq!(c.step(), Ok(None));
            c.io.write(rx + 4, 0);
            c.io.update(rx_flag.0, 0, rx_flag.1);
            c.io.write(sr, if v3 { 8 } else { SPI_BUSY });
            assert_eq!(c.step(), Ok(None));
            assert!(c.burst.active());
            c.io.map.insert(idr, 1 << 12);
            if fault == 2 {
                c.io.map.insert(sr, 1);
                assert_eq!(c.step(), Err(SsResult::Io));
                c.io.map.insert(sr, 0);
                c.abort().unwrap();
            } else {
                c.io.write_byte(RXMEM, 31);
                c.io.write_byte(RXMEM + 1, 37);
                assert_eq!(c.step(), Ok(Some(&[31, 37][..])));
                if v3 {
                    assert_eq!(c.io.read(0xe000_ef5c), RXMEM + 32);
                }
            }
            assert!(!c.burst.active());
            assert_eq!(c.io.read(tx) & 1 | c.io.read(rx) & 1, 0);
            assert!(!c.io.trace.iter().any(|&(address, _)| address == idr));
        }
    }
}

//! Independent FIFO oracles with changing input sizes, wrap and short reads.
use ss_comm::ByteCursor;
use ss_core::SsResult;
use std::collections::VecDeque;

fn next(seed: &mut u32) -> usize {
    *seed = seed.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
    (*seed >> 8) as usize
}

#[test]
fn compare_stream_and_frame_queues() {
    let mut seed = 1229;
    for capacity in [1, 2, 3, 5, 8, 17, 37, 123, 251, 258, 509] {
        let mut bytes = vec![0; capacity];
        let mut frames = vec![0; capacity];
        let mut stream = ByteCursor::new();
        let mut messages = ByteCursor::new();
        let mut raw = VecDeque::new();
        let mut fifo: VecDeque<Vec<u8>> = VecDeque::new();
        let mut occupied = 0usize;
        let mut out = [0u8; 257];
        let source: Vec<_> = (0..512).map(|_| next(&mut seed) as u8).collect();
        for _ in 0..if cfg!(miri) { 20 } else { 25000 } {
            let size = next(&mut seed) % (capacity.min(256) + 1);
            let start = next(&mut seed) % 256;
            let data = &source[start..start + size];
            let mut ring = stream.bind(&mut bytes).unwrap();
            let mut packets = messages.bind(&mut frames).unwrap();
            if next(&mut seed) & 1 != 0 {
                let accepted = size.min(capacity - raw.len());
                assert_eq!(ring.write(data), accepted);
                raw.extend(data[..accepted].iter().copied());
                let expected = if size == 0 {
                    Err(SsResult::Invalid)
                } else if occupied + 2 + size > capacity {
                    Err(SsResult::Full)
                } else {
                    occupied += 2 + size;
                    fifo.push_back(data.to_owned());
                    Ok(())
                };
                assert_eq!(packets.push(data), expected);
            } else {
                out.fill(0x5a);
                let n = raw.len().min(size);
                assert_eq!(ring.read(&mut out[..size]), n);
                assert!(raw.drain(..n).eq(out[..n].iter().copied()));
                assert!(out[n..].iter().all(|&v| v == 0x5a));
                out.fill(0x71);
                let expected = match fifo.front() {
                    None => Err(SsResult::Empty),
                    Some(v) if v.len() > size => Err(SsResult::Overflow),
                    Some(v) => Ok(v.len()),
                };
                assert_eq!(packets.pop(&mut out[..size]), expected);
                if let Ok(len) = expected {
                    occupied -= len + 2;
                    assert_eq!(fifo.pop_front().unwrap(), &out[..len]);
                }
                assert!(out[expected.unwrap_or(0)..].iter().all(|&v| v == 0x71));
            }
            assert_eq!(
                packets.next_len(),
                fifo.front().map(Vec::len).ok_or(SsResult::Empty)
            );
            assert_eq!(packets.space(), capacity - occupied);
            assert_eq!(ring.space(), capacity - raw.len());
        }
    }
}

#[test]
fn invalid_header_does_not_advance_or_touch_output() {
    let mut state = ByteCursor::new();
    assert!(matches!(state.bind(&mut []), Err(SsResult::Invalid)));
    let mut backing = [0; 4];
    state.bind(&mut backing).unwrap().push(&[1, 2]).unwrap();
    assert_eq!(state.next_len(&backing[..3]), Err(SsResult::Invalid));
    for header in [0u16, 3, u16::MAX] {
        backing[..2].copy_from_slice(&header.to_le_bytes());
        let mut out = [0xaa; 2];
        assert_eq!(
            state.bind(&mut backing).unwrap().pop(&mut out),
            Err(SsResult::Fault)
        );
        assert_eq!(state.available(), 4);
        assert_eq!(out, [0xaa; 2]);
    }
    backing[..2].copy_from_slice(&2u16.to_le_bytes());
    let mut out = [0; 2];
    assert_eq!(state.bind(&mut backing).unwrap().pop(&mut out), Ok(2));
    assert_eq!(out, [1, 2]);
}

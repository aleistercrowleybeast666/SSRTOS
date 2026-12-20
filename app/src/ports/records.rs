//! Optional fixed-size record payloads. Scalar-only projects instantiate the
//! original Fabric directly. Its cursor and header are the single source of
//! truth for capacity, expiry, generation, ready bits and cancellation.
use super::{Delivery, Fabric, Message, Metadata, Mode, Route, Ss, SsResult};
use ss_core::{PORT_FANOUT_MAX_BYTES, PORT_MESSAGE_MAX_BYTES};

#[derive(Clone, Copy)]
#[repr(C)]
pub struct RecordLayout {
    pub offset: u32,
    pub width: u16,
    pub version: u16,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct RecordInfo {
    pub sequence: u32,
    pub timestamp: u64,
    pub generation: u32,
    pub schema_version: u16,
}

pub struct RecordFabric<const C: usize, const W: usize, const B: usize> {
    inner: Fabric<C, W>,
    layout: &'static [RecordLayout; C],
    payload: [u8; B],
}

const fn same_source(a: Route, b: Route) -> bool {
    a.writer == b.writer && a.source == b.source
}

impl<const C: usize, const W: usize, const B: usize> RecordFabric<C, W, B> {
    /// Evaluated at compile time by the ARM adapter. Payloads are contiguous.
    /// Exact aliases are legal only between State routes of the same writer.
    pub const fn new(routes: &'static [Route; C], layout: &'static [RecordLayout; C]) -> Self {
        let inner = Fabric::new(routes);
        let mut next = 0;
        let mut i = 0;
        while i < C {
            let lane = layout[i];
            let r = routes[i];
            let offset = lane.offset as usize;
            let width = lane.width as usize;
            let mut copied = width;
            let mut aliased = false;
            let mut j = 0;
            while j < i {
                if same_source(r, routes[j]) {
                    assert!(layout[j].width == lane.width && layout[j].version == lane.version);
                    copied += width;
                    if width != 0 && layout[j].offset == lane.offset {
                        assert!(matches!(r.mode, Mode::State));
                        assert!(matches!(routes[j].mode, Mode::State));
                        aliased = true;
                    }
                }
                j += 1;
            }
            assert!(copied <= PORT_FANOUT_MAX_BYTES);
            if width == 0 {
                assert!(offset == 0 && lane.version == 0);
            } else {
                assert!(width <= PORT_MESSAGE_MAX_BYTES && lane.version != 0);
                assert!(matches!(r.mode, Mode::State | Mode::Queue | Mode::Buffer));
                if !aliased {
                    assert!(offset == next && width <= (B - next) / r.capacity);
                    next += width * r.capacity;
                }
            }
            i += 1;
        }
        assert!(next == B);
        Self {
            inner,
            layout,
            payload: [0; B],
        }
    }

    fn output(&self, app: u8, port: u16) -> Option<RecordLayout> {
        self.inner
            .routes
            .iter()
            .position(|r| r.writer == app && r.source == port)
            .map(|i| self.layout[i])
    }

    pub fn publish_bytes(
        &mut self,
        app: u8,
        port: u16,
        data: &[u8],
        now: u64,
        generation: u32,
        receiving: u32,
    ) -> Ss<Delivery> {
        let lane = self.output(app, port).ok_or(SsResult::Denied)?;
        if lane.width == 0 {
            return Err(SsResult::Denied);
        }
        if data.len() != usize::from(lane.width) {
            return Err(SsResult::Invalid);
        }
        // Stored metadata and body are committed under one exclusive borrow.
        // A rejected FIFO publication never overwrites its queue tail.
        let result = self.inner.publish(app, port, 0, now, generation, receiving);
        for i in 0..C {
            let r = self.inner.routes[i];
            let cursor = &mut self.inner.state[i];
            if result.delivered & (1 << i) != 0 {
                let slot = (cursor.head + cursor.len - 1) % r.capacity;
                let lo = self.layout[i].offset as usize + slot * data.len();
                self.payload[lo..lo + data.len()].copy_from_slice(data);
            } else if result.failed & (1 << i) != 0 && r.mode == Mode::State {
                // A disabled reader must never pair an old header with a
                // shared body that another reader may have just received.
                cursor.len = 0;
            }
        }
        Ok(result)
    }

    pub fn take_bytes(&mut self, app: u8, port: u16, now: u64, out: &mut [u8]) -> Ss<RecordInfo> {
        let i = self.input(app, port)?;
        let lane = self.layout[i];
        if lane.width == 0 {
            return Err(SsResult::Denied);
        }
        if out.len() != usize::from(lane.width) {
            return Err(SsResult::Invalid);
        }
        let slot = self.inner.state[i].head;
        let msg = self.inner.take(app, port, now)?;
        let lo = lane.offset as usize + slot * out.len();
        out.copy_from_slice(&self.payload[lo..lo + usize::from(lane.width)]);
        Ok(RecordInfo {
            sequence: msg.sequence,
            timestamp: msg.timestamp,
            generation: msg.generation,
            schema_version: lane.version,
        })
    }

    /// Keep the scalar ABI in mixed projects. No scalar operation may
    /// publish a header without its record, or consume a record as a u32.
    pub fn publish(
        &mut self,
        app: u8,
        port: u16,
        value: u32,
        now: u64,
        generation: u32,
        receiving: u32,
    ) -> Delivery {
        if self.output(app, port).is_some_and(|lane| lane.width != 0) {
            return Delivery {
                delivered: 0,
                failed: 0,
                first_error: SsResult::Denied,
            };
        }
        self.inner
            .publish(app, port, value, now, generation, receiving)
    }

    pub fn take(&mut self, app: u8, port: u16, now: u64) -> Ss<Message> {
        if self.layout[self.input(app, port)?].width != 0 {
            return Err(SsResult::Denied);
        }
        self.inner.take(app, port, now)
    }

    pub fn metadata(&self, index: usize) -> Ss<Metadata> {
        self.inner.metadata(index)
    }

    pub fn input(&self, app: u8, port: u16) -> Ss<usize> {
        self.inner.input(app, port)
    }

    pub fn ready(&self, app: u8, port: u16) -> Ss<bool> {
        self.inner.ready(app, port)
    }

    pub fn reply(&mut self, app: u8, port: u16, sequence: u32, value: u32, now: u64) -> Ss {
        self.inner.reply(app, port, sequence, value, now)
    }

    pub fn collect(&mut self, app: u8, port: u16, now: u64) -> Ss<Message> {
        self.inner.collect(app, port, now)
    }

    pub fn pending(&self, app: u8) -> bool {
        self.inner.pending(app)
    }

    pub fn reset_app(&mut self, app: u8) -> u32 {
        // Do not clear a shared body still owned by other State readers.
        // A slot cannot become readable again until overwritten in full.
        self.inner.reset_app(app)
    }
}

//! Independent decoder for the little-endian repr(C) target layout.
use super::{check, image::Image, word, Result};
use ss_config::{Channel, IpcKind, Overflow, Project, Recovery, Right};
fn half(src: &[u8], i: usize) -> u16 {
    u16::from_le_bytes([src[i], src[i + 1]])
}

pub(super) fn lifecycle(p: &Project) -> bool {
    p.system.kernel.mpu
        || p.system
            .apps
            .iter()
            .any(|a| !a.supervises.is_empty() || a.shell_control || a.recovery != Recovery::Resume)
}
pub(super) fn timed(p: &Project) -> bool {
    p.system.kernel.frame_ticks != 0
        || p.system.apps.iter().any(|a| {
            a.budget_ticks != 0
                || a.threads
                    .iter()
                    .any(|t| t.period_ticks != 0 || t.deadline_ticks != 0 || t.budget_ticks != 0)
        })
}
fn driver(p: &Project) -> bool {
    p.hardware
        .devices
        .iter()
        .any(|d| d.settings.get("init") == Some(&1))
}

pub(super) fn abi(p: &Project, sim: bool, image: &Image<'_>) -> Result<()> {
    let s = &p.system;
    let v = &s.services;
    let selected = |kind| s.apps.iter().flat_map(|a| &a.ipc).any(|v| v.kind == kind);
    let mut calls: Vec<u8> = (1..=8).collect();
    for (active, lo, hi) in [
        (selected(IpcKind::Semaphore), 16, 17),
        (selected(IpcKind::Mutex), 18, 20),
        (selected(IpcKind::Queue), 21, 22),
        (selected(IpcKind::Event), 23, 25),
        (selected(IpcKind::Stream), 26, 27),
        (selected(IpcKind::Message), 28, 29),
        (selected(IpcKind::WaitSet), 30, 30),
        (s.apps.iter().any(|a| a.dynamic.is_some()), 32, 38),
        (!s.connections.is_empty(), 40, 44),
        (lifecycle(p), 48, 53),
        (s.kernel.mpu, 60, 61),
        (timed(p), 64, 66),
        (selected(IpcKind::Pool), 70, 74),
        (driver(p), 80, 95),
        (p.hardware.devices.iter().any(|d| d.dma.is_some()), 96, 97),
        (
            p.hardware
                .devices
                .iter()
                .any(|d| ss_config::can::fd(&d.name) && d.settings.get("init") == Some(&1)),
            98,
            99,
        ),
        (p.hardware.devices.iter().any(|d| p.uses_bus(d)), 150, 153),
        (
            p.hardware.devices.iter().any(|d| {
                ss_config::routing::uart(&d.name)
                    && d.settings.get("init") == Some(&1)
                    && (d.settings.get("rx_irq") == Some(&1)||d.uart_ring())
            }),
            154,
            154,
        ),
        (v.shell.is_some(), 100, 101),
        (v.log, 102, 104),
        (v.trace, 105, 106),
        (v.watchdog_ticks != 0, 107, 108),
        (v.work_queue != 0, 110, 113),
        (!v.parameters.is_empty(), 114, 115),
        (!s.commands.is_empty(), 116, 119),
        (
            p.hardware.devices.iter().any(|d| {
                d.name == "QUADSPI" && d.settings.get("init") == Some(&1) && !p.native_nor()
            }),
            120,
            120,
        ),
        (v.debug_snapshot, 121, 121),
        (
            p.hardware.devices.iter().any(|d| {
                p.has_timer_routes()
                    || matches!(d.name.as_str(), "TIM1" | "TIM2")
                        && d.settings.get("init") == Some(&1)
                        && d.settings.get("internal_pwm") == Some(&1)
            }),
            122,
            125,
        ),
        (
            p.hardware.devices.iter().any(|d| {
                matches!(d.name.as_str(), "SDIO" | "SDMMC1" | "SDMMC2")
                    && d.settings.get("init") == Some(&1)
                    && d.settings.get("read_blocks") == Some(&1)
                    && !p.native_card()
            }),
            126,
            126,
        ),
        (has_records(p), 140, 141),
        (
            p.hardware
                .devices
                .iter()
                .any(ss_config::Device::ticketed_can),
            156,
            161,
        ),
        (p.exti_enabled(), 162, 162),
        (p.has_capture(), 163, 163),
        (p.burst_uart(), 164, 164),
        (p.has_scan(), 165, 165),
        (p.bus_recovery(), 166, 166),
        (p.watchdogs(),167,168),
        (p.rtc_enabled(),169,171),
        (p.dac_pair(),172,172),
        (p.has_lin(),173,174),
        (p.uart_line(),175,175),
        (p.usb_enabled(),176,178),
        (p.hardware.fmc_enabled(),179,179),
        (p.hardware.flash_writable(),180,184),
        (p.has_lptim(),185,188),
        (p.uart_events(),189,189),
        (p.has_dma2d(),190,190),
        (p.has_frames(),191,193),
        (sim, 250, 250),
        (p.native_storage(), 155, 155),
    ] {
        if active {
            calls.extend(lo..=hi);
        }
    }
    let code = image.section(".ss_abi")?;
    let small = p.chip()?.thumb1();
    let width = if small { 12 } else { 8 };
    check(code.len() == calls.len() * width, "unexpected syscall set")?;
    for (ins, op) in code.chunks_exact(width).zip(calls) {
        let tail = if matches!(op, 7 | 250) {
            [0, 0xde]
        } else {
            [0x70, 0x47]
        };
        let operation = if small {
            ins[..10] == [0x03, 0xb4, op, 0x20, 0x84, 0x46, 0x03, 0xbc, 1, 0xdf]
        } else {
            ins[..6] == [0x4f, 0xf0, op, 0x0c, 1, 0xdf]
        };
        check(
            operation && ins[width - 2..] == tail,
            "unexpected Thumb SVC instruction",
        )?;
    }
    check(
        (image.symbol("ss_kernel_thread_exit")? & !1)
            == image.address(".ss_abi")? + 6 * width as u32,
        "unstable exit veneer",
    )
}

pub(super) fn verify(p: &Project, image: &Image<'_>, entries: &[u32], sim: bool) -> Result<()> {
    let apps = &p.system.apps;
    let app_id = |name: &str| apps.iter().position(|a| a.name == name).unwrap();
    let expected: usize = apps
        .iter()
        .map(|a| a.threads.len() + a.dynamic.as_ref().map_or(0, |d| d.threads as usize))
        .sum();
    check(entries.len() == expected, "missing entry points")?;
    let threads = image.table("THREADS", 12 * expected)?;
    let jobs = if timed(p) {
        image.table("JOBS", 20 * expected)?
    } else {
        &[]
    };
    let mut cursor = 0;
    let mut slot = 0;
    let mut check_thread = |ai: usize,
                            priority: u8,
                            threshold: u8,
                            bytes: u32,
                            notify: bool,
                            budget: [u32; 4]|
     -> Result<()> {
        let row = &threads[cursor * 12..][..12];
        let note = if notify {
            slot += 1;
            slot - 1
        } else {
            255
        };
        check(
            row[0..4] == [ai as u8, priority, threshold, note]
                && word(row, 4) == entries[cursor]
                && word(row, 8) == bytes,
            "thread table mismatch",
        )?;
        if !jobs.is_empty() {
            let job = &jobs[cursor * 20..][..20];
            check(
                job[0] == ai as u8
                    && [word(job, 4), word(job, 8), word(job, 12), word(job, 16)] == budget,
                "job budget or deadline mismatch",
            )?;
        }
        cursor += 1;
        Ok(())
    };
    for (ai, a) in apps.iter().enumerate() {
        for t in &a.threads {
            check_thread(
                ai,
                t.priority,
                t.threshold.unwrap_or(t.priority),
                t.stack_bytes,
                t.notify,
                [
                    t.budget_ticks,
                    t.replenish_ticks,
                    t.period_ticks,
                    t.deadline_ticks,
                ],
            )?;
        }
    }
    for (ai, a) in apps.iter().enumerate() {
        if let Some(d) = &a.dynamic {
            for _ in 0..d.threads {
                check_thread(
                    ai,
                    31,
                    31,
                    d.stack_bytes / u32::from(d.threads),
                    false,
                    [0; 4],
                )?;
            }
        }
    }
    if timed(p) {
        let rows = image.table("BUDGETS", apps.len() * 8)?;
        let policies = image.table("POLICIES", apps.len())?;
        for (i, a) in apps.iter().enumerate() {
            let policy = match a.recovery {
                Recovery::Resume => 0,
                Recovery::RestartJob => 1,
                Recovery::RestartApp => 2,
                Recovery::StopApp => 3,
            };
            check(
                word(rows, i * 8) == a.budget_ticks
                    && word(rows, i * 8 + 4) == a.replenish_ticks
                    && policies[i] == policy,
                "application budget or recovery mismatch",
            )?;
        }
        let windows = &p.system.windows;
        let rows = image.table("WINDOWS", windows.len() * 12)?;
        for (r, w) in rows.chunks_exact(12).zip(windows) {
            check(
                r[0] as usize == app_id(&w.app)
                    && word(r, 4) == w.start_ticks
                    && word(r, 8) == w.length_ticks,
                "window table mismatch",
            )?;
        }
    }
    if lifecycle(p) {
        let rows = image.table("CONTROL", apps.len() * 4)?;
        for (i, a) in apps.iter().enumerate() {
            let mask = a.supervises.iter().fold(0u32, |m, n| m | (1 << app_id(n)));
            check(word(rows, i * 4) == mask, "supervisor mask mismatch")?;
        }
    }
    let pmsav6 = if p.system.kernel.mpu && p.chip()?.thumb1() {
        Some(image.table("PMSA6", expected * 24)?)
    } else {
        check(image.symbol("ss_table_PMSA6").is_err(), "unexpected PMSAv6 map")?;
        None
    };
    let pmsav8 = if p.system.kernel.mpu && p.chip()?.driver == "v8m" {
        Some(image.table("PMSA8", expected * 32)?)
    } else {
        check(image.symbol("ss_table_PMSA8").is_err(), "unexpected PMSAv8 map")?;
        None
    };
    if p.system.kernel.mpu {
        let parts = p.partitions_for(sim)?;
        let rows = image.table("REGIONS", parts.len() * 20)?;
        let stacks = image.table("STACK_BASE", expected * 4)?;
        let mut j = 0;
        for (i, part) in parts.iter().enumerate() {
            let r = &rows[i * 20..][..20];
            check(
                [word(r, 0), word(r, 4), word(r, 8), word(r, 12)]
                    == [part.flash, part.flash_bytes, part.ram, part.ram_bytes]
                    && r[16] == u8::from(apps[i].recovery == Recovery::RestartApp),
                "MPU region mismatch",
            )?;
            for addr in &part.stacks {
                check(word(stacks, j * 4) == *addr, "MPU stack mismatch")?;
                if let Some(map) = pmsav6 {
                    // PMSAv6 protects the complete bottom 256 bytes.
                    // No reserved TEX bits or disabled subregions.
                    check(addr.is_multiple_of(256), "PMSAv6 guard alignment")?;
                    let expected = [
                        part.flash,
                        0x0602_0001 | ((part.flash_bytes.ilog2() - 1) << 1),
                        part.ram,
                        0x1302_0001 | ((part.ram_bytes.ilog2() - 1) << 1),
                        *addr,
                        0x1102_000f,
                    ];
                    check(
                        expected.iter().enumerate().all(|(i, x)| word(map, j * 24 + i * 4) == *x),
                        "PMSAv6 thread map differs from configured code, data or guard",
                    )?;
                }
                if let Some(map) = pmsav8 {
                    // Independently derive four disjoint inclusive ranges from
                    // the configured partitions. RBAR contains AP and XN.
                    let expected = [
                        part.flash | 6,
                        (part.flash + (part.flash_bytes - 32)) | 1,
                        part.ram | 3,
                        (addr - 32) | 1,
                        addr | 1,
                        addr | 1,
                        (addr + 32) | 3,
                        (part.ram + (part.ram_bytes - 32)) | 1,
                    ];
                    check(
                        expected.iter().enumerate().all(|(i, x)| word(map, j * 32 + i * 4) == *x),
                        "PMSAv8 thread map differs from configured code, data or guard",
                    )?;
                }
                j += 1;
            }
        }
    }
    let routes = &p.system.connections;
    let rows = image.table("ROUTES", routes.len() * 24)?;
    let mut offset = 0;
    for (r, c) in rows.chunks_exact(24).zip(routes) {
        let (w, src) = p.port(p.source(&c.from).unwrap()).unwrap();
        let (reader, dst) = p.port(&c.to).unwrap();
        let mode = match c.channel {
            Channel::State => 0,
            Channel::Queue => 1,
            Channel::Event => 2,
            Channel::Stream => 3,
            Channel::Rpc => 4,
            Channel::Buffer => 5,
        };
        let policy = match c.overflow {
            Overflow::Reject => 0,
            Overflow::DropOldest => 1,
            Overflow::Block => 2,
            Overflow::Fault => 3,
        };
        check(
            r[0] as usize == app_id(&w.name)
                && w.ports
                    .get(half(r, 2) as usize)
                    .is_some_and(|v| v.name == src.name)
                && r[4] as usize == app_id(&reader.name)
                && reader
                    .ports
                    .get(half(r, 6) as usize)
                    .is_some_and(|v| v.name == dst.name)
                && word(r, 8) == offset
                && word(r, 12) == u32::from(c.capacity)
                && r[16] == mode
                && r[17] == policy
                && word(r, 20) == c.max_age_ticks,
            "routing table mismatch",
        )?;
        offset += u32::from(c.capacity);
    }
    verify_records(p, image)?;
    verify_ipc(p, image)?;
    verify_devices(p, image)
}

fn has_records(p: &Project) -> bool {
    p.system.connections.iter().any(|c| {
        p.port(&c.to)
            .is_some_and(|(_, input)| input.message_bytes != 0)
    })
}

/// Derive each span from destinations and the canonical publisher. Scalar
/// rows in a mixed image have zero layout. No private lane may alias another.
fn verify_records(p: &Project, image: &Image<'_>) -> Result<()> {
    let n = if has_records(p) {
        p.system.connections.len()
    } else {
        0
    };
    let table = image.table("RECORD_LAYOUT", n * 8)?;
    let mut shared = std::collections::BTreeMap::new();
    let mut next = 0u32;
    for (lane, link) in table.chunks_exact(8).zip(&p.system.connections) {
        let input = p.port(&link.to).ok_or("record destination")?.1;
        if input.message_bytes == 0 {
            check(lane == [0; 8], "record bytes on scalar route")?;
            continue;
        }
        let name = p.source(&link.from).ok_or("record publisher")?;
        let start = if link.shared {
            *shared.entry(name).or_insert(next)
        } else {
            next
        };
        check(
            word(lane, 0) == start
                && half(lane, 4) == input.message_bytes
                && half(lane, 6) == input.schema_version,
            "record offset, width or version mismatch",
        )?;
        if start == next {
            next = next
                .checked_add(u32::from(link.capacity) * u32::from(input.message_bytes))
                .ok_or("record area overflow")?;
        }
    }
    check(next <= p.hardware.ram_bytes, "record area exceeds RAM")
}

/// Independently derive all source IDs and byte ranges in the linked
/// descriptor table. Do not trust the generator's count or object offsets.
fn verify_ipc(p: &Project, image: &Image<'_>) -> Result<()> {
    let apps = &p.system.apps;
    let objects = apps.iter().map(|a| a.ipc.len()).sum::<usize>();
    let entries = image.table("IPC", objects * 16)?;
    verify_links(p, image)?;
    let count = apps
        .iter()
        .flat_map(|a| &a.ipc)
        .map(|o| o.members.len())
        .sum::<usize>();
    let sources = image.table("IPC_MEMBERS", count)?;
    let pooled = apps
        .iter()
        .flat_map(|a| &a.ipc)
        .any(|o| o.kind == IpcKind::Pool);
    let bases = image.table("POOL_BASE", if pooled { apps.len() * 4 } else { 0 })?;
    let mut block_slot = 0u32;
    let mut slot = [0u32; 5];
    let (mut word_offset, mut byte_offset, mut member) = (0u32, 0u32, 0usize);
    let mut first = 0;
    for (owner, app) in apps.iter().enumerate() {
        let mut payload = 0u32;
        for (local, obj) in app.ipc.iter().enumerate() {
            let row = &entries[(first + local) * 16..][..16];
            let mut meta = 0;
            let mut capacity = u32::from(obj.capacity);
            let (kind, group, offset) = match obj.kind {
                IpcKind::Semaphore => (0, Some(0), u32::from(obj.initial)),
                IpcKind::Mutex => {
                    meta = obj.ceiling.map_or(64, |v| 2 * v) + u8::from(obj.recursive);
                    (1, Some(1), 0)
                }
                IpcKind::Queue => {
                    word_offset += capacity;
                    (2, Some(2), word_offset - capacity)
                }
                IpcKind::Event => (3, Some(3), 0),
                IpcKind::Stream | IpcKind::Message => {
                    byte_offset += capacity;
                    (
                        if obj.kind == IpcKind::Stream { 4 } else { 5 },
                        Some(4),
                        byte_offset - capacity,
                    )
                }
                IpcKind::Pool => {
                    let stride = obj.block_bytes.ok_or("missing block size")?;
                    let offset = payload;
                    payload += capacity * u32::from(stride);
                    meta = u8::try_from(stride / 4 - 1)?;
                    (7, None, offset)
                }
                IpcKind::WaitSet => {
                    let start = member;
                    for name in &obj.members {
                        let id = usize::from(sources[member]);
                        check(
                            id >= first
                                && app.ipc.get(id - first).is_some_and(|src| src.name == *name),
                            "IPC wait set source mismatch",
                        )?;
                        member += 1;
                    }
                    capacity = (member - start) as u32;
                    (6, None, start as u32)
                }
            };
            let index = if obj.kind == IpcKind::Pool {
                block_slot += capacity;
                block_slot - capacity
            } else if let Some(g) = group {
                slot[g] += 1;
                slot[g] - 1
            } else {
                0
            };
            let policy = match obj.overflow {
                Overflow::Reject => 0,
                Overflow::DropOldest => 1,
                Overflow::Block => 2,
                Overflow::Fault => 3,
            };
            check(
                row[..4] == [owner as u8, kind, policy, meta]
                    && word(row, 4) == index
                    && word(row, 8) == capacity
                    && word(row, 12) == offset,
                "IPC descriptor mismatch",
            )?;
        }
        if pooled {
            let base = if payload == 0 {
                0
            } else {
                image.symbol(&format!("__a{owner}_pool"))?
            };
            check(word(bases, owner * 4) == base, "block pool base mismatch")?;
        }
        first += app.ipc.len();
    }
    Ok(())
}

/// Decode slots without calling the builder or trusting its ordering.
/// A forward pass is sufficient iff no later edge feeds an earlier source.
fn verify_links(p: &Project, image: &Image<'_>) -> Result<()> {
    use std::collections::{BTreeMap, BTreeSet};
    let mut expected = BTreeSet::new();
    let mut next = 0usize;
    for a in &p.system.apps {
        let mut ids = BTreeMap::new();
        for obj in &a.ipc {
            if obj.kind == IpcKind::Event {
                ids.insert(&obj.name, u8::try_from(next)?);
                next += 1;
            }
        }
        for obj in &a.ipc {
            for link in &obj.links {
                let src = *ids.get(&obj.name).ok_or("non-event route source")?;
                let dst = *ids
                    .get(&link.target)
                    .ok_or("non-event or foreign route target")?;
                let key = (src, dst, u16::from(link.all), link.mask, link.bits);
                check(expected.insert(key), "duplicate event route")?;
            }
        }
    }
    let mut used = BTreeSet::new();
    for row in image
        .table("EVENT_LINKS", expected.len() * 12)?
        .chunks_exact(12)
    {
        let edge = (row[0], row[1], half(row, 2), word(row, 4), word(row, 8));
        check(expected.remove(&edge), "event route mismatch")?;
        used.insert(edge.0);
        check(!used.contains(&edge.1), "event route order mismatch")?;
    }
    check(expected.is_empty(), "missing event route")
}

mod timer;
fn verify_ip_routes(
    p: &Project,
    devices: &[ss_config::hardware::ResolvedDevice],
    image: &Image<'_>,
) -> Result<()> {
    let routes = devices
        .iter()
        .filter_map(|d| d.route.as_ref())
        .chain(devices.iter().flat_map(|d| &d.selects))
        .collect::<Vec<_>>();
    let raw = image.table("IP_ROUTES", routes.len() * 40)?;
    for (row, route) in raw.chunks_exact(40).zip(routes) {
        let hw = route.hw;
        check(
            word(row, 0) == hw.base
                && word(row, 4) == hw.enable
                && word(row, 8) == hw.reset
                && row[12..16] == [hw.bit, hw.irq, hw.clock, hw.ip as u8],
            "native instance route mismatch",
        )?;
        for (i, v) in route.words.iter().enumerate() {
            check(
                word(row, 16 + i * 4) == *v,
                "native instance parameters mismatch",
            )?;
        }
        if ss_config::routing::timer(&route.name) {
            timer::verify(p,&route.name,row)?;
        }
    }
    let ids = p
        .hardware
        .devices
        .iter()
        .enumerate()
        .filter_map(|(i, d)| d.uart_rx_irq().then_some(i))
        .collect::<Vec<_>>();
    let wake=p.lp_vectors();
    let vectors=image.table("LP_VECTORS",wake.len()*3)?;
    for(row, binding) in vectors.chunks_exact(3).zip(wake){
        check(row==binding,"LPTIM wake vector mismatch")?;
    }
    let events = p.bus_irqs();
    let bytes = image.table("BUS_VECTORS", events.len() * 4)?;
    for (row, binding) in bytes.chunks_exact(4).zip(events) {
        check(row == binding, "SPI/I2C event vector mismatch")?;
    }
    let streaming=p.hardware.devices.iter().enumerate().filter_map(|(i,d)|d.uart_ring().then_some(i)).collect::<Vec<_>>();
    let rings=image.table("RING_IDS",streaming.len()*2)?;
    for (i,id) in streaming.iter().enumerate(){
        check(half(rings,i*2) as usize==*id,"UART circular DMA index mismatch")?;
    }
    let raw = image.table("RX_IDS", ids.len() * 2)?;
    for (i, id) in ids.iter().enumerate() {
        check(
            half(raw, i * 2) as usize == *id,
            "UART receiver index mismatch",
        )?;
    }
    Ok(())
}
fn verify_devices(p: &Project, image: &Image<'_>) -> Result<()> {
    if !p.system.kernel.mpu && !driver(p) {
        return Ok(());
    }
    let grants = p
        .system
        .apps
        .iter()
        .enumerate()
        .flat_map(|(i, a)| a.permissions.iter().map(move |v| (i, v)))
        .collect::<Vec<_>>();
    let rows = image.table("GRANTS", grants.len() * 20)?;
    for (r, (ai, grant)) in rows.chunks_exact(20).zip(grants) {
        let mask = grant.rights.iter().fold(0u8, |v, right| {
            v | match right {
                Right::Read => 1,
                Right::Write => 2,
                Right::Configure => 4,
                Right::Manage => 8,
                Right::Reset => 16,
                Right::Dma => 32,
            }
        });
        check(
            half(r, 0) as usize == ai
                && p.hardware
                    .devices
                    .get(half(r, 2) as usize)
                    .is_some_and(|d| d.name == p.hardware.controller(&grant.device))
                && r[4] == mask
                && word(r, 8) == grant.first
                && word(r, 12) == grant.last
                && r[16] == u8::from(grant.exclusive),
            "device authority mismatch",
        )?;
    }
    if driver(p) {
        let devices = p.resolve_devices()?;
        verify_ip_routes(p, &devices, image)?;
        let plans = devices
            .iter()
            .filter_map(|d| d.can.as_ref())
            .collect::<Vec<_>>();
        check(plans.len() <= 3, "too many CAN controllers")?;
        let can = image.table("CAN_PLAN", plans.len() * 64)?;
        for (row, plan) in plans.iter().enumerate() {
            for (i, v) in plan.words.iter().enumerate() {
                check(
                    word(can, row * 64 + i * 4) == *v,
                    "CAN controller policy or timing mismatch",
                )?;
            }
        }
        let region=p.flash_partition()?;
        let data=image.table("FLASH_REGION",if region.is_some(){28}else{0})?;
        if let Some(plan)=region{
            for (i,expected) in plan.words().into_iter().enumerate(){
                check(word(data,i*4)==expected,"internal FLASH data region mismatch")?;
            }
        }
        let fmc=p.hardware.fmc_words()?;
        let data=image.table("FMC_PLAN",if fmc.is_some(){76}else{0})?;
        if let Some(plan)=fmc{
            for (i,expected) in plan.into_iter().enumerate(){
                check(word(data,i*4)==expected,"FMC SDRAM startup table mismatch")?;
            }
        }
        let rows = image.table("DEVICES", devices.len() * 16)?;
        let pads = devices
            .iter()
            .filter(|d| d.enabled)
            .flat_map(|d| d.pins.iter())
            .collect::<Vec<_>>();
        for (r, d) in rows.chunks_exact(16).zip(&devices) {
            let kind = [
                "Gpio", "Usart2", "Spi1", "I2c1", "Can1", "Tim2", "Adc1", "Dac", "Flash", "Sdio",
                "Tim1", "Fdcan1", "Sdmmc1", "I2c2", "QuadSpi", "Usart1", "Adc3", "Usb", "Route", "Iwdg","Wwdg","Rtc","Fmc","Dma2d","Sdmmc2",
            ]
            .get(r[0] as usize)
            .ok_or("invalid device kind")?;
            let name = if matches!(r[0], 0 | 18) {
                format!("{kind}({})", r[1])
            } else {
                kind.to_string()
            };
            check(
                name == d.kind
                    && r[2] == d.enabled as u8
                    && word(r, 4) == d.parameter
                    && half(r, 8) == d.mask
                    && half(r, 10) == d.outputs
                    && r[12] == d.dma as u8,
                "device table mismatch",
            )?;
        }
        let bursts = p.dma_plan()?;
        let plan = image.table("BURST_PLAN", bursts.len() * 8)?;
        for (row, binding) in plan.chunks_exact(8).zip(bursts) {
            check(
                row == binding,
                "DMA owner, slot, request or staging mismatch",
            )?;
        }
        let frames=p.frame_plan()?;
        let raw=image.table("FRAME_PLAN",frames.windows.len()*16)?;
        for (r,plan) in raw.chunks_exact(16).zip(frames.windows) {
            for (i,n) in plan.into_iter().enumerate(){
                check(word(r,i*4)==n,"frame allocation table mismatch")?;
            }
        }
        let remap = p.afio_map()?;
        let afio = image.table("AFIO_PLAN", if remap == 0 { 0 } else { 4 })?;
        if remap != 0 {
            check(word(afio, 0) == remap, "AFIO selection mismatch")?;
        }
        let edges = p.exti_routes()?;
        let edge = image.table("EDGE_PLAN", edges.len() * 6)?;
        for (row, plan) in edge.chunks_exact(6).zip(&edges) {
            check(row == plan, "EXTI route mismatch")?;
        }
        let rows = image.table("PINS", pads.len() * 8)?;
        for (row, pin) in rows.chunks_exact(8).zip(pads) {
            check(
                row == [
                    pin.bank,
                    pin.index,
                    pin.mode,
                    pin.af,
                    pin.open_drain as u8,
                    pin.high as u8,
                    pin.pull,
                    pin.speed,
                ],
                "pad table mismatch",
            )?;
        }
    }
    Ok(())
}

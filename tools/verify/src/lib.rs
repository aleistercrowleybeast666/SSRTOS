//! Post-link verifier. Reads the two source TOMLs and executable files.
//! Does not trust a build summary, generated Rust, linker map or compiler log.
#![forbid(unsafe_code)]
mod attributes;
mod bare;
mod esp;
mod hex;
mod image;
mod inspection;
pub use inspection::{decode_inspection, inspection_bytes};
mod schedule;
pub use schedule::simulated_schedule;
mod tables;
use image::Image;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use ss_config::{Mode, Project};
use std::{fs, path::Path};

type Result<T> = std::result::Result<T, Box<dyn std::error::Error>>;
fn check(ok: bool, reason: &str) -> Result<()> {
    if !ok {
        return Err(format!("SS430 {reason}").into());
    }
    Ok(())
}
fn word(data: &[u8], i: usize) -> u32 {
    u32::from_le_bytes([data[i], data[i + 1], data[i + 2], data[i + 3]])
}
pub fn hash(data: &[u8]) -> String {
    format!("{:x}", Sha256::digest(data))
}

const SIZE_NAMES: [&str; 19] = [
    "runtime",
    "scheduler",
    "saved_contexts",
    "notifications",
    "ipc",
    "dynamic_metadata",
    "applications",
    "fault_log",
    "timing",
    "device_manager",
    "services",
    "logs",
    "trace",
    "work_queues",
    "command_mailbox",
    "parameters",
    "watchdog",
    "port_fabric",
    "stacks",
];

pub fn inspect(project: &Path, out: &Path, sim: bool) -> Result<Value> {
    let p = Project::read(project)?;
    let hw = &p.hardware;
    let s = &p.system;
    let protected = s.mode == Mode::Protected;
    let chip = p.chip()?;
    if chip.bare() {
        return bare::inspect(&p, out, sim);
    }
    let map = chip.memory(sim, hw.ram_bank);
    let flash_base = map.flash;
    let flash_end = flash_base + hw.flash_bytes;
    let ram_base = map.ram;
    let capacity = chip.ram_limit(sim, hw.ram_bytes);
    let ram_end = ram_base + capacity;
    let parts = p.partitions_for(sim)?;
    let msp = if s.kernel.mpu {
        16384
    } else if p.compact_stack() {
        1536
    } else {
        4096
    };
    let kernel_limit = parts.last().map_or(ram_end, |x| x.ram);
    if protected {
        check(kernel_limit.checked_sub(ram_base).is_some_and(|n| n >= msp + 4096),
              "Protected image needs 16 KiB MSP and at least 4 KiB kernel SRAM")?;
    }
    let code_limit = parts.last().map_or(flash_end, |x| x.flash);
    let bytes = fs::read(out.join("firmware.elf"))?;
    let bdma_slots=p.bdma_slots()?;
    let main_slots=p.burst_slots()? - bdma_slots;
    let frame_plan=p.frame_plan()?;
    let bdma_bytes=bdma_slots as u32*64+frame_plan.d3_bytes;
    check(frame_plan.d3_bytes<=bdma_slots as u32*4096,"invalid D3 frame reservation")?;
    check(bdma_slots==0 || (!sim && chip.driver=="h743" && bdma_slots<=8),
        "SRAM4 staging requires physical H743 configuration")?;
    let main = Image::layout(&bytes,flash_base..flash_end,ram_base..kernel_limit-msp,
        object::Architecture::Arm,bdma_bytes)?;
    main.check_abi(chip.fpu.is_some())?;
    attributes::verify(main.section(".ARM.attributes")?, &chip)?;
    main.check_entry(main.entry)?;
    check(
        main.symbol("Reset_Handler")? | 1 == main.entry,
        "reset entry mismatch",
    )?;
    let vectors = main.section(".vectors")?;
    check(
        main.address(".vectors")? == flash_base
            && vectors.len() == (16 + usize::from(chip.irq_count)) * 4,
        "vector base or length",
    )?;
    check(
        word(vectors, 0) == kernel_limit
            && word(vectors, 4) == main.entry
            && main.symbol("__msp_top")? == kernel_limit
            && main.symbol("__msp_floor")? == kernel_limit - msp,
        "MSP or vector reset mismatch",
    )?;
    let clocks = p.rates()?;
    let plan = p.clock_plan()?;
    check(
        !sim || (hw.clock.is_none() && hw.sleep_clocks.is_none()),
        "custom clock plans require physical targets",
    )?;
    for (name, expected) in [
        ("CLOCK_STEPS", plan.steps.as_flattened()),
        ("CLOCK_CHECKS", plan.checks.as_flattened()),
    ] {
        let bytes = main.table(name, std::mem::size_of_val(expected))?;
        check(
            expected
                .iter()
                .enumerate()
                .all(|(i, value)| word(bytes, i * 4) == *value),
            "clock table differs from resolved platform",
        )?;
    }
    let budget = chip.budget_timer();
    let compare_binding = if protected && !sim && chip.reset_protected() {
        let binding = chip.compare_bank()
            .and_then(|bank| bank.binding(budget?))
            .ok_or("missing reviewed reset-clock binding")?;
        let bytes = main.table("COMPARE", std::mem::size_of_val(&binding))?;
        check(binding.iter().enumerate().all(|(i, value)| word(bytes, i * 4) == *value),
              "compare bank, timer or IRQ differs from reset-clock port")?;
        Some(binding)
    } else {
        check(main.symbol("ss_table_COMPARE").is_err(), "unexpected reset-clock binding")?;
        None
    };
    let budget_id = budget.map(|(_, irq)| usize::from(irq) + 16);
    let compare_name = budget.map(|(timer, _)| format!("{timer}_CH1"));
    let secure_fault = chip.target.starts_with("thumbv8m.main-");
    for (id, raw) in vectors.chunks_exact(4).enumerate().skip(1) {
        if matches!(id, 8..=10 | 13)
            || (id == 7 && !secure_fault)
            || (chip.thumb1() && matches!(id, 4..=6 | 12))
        {
            check(word(raw, 0) == 0, "reserved vector in use")?;
        } else {
            let addr = word(raw, 0);
            main.check_entry(addr)?;
            let name = match id {
                1 => "Reset_Handler",
                7 => "SecureFault_Handler",
                11 => "SVC_Handler",
                14 => "PendSV_Handler",
                15 => "SysTick_Handler",
                i if Some(i) == budget_id && protected && !sim => "ss_budget_irq",
                16.. => "ss_arch_irq",
                _ => continue,
            };
            check(
                addr == main.symbol(name)? | 1,
                "unexpected interrupt vector",
            )?;
        }
    }
    let inspection = if s.services.debug_snapshot {
        let (address, bytes) = main.allocation("ss_arch_debug_snapshot")?;
        check(
            bytes == inspection_bytes(&p)
                && address.is_multiple_of(4)
                && address >= ram_base
                && address
                    .checked_add(bytes)
                    .is_some_and(|end| end <= kernel_limit - msp),
            "SSD1 allocation outside kernel RAM",
        )?;
        Some(json!({"address":address,"bytes":bytes,"format":"SSD1","read_only":true}))
    } else {
        check(
            main.symbol("ss_arch_debug_snapshot").is_err(),
            "unexpected debug snapshot",
        )?;
        None
    };
    let jobs = if s.kernel.job_trace && !sim {
        let (address, bytes) = main.allocation("ss_arch_job_samples")?;
        let (pending, pending_bytes) = main.allocation("ss_arch_job_pending")?;
        let threads: usize = s.apps.iter().map(|app| app.threads.len()).sum();
        let valid = |start: u32, size: u32| {
            start.is_multiple_of(4)
                && start >= ram_base
                && start
                    .checked_add(size)
                    .is_some_and(|end| end <= kernel_limit - msp)
        };
        check(
            bytes == 32 + 64 * 44
                && pending_bytes as usize == 44 * threads
                && valid(address, bytes)
                && valid(pending, pending_bytes)
                && (address + bytes <= pending || pending + pending_bytes <= address),
            "job sample allocation outside kernel RAM or overlapping",
        )?;
        Some(
            json!({"address":address,"bytes":bytes,"format":"SSJ1","capacity":64,
            "row_bytes":44,"pending_bytes":pending_bytes,"hardware_status":"UNKNOWN"}),
        )
    } else {
        check(
            main.symbol("ss_arch_job_samples").is_err()
                && main.symbol("ss_arch_job_pending").is_err(),
            "unexpected job sampler",
        )?;
        None
    };
    let trace = if s.kernel.schedule_trace {
        let (address, bytes) = main.allocation("ss_arch_schedule_samples")?;
        check(
            bytes == 32 + 1024 * 28
                && address.is_multiple_of(4)
                && address >= ram_base
                && address
                    .checked_add(bytes)
                    .is_some_and(|v| v <= kernel_limit - msp),
            "schedule sample allocation outside kernel RAM",
        )?;
        Some(
            json!({"address":address,"bytes":bytes,"format":"SSP1","capacity":1024,
            "row_bytes":28,"hardware_status":"UNKNOWN","samples_cycles":!sim}),
        )
    } else {
        check(
            main.symbol("ss_arch_schedule_samples").is_err(),
            "unexpected schedule sampler",
        )?;
        None
    };
    let budget_trace = if s.kernel.budget_trace {
        let (address, bytes) = main.allocation("ss_arch_budget_samples")?;
        check(
            protected
                && !sim
                && bytes == 16480
                && address.is_multiple_of(4)
                && address >= ram_base
                && address
                    .checked_add(bytes)
                    .is_some_and(|v| v <= kernel_limit - msp),
            "budget trace outside privileged SRAM or wrong size",
        )?;
        for symbol in ["ss_arch_mask_enter", "ss_arch_mask_leave"] {
            main.check_entry(main.symbol(symbol)? | 1)?;
        }
        Some(
            json!({"address":address,"bytes":bytes,"format":"SSBT1","capacity":512,
            "hardware_status":"UNKNOWN","source":compare_name}),
        )
    } else {
        check(
            main.symbol("ss_arch_budget_samples").is_err(),
            "unexpected budget trace",
        )?;
        None
    };
    let cycles = if s.kernel.cycle_trace && !sim {
        let (address, bytes) = main.allocation("ss_arch_cycle_samples")?;
        check(
            bytes == 1872
                && address.is_multiple_of(4)
                && address >= ram_base
                && address
                    .checked_add(bytes)
                    .is_some_and(|v| v <= kernel_limit - msp),
            "cycle sample allocation outside kernel RAM",
        )?;
        Some(
            json!({"address":address, "bytes":bytes, "format":"SSC1", "hardware_status":"UNKNOWN"}),
        )
    } else {
        check(
            main.symbol("ss_arch_cycle_samples").is_err(),
            "unexpected cycle sampler",
        )?;
        None
    };
    let axi_end=chip.ram.checked_add(chip.ram_bytes).ok_or("RAM extent overflow")?;
    let dma = if hw.devices.iter().any(|d| d.dma.is_some()) {
        let (addr, span) = main.allocation("ss_dma_staging")?;
        check(
            span == 64
                && addr.is_multiple_of(32)
                && addr >= ram_base
                && addr <= kernel_limit - msp - span
                && (chip.driver != "h743" || (chip.ram..=axi_end - 64).contains(&addr)),
            "DMA location or cache-line overlap",
        )?;
        Some(json!({"address":addr,"bytes":span,"alignment":32,"coherency_required":hw.dcache}))
    } else {
        None
    };
    let bdma = if bdma_slots>0 {
        let routes=p.dma_plan()?;
        for row in &routes {
            for (lane,stage) in [(row[2],row[6]),(row[4],row[7])] {
                if lane>0 {
                    check((lane>16)==(usize::from(stage)>=main_slots) && usize::from(stage)<main_slots+bdma_slots,
                        "DMA staging assigned to the wrong memory bank")?;
                }
            }
        }
        Some(json!({"address":0x3800_0000u32,"bytes":bdma_bytes,"first_slot":main_slots,
            "alignment":32,"coherency_required":hw.dcache,"routes":routes,"hardware":"UNKNOWN"}))
    } else {None};
    let burst = if main_slots>0 {
        let (addr, span) = main.allocation("ss_burst_staging")?;
        let end = addr.checked_add(span).ok_or("DMA extent overflow")?;
        check(
            span == 64 * main_slots as u32
                && addr.is_multiple_of(32)
                && addr >= ram_base
                && end <= kernel_limit - msp
                && (chip.driver != "h743" || (addr >= 0x2400_0000 && end <= axi_end)),
            "DMA burst staging outside reachable, aligned kernel memory",
        )?;
        if dma.is_some() {
            let (other, bytes) = main.allocation("ss_dma_staging")?;
            check(
                other >= end || addr >= other + bytes,
                "DMA staging allocations alias",
            )?;
        }
        Some(
            json!({"address":addr,"bytes":span,"alignment":32,"coherency_required":hw.dcache,"routes":p.dma_plan()?}),
        )
    } else {
        check(
            main.symbol("ss_burst_staging").is_err(),
            "unexpected burst staging",
        )?;
        None
    };
    let card_window = |second: bool, symbol: &str| -> Result<Option<Value>> {
        if !p.card_idma(second) {
            check(main.symbol(symbol).is_err(), "unexpected SDMMC staging")?;
            return Ok(None);
        }
        let (addr, span) = main.allocation(symbol)?;
        let end = addr.checked_add(span).ok_or("SDMMC window overflow")?;
        check(
            p.named_card(second)
                && !sim
                && chip.driver == "h743"
                && span == p.card_blocks(second) * 512
                && addr.is_multiple_of(32)
                && addr >= ram_base
                && addr >= 0x2400_0000
                && end <= axi_end
                && end <= kernel_limit - msp,
            "SDMMC IDMA staging size, alignment or AXI reachability",
        )?;
        for (active, name) in [
            (dma.is_some(), "ss_dma_staging"),
            (burst.is_some(), "ss_burst_staging"),
            (second && p.card_idma(false), "ss_card_staging"),
        ] {
            if active {
                let (other, bytes) = main.allocation(name)?;
                check(
                    other >= end || other.checked_add(bytes).is_some_and(|limit| limit <= addr),
                    "SDMMC staging aliases another DMA allocation",
                )?;
            }
        }
        Ok(Some(
            json!({"address":addr,"bytes":span,"alignment":32,"coherency_required":hw.dcache,"hardware":"UNKNOWN"}),
        ))
    };
    let card_idma = card_window(false, "ss_card_staging")?;
    let card2_idma = card_window(true, "ss_card2_staging")?;
    let frame_pool=if frame_plan.main_bytes!=0 {
        let (addr,span)=main.allocation("ss_frame_staging")?;
        let end=addr.checked_add(span).ok_or("frame allocation wraps")?;
        check(!sim && span==frame_plan.main_bytes && addr.is_multiple_of(32) &&
            addr>=ram_base && end<=kernel_limit-msp &&
            !(chip.driver=="h743" && main_slots>0 && (addr<0x2400_0000 || end>axi_end)),
            "invalid frame allocation, alignment or DMA reachability")?;
        for (active,name) in [
            (dma.is_some(),"ss_dma_staging"),(burst.is_some(),"ss_burst_staging"),
            (card_idma.is_some(),"ss_card_staging"),(card2_idma.is_some(),"ss_card2_staging"),(p.has_dma2d(),"ss_raster_surface")
        ] {
            if active{
                let (other,n)=main.allocation(name)?;
                check(other>=end||other.checked_add(n).is_some_and(|e|e<=addr),"frame buffers overlap DMA storage")?;
            }
        }
        Some(json!({"address":addr,"bytes":span,"alignment":32}))
    }else{
        check(main.symbol("ss_frame_staging").is_err(),"unexpected frame staging")?;
        None
    };
    let raster = if p.has_dma2d() {
        let (addr,span)=main.allocation("ss_raster_surface")?;
        let end=addr.checked_add(span).ok_or("DMA2D surface overflow")?;
        check(!sim && chip.driver=="h743" && Some(span)==p.raster_bytes()
            && addr.is_multiple_of(32) && addr>=ram_base && addr>=0x2400_0000
            && end<=axi_end && end<=kernel_limit-msp,
            "DMA2D surface size, alignment or AXI reachability")?;
        for (active,name) in [
            (dma.is_some(),"ss_dma_staging"),
            (burst.is_some(),"ss_burst_staging"),
            (card_idma.is_some(),"ss_card_staging"),(card2_idma.is_some(),"ss_card2_staging"),
        ] {
            if active {
                let (other,bytes)=main.allocation(name)?;
                check(other>=end || other.checked_add(bytes).is_some_and(|limit|limit<=addr),
                    "DMA2D surface aliases DMA staging")?;
            }
        }
        Some(json!({"address":addr,"bytes":span,"alignment":32,"format":"RGB565","coherency_required":hw.dcache,"hardware":"UNKNOWN"}))
    } else {
        check(main.symbol("ss_raster_surface").is_err(),"unexpected DMA2D surface")?;
        None
    };
    let config = main.section(".ss_config")?;
    let digest = Sha256::digest(serde_json::to_vec(&p)?);
    check(
        config.len() == 44
            && &config[..8] == b"SSCFG01\0"
            && config[8..12] == [sim as u8, protected as u8, s.kernel.mpu as u8, 1]
            && config[12..] == digest[..],
        "stale configuration or simulation marker",
    )?;
    if s.kernel.mpu {
        let marker = if protected {
            "PROTECTED\0"
        } else {
            "STANDARD_MPU\0"
        };
        check(
            main.section(".ss_manifest")? == marker.as_bytes(),
            "incorrect MPU mode marker",
        )?;
    }
    tables::abi(&p, sim, &main)?;
    let bin = fs::read(out.join("firmware.bin"))?;
    check(bin == main.expected, "BIN differs from ELF load image")?;
    let hex_file = fs::read_to_string(out.join("firmware.hex"))?;
    hex::verify(&hex_file, flash_base, &bin, &main.present, main.entry)?;
    let size_table = main.section(".ss_sizes")?;
    check(
        size_table.len() == SIZE_NAMES.len() * 4,
        "invalid target memory report",
    )?;
    let sizes = SIZE_NAMES
        .iter()
        .enumerate()
        .map(|(i, k)| (*k, word(size_table, 4 * i)))
        .collect::<std::collections::BTreeMap<_, _>>();
    let mut app_rows = Vec::new();
    let mut entries = Vec::new();
    let mut app_ranges = Vec::new();
    let mut total_app_ram = 0u32;
    let mut total_app_flash = 0usize;
    let mut all_stacks = 0u32;
    let mut kernel_stacks = 256u32;
    let mut private_ram = 0u32;
    let mut pool_offset = 0u32;
    let guard = if s.kernel.mpu { chip.mpu_guard_bytes() } else { 0 };
    for (i, a) in s.apps.iter().enumerate() {
        let dynamic_stacks = a.dynamic.as_ref().map_or(0, |d| d.stack_bytes);
        let stacks = dynamic_stacks + a.threads.iter().map(|t| t.stack_bytes).sum::<u32>();
        all_stacks += stacks;
        let mut row = json!({"name":a.name,"stack_reservation":stacks,"dynamic_stacks":dynamic_stacks,
            "threads":a.threads.iter().map(|t|json!({"name":t.entry,"bytes":t.stack_bytes,"peak":null,
                "mpu_guard_bytes":guard,"bytes_after_mpu_guard":t.stack_bytes.saturating_sub(guard)})).collect::<Vec<_>>(),
            "heap":a.dynamic.as_ref().map_or(0,|d|d.heap_bytes),"ipc_byte_payload":a.ipc.iter().filter(|o|matches!(o.kind,ss_config::IpcKind::Stream | ss_config::IpcKind::Message)).map(|o|u32::from(o.capacity)).sum::<u32>(),
            "ipc_wait_sources":a.ipc.iter().map(|o|o.members.len()).sum::<usize>(),"ipc_queue_payload":a.ipc.iter().filter(|o|o.kind==ss_config::IpcKind::Queue).map(|o|u32::from(o.capacity)*4).sum::<u32>(),
            "private_data_bss":null,"flash_image_bytes":null});
        let payload = a
            .ipc
            .iter()
            .filter(|o| o.kind == ss_config::IpcKind::Pool)
            .map(|o| u32::from(o.capacity) * u32::from(o.block_bytes.unwrap_or(0)))
            .sum::<u32>();
        row["ipc_pool_payload"] = payload.into();
        let links = a.event_links()?;
        let mut depths = vec![0usize; a.ipc.len()];
        for edge in &links {
            depths[edge.target] = depths[edge.target].max(depths[edge.source] + 1);
        }
        row["ipc_event_links"] = links.len().into();
        row["ipc_event_depth"] = depths.into_iter().max().unwrap_or_default().into();
        if let Some(part) = parts.get(i) {
            let data_end = *part.stacks.iter().min().ok_or("missing MPU stack")?;
            let dir = out.join(format!("app_{i}"));
            let raw = fs::read(dir.join("app.elf"))?;
            let unit = Image::read(
                &raw,
                part.flash..part.flash + part.flash_bytes,
                part.ram..data_end,
            )?;
            if payload != 0 {
                let base = unit.blocks("__pool", 0, payload)?;
                check(
                    main.symbol(&format!("__a{i}_pool"))? == base
                        && main.symbol(&format!("__a{i}_pool_end"))? == base + payload
                        && base >= part.ram
                        && base + payload <= data_end
                        && unit.symbol("__bs")? == base
                        && unit.symbol("__be")? >= base + payload,
                    "private block pool does not match application BSS",
                )?;
                row["ipc_pool_base"] = base.into();
            }
            let app_bin = fs::read(dir.join("app.bin"))?;
            check(
                unit.expected == app_bin
                    && main.section(&format!(".app{i}"))? == app_bin
                    && main.address(&format!(".app{i}"))? == part.flash,
                "application binary not embedded at assigned location",
            )?;
            unit.check_abi(chip.fpu.is_some())?;
            attributes::verify(unit.section(".ARM.attributes")?, &chip)?;
            tables::abi(&p, sim, &unit)?;
            check(
                unit.section(".ss_abi")? == main.section(".ss_abi")?
                    && unit.address(".ss_abi")? == part.flash,
                "independent application ABI mismatch",
            )?;
            unit.check_entry(unit.entry)?;
            unit.driver_hooks(a, &mut row)?;
            check(
                unit.symbol(&a.threads[0].entry)? | 1 == unit.entry,
                "application ELF entry differs from configuration",
            )?;
            for key in ["ds", "de", "bs", "be", "load"] {
                check(
                    main.symbol(&format!("__a{i}_{key}"))? == unit.symbol(&format!("__{key}"))?,
                    "application restore symbol mismatch",
                )?;
            }
            for t in &a.threads {
                let address = unit.symbol(&t.entry)? | 1;
                unit.check_entry(address)?;
                check(
                    main.symbol(&format!("__ss_entry_{}", entries.len()))? | 1 == address,
                    "application entry relocation mismatch",
                )?;
                entries.push(address);
            }
            total_app_ram += part.ram_bytes;
            total_app_flash += app_bin.len();
            app_ranges.push((part.flash, app_bin.len() as u32));
            row["private_data_bss"] = unit.ram.into();
            row["flash_image_bytes"] = app_bin.len().into();
            row["partition"] = json!(part);
            row["elf_sha256"] = hash(&raw).into();
            row["bin_sha256"] = hash(&app_bin).into();
            row["segments"] = json!(unit.spans);
        } else {
            if payload != 0 {
                let base = main.blocks(&format!("__a{i}_pool"), pool_offset, payload)?;
                row["ipc_pool_base"] = base.into();
                pool_offset += payload;
            }
            main.driver_hooks(a, &mut row)?;
            kernel_stacks += stacks;
            for t in &a.threads {
                let address = main.symbol(&t.entry)? | 1;
                main.check_entry(address)?;
                entries.push(address);
            }
            if tables::lifecycle(&p) {
                let addr = |key: &str| main.symbol(&format!("__a{i}_{key}"));
                let data = addr("de")?
                    .checked_sub(addr("ds")?)
                    .ok_or("invalid data ordering")?;
                let bss = addr("be")?
                    .checked_sub(addr("bs")?)
                    .ok_or("invalid bss ordering")?;
                let used = data.checked_add(bss).ok_or("private data overflow")?;
                private_ram = private_ram.checked_add(used).ok_or("RAM sum overflow")?;
                row["private_data_bss"] = used.into();
            }
        }
        app_rows.push(row);
    }
    for a in &s.apps {
        if let Some(d) = &a.dynamic {
            for _ in 0..d.threads {
                let addr = main.symbol(&d.entries[0])? | 1;
                main.check_entry(addr)?;
                entries.push(addr);
            }
        }
    }
    for (i, used) in main
        .present
        .iter()
        .enumerate()
        .skip((code_limit - flash_base) as usize)
    {
        if !used {
            continue;
        }
        let addr = flash_base + i as u32;
        check(
            app_ranges
                .iter()
                .any(|&(base, len)| addr >= base && addr - base < len),
            "non-application data in partition gap",
        )?;
    }
    tables::verify(&p, &main, &entries, sim)?;
    if hw.vendor.is_some() {
        check(
            !protected && !s.kernel.mpu,
            "HAL/LL vendor backend is forbidden in Protected or MPU images",
        )?;
        for forbidden in [
            "SystemInit",
            "SystemClock_Config",
            "SystemCoreClockUpdate",
            "PeriphCommonClock_Config",
            "HAL_Init",
            "HAL_DeInit",
            "HAL_IncTick",
            "HAL_InitTick",
            "HAL_SetTickFreq",
            "HAL_SuspendTick",
            "HAL_ResumeTick",
            "HAL_MspInit",
            "HAL_MspDeInit",
            "HAL_RCC_ClockConfig",
            "HAL_RCC_OscConfig",
            "HAL_RCC_DeInit",
            "LL_RCC_DeInit",
            "HAL_NVIC_SetPriority",
            "HAL_NVIC_EnableIRQ",
            "HAL_SYSTICK_Config",
            "g_pfnVectors",
            "__Vectors",
        ] {
            check(
                main.symbol(forbidden).is_err(),
                "vendor backend defined a forbidden system-owned symbol in final ELF",
            )?;
        }
    }
    check(
        main.symbol("__stacks_end")?
            .checked_sub(main.symbol("__stacks_start")?)
            == Some(kernel_stacks)
            && sizes["stacks"] == kernel_stacks,
        "stack reservation mismatch",
    )?;
    check(
        main.symbol("__stacks_end")? <= kernel_limit - msp
            && main.symbol("__stacks_start")? >= ram_base,
        "stack symbols outside kernel RAM",
    )?;
    let occupied = main.occupied();
    check(
        occupied <= main.load_bytes && main.load_bytes <= bin.len(),
        "inconsistent Flash byte counts",
    )?;
    check(
        occupied >= total_app_flash,
        "invalid embedded application byte count",
    )?;
    let allocated = main.ram + msp + total_app_ram;
    check(
        allocated <= capacity && private_ram <= main.ram,
        "total physical memory",
    )?;
    let timing = if protected && !sim {
        check(
            chip.budget_timer().is_some(),
            "missing physical budget clock",
        )?;
        main.check_entry(main.symbol("ss_arch_budget")? | 1)?;
        let mut timer = json!({"source":compare_name,"unit_counts":clocks.budget_hz.ok_or("missing budget clock")?/s.kernel.tick_hz,
            "irq":budget.ok_or("missing budget compare")?.1,"billing":"dispatch intervals","hardware_status":"UNKNOWN",
            "forced_compare_vector":true,"proven_stop_bound":null});
        // Native bench readers require the exact established timer schema.
        // Only a reset port has an additional table verified against its ELF.
        if let Some(binding) = compare_binding {
            timer["reset_port_binding"] = json!(binding);
        }
        timer
    } else if tables::timed(&p) {
        json!({"source":"SysTick","billing":"tick sampling","hardware_status":"N/A",
            "forced_compare_vector":false,"proven_stop_bound":null})
    } else {
        serde_json::Value::Null
    };
    Ok(json!({
        "time_enforcement": timing, "budget_trace":budget_trace, "clock_tree":clocks,
        "outcome":"IMAGE_CONSISTENT","configuration_sha256":hash(&serde_json::to_vec(&p)?),
        "elf_sha256":hash(&bytes),"bin_sha256":hash(&bin),"hex_sha256":hash(hex_file.as_bytes()),
        "entry":main.entry,"cpu":chip.cpu,"fpu":chip.fpu,"interrupts":chip.irq_count,"segments":main.spans,"applications":app_rows,
        "flash":{"base":flash_base,"capacity":hw.flash_bytes,"programmed_bytes":occupied,"raw_bin_bytes":bin.len(),
            "elf_load_bytes":main.load_bytes,"segment_padding_bytes":main.load_bytes-occupied,
            "bin_gap_bytes":bin.len()-main.load_bytes,
            "kernel_and_unpartitioned":occupied-total_app_flash,"kernel_limit":code_limit,"partition_span":flash_end-code_limit,
            "padding_bytes":bin.len()-occupied,"headroom_before_partitions":code_limit-flash_base-(main.present[..((code_limit-flash_base) as usize).min(main.present.len())].iter().rposition(|b|*b).map_or(0,|i|i as u32+1))},
        "ram":{"base":ram_base,"capacity":capacity,"loaded_or_reserved":allocated,
            "dedicated_sram4_bytes":bdma_bytes,"all_banks_bytes":allocated+bdma_bytes,
            "kernel_and_unpartitioned_segments":main.ram,"msp":msp, "compact_stack_requested":s.kernel.compact_stack, "compact_stack_active":msp == 1536,
            "thread_stacks":all_stacks,"idle_stack":256,
            "application_partitions":total_app_ram,"partition_alignment_loss":ram_end-kernel_limit-total_app_ram,
            "known_unpartitioned_private":private_ram,"kernel_headroom":kernel_limit-msp-main.symbol("__stacks_end")?,
            "compiler_layout":sizes,"proven_stack_upper_bound":null,"measured_peak":null},
        "debug_snapshot":inspection,"job_trace":jobs,"schedule_trace":trace,"cycle_trace":cycles,"dma_staging":dma,"burst_staging":burst,"bdma_staging":bdma,"frame_staging":frame_pool,"frame_layout":frame_plan,"card_idma":card_idma,"card2_idma":card2_idma,"raster":raster,"ram_bank":hw.ram_bank,"sdram":hw.sdram_plan()?,"internal_data":p.flash_partition()?,
        "cache":{"instruction_requested":hw.icache,"data_requested":hw.dcache,"compiled":!sim && (hw.icache||hw.dcache),"hardware_status":"UNKNOWN"},
        "simulation":sim,"mode":s.mode
    }))
}

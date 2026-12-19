//! Independent experimental verifier. Read the actual task descriptors and load
//! addresses, never the generated bindings or cpu.json.
use super::*;
use object::Architecture;

pub(super) fn inspect(p: &Project, out: &Path, simulation: bool) -> Result<Value> {
    let s = &p.system;
    let h = &p.hardware;
    let chip = p.chip()?;
    let c3 = chip.driver == "esp32c3";
    let s3 = chip.driver == "esp32s3";
    let esp32 = c3 || s3;
    check(
        (esp32 || chip.driver == "rvvirt" && simulation) && s.mode == Mode::Standard,
        "invalid experimental profile",
    )?;
    let flash = chip.flash..chip.flash + h.flash_bytes;
    let code = if esp32 {
        0x4038_0000..0x403a_0000
    } else {
        flash.clone()
    };
    let ram = chip.ram..chip.ram + h.ram_bytes;
    let kernel_stacks = 16_384 * u32::from(chip.cores());
    let bottom = ram.end - kernel_stacks;
    let elf = fs::read(out.join("firmware.elf"))?;
    let load = if esp32 {
        ram.start..code.end
    } else {
        code.clone()
    };
    let main = Image::read_for(
        &elf,
        load.clone(),
        ram.start..bottom,
        if s3 {
            Architecture::Xtensa
        } else {
            Architecture::Riscv32
        },
    )?;
    check(
        main.entry == code.start && main.symbol("_start")? == code.start,
        "bare boot",
    )?;
    let text = main.section(".text")?;
    let start = main.address(".text")?;
    let end = start + text.len() as u32;
    let trap = main.symbol("ss_arch_trap_entry")?;
    check(
        start == main.entry && (start..end).contains(&trap) && trap.is_multiple_of(4),
        "bare trap vector",
    )?;
    check(
        main.symbol("__kernel_top")? == ram.end && main.symbol("__kernel_bottom")? == bottom,
        "bare private kernel stacks",
    )?;
    if s3 {
        check(
            code.end - 0x6f_0000 <= ram.start,
            "S3 IRAM and DRAM aliases",
        )?;
        esp::s3_vectors(&main, trap)?;
    } else if c3 {
        check(
            code.end - 0x70_0000 <= ram.start,
            "C3 IRAM and DRAM aliases",
        )?;
        esp::c3_vectors(&main, trap)?;
    }
    let config = main.section(".ss_config")?;
    let total = s.apps.iter().map(|a| a.threads.len()).sum::<usize>();
    check(
        config.len() == 44
            && &config[..8] == if s3 { b"SSXT3201" } else { b"SSRV3201" }
            && config[8..12]
                == [
                    u8::from(simulation),
                    chip.cores(),
                    total as u8,
                    s.apps.len() as u8,
                ]
            && config[12..] == Sha256::digest(serde_json::to_vec(p)?)[..],
        "bare embedded configuration differs",
    )?;
    let descriptors = main.section(".ss_tasks")?;
    check(descriptors.len() == total * 16, "bare thread table size")?;
    let base = main.symbol("__stacks_start")?;
    let limit = main.symbol("__stacks_end")?;
    check(
        base >= ram.start
            && base.is_multiple_of(16)
            && limit <= bottom
            && limit > base
            && main.address(".stacks")? == base
            && if esp32 {
                main.symbol("__bss_end")? == base
            } else {
                main.symbol("__boot_word")?.checked_add(16) == Some(base)
            },
        "bare stack extent",
    )?;
    let (mut count, mut offset) = (0, 0u32);
    let mut apps = Vec::new();
    for (index, a) in s.apps.iter().enumerate() {
        let before = offset;
        let mut tasks = Vec::new();
        for t in &a.threads {
            let d = &descriptors[count * 16..][..16];
            let entry = word(d, 0);
            check(
                (start..end).contains(&entry)
                    && entry & 1 == 0
                    && main.symbol(&t.entry)? == entry
                    && word(d, 4) == offset
                    && word(d, 8) == t.stack_bytes
                    && d[12..] == [index as u8, a.cpu, t.priority, u8::from(t.notify)],
                "bare thread binding",
            )?;
            tasks.push(json!({"name":t.entry,"entry":entry,"cpu":a.cpu,"base":base+offset,"bytes":t.stack_bytes,"peak":null}));
            offset += t.stack_bytes;
            count += 1;
        }
        apps.push(json!({"name":a.name,"cpu":a.cpu,"stack_reservation":offset-before,"threads":tasks,
            "flash_image_bytes":null,"private_data_bss":null,"heap":0,"dynamic_stacks":0,"ipc_queue_payload":0}));
    }
    let idle = u32::from(chip.cores()) * 512;
    check(
        limit - base == offset + idle && main.ram >= offset + idle,
        "bare user and idle stack layout",
    )?;
    let bin = fs::read(out.join("firmware.bin"))?;
    let (bank, iram, rom, programmed) = if esp32 {
        let used = esp::inspect(
            &main,
            &bin,
            if s3 { 9 } else { 5 },
            code.clone(),
            ram.start..bottom,
        )?;
        ("IRAM + DRAM", used, code.end - code.start, bin.len())
    } else {
        check(main.expected == bin, "bare binary differs from ELF")?;
        ("QEMU RAM", 0, 0, main.occupied())
    };
    let hex_file = fs::read_to_string(out.join("firmware.hex"))?;
    hex::verify(
        &hex_file,
        load.start,
        &main.expected,
        &main.present,
        main.entry,
    )?;
    Ok(
        json!({"outcome":"IMAGE_CONSISTENT","simulation":simulation,"cpu":chip.cpu,"cores":chip.cores(),"interrupts":chip.irq_count,
        "entry":main.entry,"fpu":chip.fpu,"trap":trap,"applications":apps,"segments":main.spans,"ram_bank":bank,
        "elf_sha256":hash(&elf),"bin_sha256":hash(&bin),"hex_sha256":hash(hex_file.as_bytes()),
        "configuration_sha256":hash(&serde_json::to_vec(p)?),
        "flash":{"base":flash.start,"capacity":h.flash_bytes,"programmed_bytes":programmed,
            "kernel_limit":flash.end,"raw_bin_bytes":bin.len(),"padding_bytes":bin.len()-programmed,
            "simulated_code_memory":!esp32,"rom_boot_image":esp32,"headroom_before_partitions":h.flash_bytes as usize-bin.len()},
        "ram":{"base":ram.start,"capacity":h.ram_bytes+rom,"loaded_or_reserved":main.ram+kernel_stacks+iram,
            "dram_capacity":h.ram_bytes,"iram_capacity":rom,"iram_loaded":iram,"iram_base":if esp32 {Some(code.start)} else {None},
            "kernel_headroom":bottom-limit,"thread_stacks":offset,"idle_stack":idle,"application_partitions":0,
            "msp":kernel_stacks,"compiler_layout":{"runtime":main.ram-offset-idle,"stacks":offset+idle,"services":0}},
        "trusted_machine_mode":!s3,"xtensa_windowed_abi":s3,"hardware_verified":false,"verified_protected":false}),
    )
}

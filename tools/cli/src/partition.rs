//! Fixed independent executable images. No application object is linked into
//! the privileged text, even when the application uses Rust.
use super::{
    build::{text, write_json, Builder},
    Fallible,
};
use ss_config::{Mode, Partition, Recovery, Right};
use std::{collections::BTreeMap, fs};

impl Builder {
    pub(super) fn partition_sources(&self, areas: &[Partition]) -> Fallible<String> {
        write_json(&self.out.join("partitions.json"), &areas)?;
        let mut regions = String::new();
        let mut stacks = String::new();
        let mut grants = String::new();
        let mut count = 0;
        for (i, part) in areas.iter().enumerate() {
            let app = &self.p.system.apps[i];
            regions+=&format!("mpu::RegionPair{{code:ss_core::Region{{base:{},size:{}}},data:ss_core::Region{{base:{},size:{}}},restart:{}}},\n",
                part.flash,part.flash_bytes,part.ram,part.ram_bytes,app.recovery==Recovery::RestartApp);
            for addr in &part.stacks {
                stacks += &format!("{addr},");
            }
            for cap in &app.permissions {
                let id = self
                    .p
                    .hardware
                    .devices
                    .iter()
                    .position(|d| d.name == cap.device)
                    .unwrap();
                let bits = cap.rights.iter().fold(0u8, |b, r| {
                    b | match r {
                        Right::Read => 1,
                        Right::Write => 2,
                        Right::Configure => 4,
                        Right::Manage => 8,
                        Right::Reset => 16,
                        Right::Dma => 32,
                    }
                });
                grants+=&format!("ss_kernel::protection::Capability{{owner:{i},device:{id},rights:{bits},first:{},last:{},exclusive:{}}},\n",cap.first,cap.last,cap.exclusive);
                count += 1;
            }
            let lowest = part.stacks.iter().min().unwrap();
            let bytes = *lowest - part.ram;
            let mut keep = String::new();
            for t in &app.threads {
                keep += &format!("EXTERN({})\n", t.entry);
            }
            let link = format!(
                "ENTRY({})\n{keep}
MEMORY {{
 FLASH (rx) : ORIGIN = {:#x}, LENGTH = {}
 RAM (rw) : ORIGIN = {:#x}, LENGTH = {bytes}
}}
SECTIONS {{
 .ss_abi : {{ KEEP(*(.ss_abi)) }} > FLASH
 .text : ALIGN(4) {{ *(.text .text.*) *(.rodata .rodata.*) . = ALIGN(4); }} > FLASH
 .ARM.exidx : {{ *(.ARM.exidx*) }} > FLASH
 .data : ALIGN(8) {{
   __ds = .; *(.data .data.*) . = ALIGN(4); __de = .;
 }} > RAM AT> FLASH
 __load = LOADADDR(.data);
 .bss (NOLOAD) : ALIGN(8) {{
   __bs = .; *(.bss .bss.* COMMON) . = ALIGN(4); __be = .;
 }} > RAM
 /DISCARD/ : {{ *(.comment) *(.note*) }}
}}
ASSERT(__be <= {lowest}, \"application overlaps stack\")
",
                app.threads[0].entry, part.flash, part.flash_bytes, part.ram
            );
            fs::write(self.out.join(format!("app_{i}/app.ld")), link)?;
        }
        Ok(format!("static REGIONS:[mpu::RegionPair;APP_COUNT]=[{regions}];\nstatic STACK_BASE:[usize;THREAD_COUNT]=[{stacks}];\nstatic GRANTS:[ss_kernel::protection::Capability;{count}]=[{grants}];\n"))
    }

    pub(super) fn partition_script(&self, script: String, parts: &[Partition]) -> String {
        let Some(last) = parts.last() else {
            return script;
        };
        let mut areas = String::new();
        // Emit in increasing address order to keep program headers stable.
        for (i, part) in parts.iter().enumerate().rev() {
            areas += &format!(
                " .app{i} {:#x} : {{ KEEP(*(.ss.image.{i})) }} > FLASH\n",
                part.flash
            );
        }
        let marker = " .ss_manifest : ALIGN(4) { KEEP(*(.ss.manifest)) } > FLASH\n";
        script.replace("    .data :",&format!("{marker}    .data :"))
            .replace("    /DISCARD/",&format!("{areas}    /DISCARD/"))+
            &format!("\nASSERT(LOADADDR(.data)+SIZEOF(.data)<={:#x}, \"kernel flash overlaps application\")\nINCLUDE symbols.ld\n",last.flash)
    }

    pub(super) fn link_partition(
        &mut self,
        index: usize,
        flags: &[String],
        local: &mut Vec<String>,
        rust: &[String],
    ) -> Fallible<()> {
        let dir = format!("app_{index}");
        if !rust.is_empty() {
            let mut source=String::from("#![no_std]\n#[panic_handler]\nfn panic(_: &core::panic::PanicInfo)->! {unsafe{core::arch::asm!(\"udf #0\",options(noreturn));}}\n");
            for name in rust {
                source += &format!("extern crate {name};\n");
            }
            let root = self.out.join(&dir).join("image.rs");
            fs::write(&root, source)?;
            let crate_name = format!("image_{index}");
            self.rust(
                &crate_name,
                &root,
                &rust.iter().map(String::as_str).collect::<Vec<_>>(),
                true,
            )?;
            local.push(format!("lib{crate_name}.a"));
        }
        let mut args = flags.to_vec();
        args.extend([
            "-nostdlib".into(),
            format!("-T{dir}/app.ld"),
            format!("-Wl,--gc-sections,--build-id=none,-z,noexecstack,-Map={dir}/app.map"),
            "-o".into(),
            format!("{dir}/app.elf"),
            "syscalls.o".into(),
            "-Wl,--start-group".into(),
        ]);
        args.extend(local.iter().cloned());
        args.extend(["-lgcc".into(), "-Wl,--end-group".into()]);
        self.run("arm-none-eabi-gcc", &args)?;
        self.run(
            "arm-none-eabi-objcopy",
            &[
                "-O".into(),
                "binary".into(),
                format!("{dir}/app.elf"),
                format!("{dir}/app.bin"),
            ],
        )?;
        Ok(())
    }

    pub(super) fn embed_partitions(&mut self, flags: &[String]) -> Fallible<()> {
        let marker = if self.p.system.mode == Mode::Protected {
            "PROTECTED_DEV_UNVERIFIED"
        } else {
            "STANDARD_MPU"
        };
        let mut asm = format!(".section .ss.manifest,\"a\",%progbits\n.asciz \"{marker}\"\n");
        let mut symbols = String::new();
        let mut thread = 0;
        for (i, part) in self.p.partitions()?.iter().enumerate() {
            let file = format!("app_{i}/app.elf");
            let nm = self.run("arm-none-eabi-nm", &["--defined-only".into(), file])?;
            let sym: BTreeMap<_, _> = nm
                .lines()
                .filter_map(|line| {
                    let mut row = line.split_whitespace();
                    let addr = u32::from_str_radix(row.next()?, 16).ok()?;
                    row.next()?;
                    Some((row.next()?, addr))
                })
                .collect();
            let address = |s: &str| {
                sym.get(s)
                    .copied()
                    .ok_or_else(|| format!("SS409 {s} missing in app {i}"))
            };
            for key in ["ds", "de", "bs", "be", "load"] {
                let addr = address(&format!("__{key}"))?;
                symbols += &format!("__a{i}_{key} = {addr:#x};\n");
            }
            for t in &self.p.system.apps[i].threads {
                let entry = address(&t.entry)? | 1;
                if !(part.flash..part.flash + part.flash_bytes).contains(&entry) {
                    return Err(format!("SS410 invalid entry {}", t.entry).into());
                }
                symbols += &format!("__ss_entry_{thread} = {entry:#x};\n");
                thread += 1;
            }
            if address("ss_kernel_thread_exit")? != part.flash + 48 {
                return Err("SS411 unexpected syscall ABI layout".into());
            }
            let app_binary = self.out.join(format!("app_{i}/app.bin"));
            if app_binary.metadata()?.len() > part.flash_bytes as u64 {
                return Err(format!("SS412 image too large {}", text(&app_binary)).into());
            }
            asm +=
                &format!(".section .ss.image.{i},\"ax\",%progbits\n.incbin \"app_{i}/app.bin\"\n");
        }
        fs::write(self.out.join("symbols.ld"), symbols)?;
        fs::write(self.out.join("images.S"), asm)?;
        let mut args = flags.to_vec();
        args.extend([
            "-c".into(),
            "images.S".into(),
            "-o".into(),
            "partition_images.o".into(),
        ]);
        self.run("arm-none-eabi-gcc", &args)?;
        Ok(())
    }
}

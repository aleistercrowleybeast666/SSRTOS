use crate::{check, Result};
use object::{
    elf,
    read::elf::{ElfFile32, ProgramHeader},
    Architecture, Object, ObjectKind, ObjectSection, ObjectSymbol, SectionFlags, SectionKind,
    SymbolKind,
};
use serde_json::{json, Value};
use std::{collections::BTreeMap, ops::Range};

pub(super) struct Image<'a> {
    elf: ElfFile32<'a>,
    symbols: BTreeMap<String, (u32, u32)>,
    pub(super) expected: Vec<u8>,
    pub(super) present: Vec<bool>,
    /// Sum of non-overlapping PT_LOAD file sizes, including alignment bytes.
    pub(super) load_bytes: usize,
    pub(super) ram: u32,
    pub(super) spans: Vec<Value>,
    pub(super) entry: u32,
}
fn within(range: &Range<u32>, start: u32, len: u32) -> bool {
    start >= range.start && start <= range.end && len <= range.end - start
}
fn nonoverlap(others: &mut Vec<Range<u32>>, start: u32, size: u32) -> Result<()> {
    if size == 0 {
        return Ok(());
    }
    let end = start.checked_add(size).ok_or("ELF segment overflow")?;
    check(
        !others.iter().any(|r| start < r.end && r.start < end),
        "ELF overlap",
    )?;
    others.push(start..end);
    Ok(())
}
impl<'a> Image<'a> {
    pub(super) fn check_abi(&self, hard: bool) -> Result<()> {
        let object::FileFlags::Elf { e_flags, .. } = self.elf.flags() else {
            return Err("SS430 missing ARM flags".into());
        };
        let float = if hard {
            elf::EF_ARM_ABI_FLOAT_HARD
        } else {
            elf::EF_ARM_ABI_FLOAT_SOFT
        };
        check(
            e_flags
                & (elf::EF_ARM_EABIMASK | elf::EF_ARM_ABI_FLOAT_HARD | elf::EF_ARM_ABI_FLOAT_SOFT)
                == elf::EF_ARM_EABI_VER5 | float,
            "ARM EABI or floating-point convention mismatch",
        )
    }
    pub(super) fn read(bytes: &'a [u8], flash: Range<u32>, ram: Range<u32>) -> Result<Self> {
        Self::read_for(bytes, flash, ram, Architecture::Arm)
    }
    pub(super) fn read_for(
        bytes: &'a [u8],
        flash: Range<u32>,
        ram: Range<u32>,
        arch: Architecture,
    ) -> Result<Self> {
        Self::layout(bytes, flash, ram, arch, 0)
    }
    /// The ordinary reader never accepts extra RAM segments. The target
    /// kernel may opt in to exactly one isolated uninitialized SRAM4 range.
    pub(super) fn layout(
        bytes: &'a [u8],
        flash: Range<u32>,
        ram: Range<u32>,
        arch: Architecture,
        bdma_bytes: u32,
    ) -> Result<Self> {
        let d3_base = 0x3800_0000u32;
        check(
            bdma_bytes <= 8*(4096+64) && bdma_bytes.is_multiple_of(32),
            "invalid BDMA area size",
        )?;
        let mut d3_segment = false;
        let mut d3_section = false;
        let elf = ElfFile32::parse(bytes)?;
        check(
            elf.architecture() == arch
                && elf.is_little_endian()
                && elf.kind() == ObjectKind::Executable,
            "expected little-endian executable ELF32 for target ISA",
        )?;
        let endian = elf.endian();
        let entry = u32::try_from(elf.entry())?;
        if arch == Architecture::Xtensa {
            let object::FileFlags::Elf { e_flags, .. } = elf.flags() else {
                return Err("missing Xtensa flags".into());
            };
            // GNU/LLVM mixed builds have no GNU-only relaxation metadata.
            check(e_flags == 0, "unexpected Xtensa ELF flags")?;
        }
        if arch == Architecture::Riscv32 {
            let object::FileFlags::Elf { e_flags, .. } = elf.flags() else {
                return Err("missing RV32 ELF flags".into());
            };
            check(e_flags == 1, "RV32 compressed integer ABI required")?;
        }
        check(
            entry & 1 == u32::from(arch == Architecture::Arm) && flash.contains(&entry),
            "invalid entry alignment or range",
        )?;
        let mut symbols = BTreeMap::new();
        for sym in elf.symbols() {
            if sym.is_undefined() {
                check(
                    sym.is_weak() || sym.name()?.is_empty(),
                    "undefined ELF symbol",
                )?;
                continue;
            }
            if matches!(sym.kind(), SymbolKind::File | SymbolKind::Section) {
                continue;
            }
            let name = sym.name()?;
            if name.starts_with('$') || name.is_empty() {
                continue;
            }
            let old = symbols.insert(
                name.to_owned(),
                (sym.address().try_into()?, sym.size().try_into()?),
            );
            if sym.is_global()
                && old.is_some()
                && (name.starts_with("ss_") || name.starts_with("__ss_"))
            {
                return Err(format!("duplicate reserved symbol {name}").into());
            }
        }
        let mut expected = vec![0u8; (flash.end - flash.start) as usize];
        let mut present = vec![false; expected.len()];
        let mut load = Vec::new();
        let mut memory = Vec::new();
        let mut physical = Vec::new();
        let mut spans = Vec::new();
        let mut ram_used = 0u32;
        let mut stack = false;
        let mut executable = false;
        let mut high = 0;
        for ph in elf.elf_program_headers() {
            let flags = ph.p_flags(endian);
            match ph.p_type(endian) {
                elf::PT_GNU_STACK => {
                    check(flags & elf::PF_X == 0, "executable stack")?;
                    stack = true;
                    continue;
                }
                elf::PT_LOAD => {}
                elf::PT_DYNAMIC | elf::PT_INTERP | elf::PT_TLS => {
                    return Err("dynamic loader or TLS not supported".into())
                }
                _ => continue,
            }
            let (va, pa, fs, ms) = (
                ph.p_vaddr(endian),
                ph.p_paddr(endian),
                ph.p_filesz(endian),
                ph.p_memsz(endian),
            );
            let offset = ph.p_offset(endian);
            check(
                fs <= ms
                    && offset
                        .checked_add(fs)
                        .is_some_and(|n| n as usize <= bytes.len()),
                "truncated ELF load",
            )?;
            check(
                fs == 0 || within(&flash, pa, fs),
                "ELF load address outside flash",
            )?;
            check(
                flags & elf::PF_R != 0
                    && flags & (elf::PF_X | elf::PF_W) != (elf::PF_X | elf::PF_W),
                "invalid ELF permissions",
            )?;
            if bdma_bytes != 0 && va == d3_base {
                check(
                    !d3_segment
                        && fs == 0
                        && ms == bdma_bytes
                        && pa == va
                        && flags == (elf::PF_R | elf::PF_W),
                    "BDMA segment must be the exact nonexecutable, uninitialized SRAM4 pool",
                )?;
                d3_segment = true;
            } else if flags & elf::PF_W != 0 {
                check(within(&ram, va, ms), "RAM or reserved stack overlap")?;
                ram_used = ram_used.checked_add(ms).ok_or("RAM size overflow")?;
            } else {
                check(
                    within(&flash, va, ms) && va == pa && fs == ms,
                    "invalid flash segment",
                )?;
                executable |= flags & elf::PF_X != 0 && within(&(va..va + ms), entry & !1, 2);
            }
            nonoverlap(&mut memory, va, ms)?;
            nonoverlap(&mut physical, pa, fs)?;
            load.push((va, pa, offset, fs, ms, flags));
            spans.push(json!({"vma":va,"lma":pa,"file_bytes":fs,"memory_bytes":ms,"flags":flags}));
        }
        check(
            stack && executable,
            "missing stack policy or invalid entry segment",
        )?;
        let mut ranges = Vec::new();
        for sec in elf.sections() {
            let SectionFlags::Elf { sh_flags: flags } = sec.flags() else {
                continue;
            };
            if flags & u64::from(elf::SHF_ALLOC) == 0 || sec.size() == 0 {
                continue;
            }
            let start = u32::try_from(sec.address())?;
            let size = u32::try_from(sec.size())?;
            nonoverlap(&mut ranges, start, size)?;
            let &(va, pa, offset, fs, _, perm) = load
                .iter()
                .find(|&&(va, _, _, _, ms, _)| within(&(va..va + ms), start, size))
                .ok_or("unmapped allocated section")?;
            check(
                (flags & u64::from(elf::SHF_WRITE) == 0 || perm & elf::PF_W != 0)
                    && (flags & u64::from(elf::SHF_EXECINSTR) == 0 || perm & elf::PF_X != 0),
                "section permissions mismatch",
            )?;
            if sec.name()? == ".ss_bdma" || (bdma_bytes != 0 && va == d3_base) {
                check(
                    !d3_section
                        && bdma_bytes != 0
                        && va == d3_base
                        && start == d3_base
                        && sec.name()? == ".ss_bdma"
                        && sec.kind() == SectionKind::UninitializedData
                        && size == bdma_bytes
                        && sec.align() >= 32
                        // Rust #[used] may add the linker's retention hint.
                        && flags & !u64::from(elf::SHF_GNU_RETAIN)
                            == u64::from(elf::SHF_WRITE | elf::SHF_ALLOC),
                    "invalid BDMA reservation",
                )?;
                d3_section = true;
            }
            if sec.kind() == SectionKind::UninitializedData {
                continue;
            }
            let rel = start - va;
            check(
                rel <= fs
                    && size <= fs - rel
                    && sec.file_range() == Some((u64::from(offset + rel), u64::from(size))),
                "section not backed by load segment",
            )?;
            let location = (pa + rel - flash.start) as usize;
            let end = location + size as usize;
            let data = sec.data()?;
            check(data.len() == size as usize, "short section contents")?;
            expected[location..end].copy_from_slice(data);
            present[location..end].fill(true);
            high = high.max(end);
        }
        for (_, pa, offset, fs, _, _) in load {
            if fs == 0 {
                continue;
            }
            let start = (pa - flash.start) as usize;
            check(
                bytes[offset as usize..(offset + fs) as usize]
                    == expected[start..start + fs as usize],
                "nonzero bytes outside section map",
            )?;
        }
        let reservation = symbols.get("ss_bdma_staging").copied();
        check(
            d3_segment == (bdma_bytes != 0)
                && d3_section == d3_segment
                && reservation == (bdma_bytes != 0).then_some((d3_base, bdma_bytes)),
            "missing or unexpected BDMA staging symbol or pool",
        )?;
        // A loader using the ELF must not write past the last byte of the BIN.
        // BSS-only segments have no physical bytes and were omitted above.
        check(
            physical
                .iter()
                .all(|r| (r.end - flash.start) as usize <= high),
            "ELF load extends beyond flat binary",
        )?;
        let load_bytes = physical.iter().map(|r| (r.end - r.start) as usize).sum();
        expected.truncate(high);
        present.truncate(high);
        Ok(Self {
            elf,
            symbols,
            expected,
            present,
            load_bytes,
            ram: ram_used,
            spans,
            entry,
        })
    }
    pub(super) fn symbol(&self, name: &str) -> Result<u32> {
        self.symbols
            .get(name)
            .map(|s| s.0)
            .ok_or_else(|| format!("missing symbol {name}").into())
    }
    pub(super) fn allocation(&self, name: &str) -> Result<(u32, u32)> {
        let (start, len) = self
            .symbols
            .get(name)
            .copied()
            .ok_or_else(|| format!("missing allocation {name}"))?;
        let sec = self.elf.section_by_name(".bss").ok_or("missing .bss")?;
        check(
            sec.kind() == SectionKind::UninitializedData
                && u64::from(start) >= sec.address()
                && u64::from(start) + u64::from(len) <= sec.address() + sec.size(),
            "allocation outside .bss",
        )?;
        Ok((start, len))
    }
    /// Verify an explicit linker reservation at the head of a writable BSS.
    pub(super) fn blocks(&self, label: &str, offset: u32, len: u32) -> Result<u32> {
        let section = self.elf.section_by_name(".bss").ok_or("missing pool BSS")?;
        let base = self.symbol(label)?;
        let end = self.symbol(&format!("{label}_end"))?;
        check(
            section.kind() == SectionKind::UninitializedData
                && len != 0
                && base.is_multiple_of(4)
                && section.address() + u64::from(offset) == u64::from(base)
                && end.checked_sub(base) == Some(len)
                && u64::from(offset) + u64::from(len) <= section.size(),
            "block pool BSS reservation mismatch",
        )?;
        Ok(base)
    }
    pub(super) fn section(&self, name: &str) -> Result<&'a [u8]> {
        Ok(self
            .elf
            .section_by_name(name)
            .ok_or_else(|| format!("missing section {name}"))?
            .data()?)
    }
    pub(super) fn address(&self, name: &str) -> Result<u32> {
        Ok(self
            .elf
            .section_by_name(name)
            .ok_or_else(|| format!("missing section {name}"))?
            .address()
            .try_into()?)
    }
    pub(super) fn table(&self, name: &str, size: usize) -> Result<&'a [u8]> {
        let id = format!("ss_table_{name}");
        let Some(&(addr, len)) = self.symbols.get(&id) else {
            if size == 0 {
                return Ok(&[]);
            }
            return Err(format!("missing runtime table {id}").into());
        };
        check(len as usize == size, &format!("unexpected size of {id}"))?;
        if size == 0 {
            return Ok(&[]);
        }
        let offset = addr
            .checked_sub(self.address(".ss_tables")?)
            .ok_or("table address")? as usize;
        self.section(".ss_tables")?
            .get(offset..offset + size)
            .ok_or_else(|| format!("invalid table range {id}").into())
    }
    pub(super) fn occupied(&self) -> usize {
        self.present.iter().filter(|x| **x).count()
    }
    /// A named object in .rodata and a local function in another translation
    /// unit are not valid package initializers. Only the application owns it.
    pub(super) fn driver_hooks(&self, app: &ss_config::Application, row: &mut Value) -> Result<()> {
        if app.drivers.is_empty() {
            return Ok(());
        }
        let mut verified = Vec::new();
        for index in app.driver_order()? {
            let package = &app.drivers[index];
            let mut entry = None;
            if let Some(name) = &package.init {
                let mut candidates = self
                    .elf
                    .symbols()
                    .filter(|s| s.name().ok() == Some(name.as_str()) && !s.is_undefined());
                let symbol = candidates
                    .next()
                    .ok_or_else(|| format!("missing driver hook {name}"))?;
                check(
                    candidates.next().is_none()
                        && symbol.is_global()
                        && !symbol.is_weak()
                        && symbol.kind() == SymbolKind::Text
                        && symbol.size() >= 2,
                    "invalid or ambiguous driver initializer",
                )?;
                let code = u32::try_from(symbol.address())?;
                self.check_entry(code)?;
                let start = self.address(".text")?;
                let end = start
                    .checked_add(u32::try_from(self.section(".text")?.len())?)
                    .ok_or("text overflow")?;
                check(
                    within(&(start..end), code & !1, u32::try_from(symbol.size())?),
                    "driver initializer outside text",
                )?;
                entry = Some(code);
            }
            verified.push(json!({"name":package.name,"version":package.version,"license":package.license,"init":package.init,"entry":entry,"conditions":package.conditions,"requires":package.requires}));
        }
        row["drivers"] = json!(verified);
        Ok(())
    }
    pub(super) fn check_entry(&self, entry: u32) -> Result<()> {
        let start = self.address(".text")?;
        let size = u32::try_from(self.section(".text")?.len())?;
        check(
            entry & 1 == 1
                && within(
                    &(start..start.checked_add(size).ok_or("text overflow")?),
                    entry & !1,
                    2,
                ),
            "entry outside executable .text",
        )
    }
}

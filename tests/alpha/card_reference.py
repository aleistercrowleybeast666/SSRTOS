"""RAM-only independent SDHC/SDXC reference. No boot image or RTOS library."""
import argparse
from pathlib import Path
import tempfile
import struct
import subprocess
import alpha_support as c
import bench_sites as sites
from alpha_support import require, swd

SOURCE = c.HERE/"links/card_reference.c"


def build(folder, profile, write=False):
    h7 = profile == "h743zi"
    require(profile in sites.UID_BASE and type(write) is bool, "unreviewed profile")
    base = 0x24010000 if h7 else 0x20010000
    ld = folder/"memory.ld"
    ld.write_text(f"""ENTRY(Reset_Handler)
MEMORY {{ SRAM (rwx) : ORIGIN = {base:#x}, LENGTH = 64K }}
SECTIONS {{
 .text : {{ KEEP(*(.entry)) *(.text*) *(.rodata*) }} > SRAM
 . = ALIGN(32);
 .data : {{ *(.data*) }} > SRAM
 .bss (NOLOAD) : {{ *(.bss*) *(COMMON) }} > SRAM
 _top = ORIGIN(SRAM) + LENGTH(SRAM);
 ASSERT(. <= _top - 8192, "fixture overflow")
}}
""", "ascii", newline="\n")
    elf = folder/"ref.elf"
    subprocess.run(["arm-none-eabi-gcc", "-std=c11", "-mcpu=cortex-m7" if h7 else "-mcpu=cortex-m4",
                    "-mthumb", "-mfloat-abi=soft", "-ffreestanding", "-fno-builtin",
                    "-nostdlib", "-O2", "-Wall", "-Wextra", "-Werror", "-Wconversion",
                    "-DBENCH_H7="+str(int(h7)), "-DWRITE_RESTORE="+str(int(write)), "-T", ld, SOURCE, "-o", elf], check=True)
    subprocess.run(["arm-none-eabi-objcopy", "-O", "binary", elf, folder/"ref.bin"], check=True)
    binary = (folder/"ref.bin").read_bytes()
    require(0 < len(binary) <= 32768, "unexpected SRAM footprint")
    address = swd.address_of(elf, "s_card", 64, base+len(binary), base+57344)
    return base, address, binary


def run(label, item, dest, write=False):
    profile = item["profile"]
    model = c.prepare.BOARDS[profile][0]
    ctx = sites.bind(dict(board=profile, model=model), label, item)
    sites.check_live(ctx)
    with tempfile.TemporaryDirectory() as temp:
        t = Path(temp)
        base, report, data = build(t, profile, write)
        body = [*sites.guards(ctx), "reset halt", *swd.identity(model), *sites.guards(ctx),
                f"load_image ref.bin {base:#x} bin", f"verify_image ref.bin {base:#x} bin",
                f"resume {base:#x}", "sleep 15000" if write else "sleep 4000", "halt 3000", *sites.guards(ctx),
                f"verify_image ref.bin {base:#x} bin", f"dump_image ref0 {report:#x} 64",
                f"dump_image ref1 {report:#x} 64", "echo REF_OK"]
        commands = ["init", *swd.identity(model, core_only=True), "halt 3000",
                    "set err [catch {"+"\n".join(body)+"} reason]", "if {$err} {echo $reason; shutdown error}",
                    "resume", "shutdown"]
        try:
            log = sites.connection(ctx, t, commands, timeout=45)
        except Exception as ex:
            print("capture issue", label, [x[:70] for x in str(ex).splitlines() if x.startswith(
                ("Error: Failed to read", "Error: Failed to write memory at 0xe000", "Error: timed",
                 "Error: error executing", "Error: unknown command", "Error: checksum", "Error: SSRTOS"))], flush=True)
            raise RuntimeError("no verified reference") from None
        raw = (t/"ref0").read_bytes()
        require("REF_OK" in log and raw == (t/"ref1").read_bytes(), "mismatched captures")
        w = list(struct.unpack("<16I",raw))
        c.write_new(dest/(label+".json"),dict(instance=label, profile=profile, source=c.digest(SOURCE),
            image=c.digest(t/"ref.bin"), utc=c.now(), write_restore=write, words=w, loaded_at=hex(base), verified=True, copies=2))
        print(label,"result,stage,cmd,flags,count",w[1:6],"switch,mask,sequence,test,restore",w[10:15],
              "commit",hex(w[-1]),flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(allow_abbrev=False, description=__doc__)
    p.add_argument("--targets", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--test-and-restore-lba128", action="store_true", help="Only on explicitly expendable media")
    p.add_argument("labels", nargs="+")
    args = p.parse_args()
    mapping = sites.validate(c.read(args.targets))
    args.output.mkdir(parents=True, exist_ok=False)
    for label in args.labels:
        try:
            run(label, mapping[label], args.output, args.test_and_restore_lba128)
        except (RuntimeError, ValueError, subprocess.SubprocessError) as e:
            print(label, type(e).__name__, str(e)[:120] if type(e) == ValueError else "unconfirmed", flush=True)

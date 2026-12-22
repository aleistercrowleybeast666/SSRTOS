"""Create a Protected two-owner project. Never builds, connects or flashes.
The write example needs explicit, already dedicated physical sector numbers.
"""
import argparse
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]
TWIN = ROOT / "examples/dual_storage"
CARD_PINS = """PC8 = "SDMMC1_D0"
PC12 = "SDMMC1_CK"
PD2 = "SDMMC1_CMD"
"""
CARD = """
[[devices]]
name = "SDMMC1"
pins = ["PC8", "PC12", "PD2"]
settings = { init = 1, read_blocks = 1, write_blocks = 1 }
"""
CARD_APP = """#include "ss_services.h"
#include "ss_kernel.h"

void Card_Run(void)
{
    const SsMediaExtent files[] = {{.first = CARD_SECTORu, .count = 1u}};
    SsMediaVolume volume = {.files = files, .count = 1u};
    for (;;)
    {
        /* Each call is one bounded step. Reserve time for preemption and
         * stop before the job boundary even if the card is missing. */
        const SsTick start = ss_kernel_time_now();
        for (uint32_t n = 0u; n < 512u && ss_kernel_time_now() - start < 28u; ++n)
        {
            (void)ss_service_store_advance_try(ss_service_media_step, &volume);
        }
        (void)ss_kernel_job_complete();
    }
}
"""


def grant(name, first, last, write):
    rights = '"read", "write"' if write else '"read"'
    return (f'permissions = [{{device = "{name}", rights = [{rights}], '
            f'first = {first}, last = {last}, exclusive = true}}]\n')


def native(system, slot, owner, device, first, last, write):
    head, rest = system.split(f'name = "{slot}"\nowner = "{owner}"\n')
    rest = rest.replace('backend = "Ram"', f'backend = "Device"\ndevice = "{device}"', 1)
    rest = rest.replace(f'sources = ["{owner}.c"]',
                        grant(device, first, last, write) + f'sources = ["{owner}.c"]')
    return head + f'name = "{slot}"\nowner = "{owner}"\n' + rest


def card_timing(system):
    # Make one card window longer than a single 200 kHz, one-bit data phase.
    system = system.replace('tick_hz = 500', 'tick_hz = 1000')
    system = system.replace('ticks = 60', 'ticks = 100')
    system = system.replace('budget_ticks = 14', 'budget_ticks = 50').replace(
        'budget_ticks = 11', 'budget_ticks = 46')
    system = system.replace('start_ticks = 20\nlength_ticks = 20',
                            'start_ticks = 20\nlength_ticks = 60')
    system = system.replace('start_ticks = 40', 'start_ticks = 80')
    return system.replace('ticks = 180', 'ticks = 5000').replace('ticks = 240', 'ticks = 2000')


def write(path, text):
    path.write_text(text, encoding="utf-8", newline="\n")


def generate(out, card, journal):
    if not (0 <= card <= 0xffffffff and 0 <= journal < 2047):
        raise ValueError("select one SD sector and two consecutive W25Q64 sectors")
    out.mkdir(parents=True, exist_ok=False)
    hw = (ROOT / "examples/storage_demo/hardware.toml").read_text("utf8")
    hw = hw.replace("[pins]\n", "[pins]\n" + CARD_PINS)
    hw = hw.replace("init = 1 }", "init = 1, nor_blocks = 1, write_blocks = 1 }")
    write(out / "hardware.toml", hw + CARD)
    system = card_timing((TWIN / "system.toml").read_text("utf8"))
    system = native(system, "samples", "card", "SDMMC1", card, card, True)
    system = native(system, "journal", "audit", "archive", journal, journal + 1, True)
    system = system.replace('name = "dual_storage"', 'name = "dual_media"')
    # The smaller audit partition leaves the kernel and both adapters within 128 KiB.
    prefix, audit_app = system.split('name = "audit"\n')
    system = prefix + 'name = "audit"\n' + audit_app.replace("flash_bytes = 8192", "flash_bytes = 4096", 1)
    system = system.replace("slots = 16", "slots = 64").replace("slots = 8", "slots = 64")
    write(out / "system.toml", system)
    write(out / "card.c", CARD_APP.replace("CARD_SECTOR", str(card)))
    audit = (TWIN / "audit.c").read_text("utf8")
    start = audit.index("    uint8_t *memory")
    end = audit.index("    for (;;)", start)
    audit = audit[:start] + f"""    const SsMediaExtent files[] = {{
        {{.first = {journal}u, .count = 1u}}, {{.first = {journal + 1}u, .count = 1u}}
    }};
    SsMediaVolume volume = {{.files = files, .count = 2u}};
""" + audit[end:]
    audit = audit.replace("Two slots for a log and a fault. Each takes two 32-byte steps on RAM.",
                          "Never erase a sector automatically. Check partial and full counters.")
    audit = audit.replace("n < 4u", "n < 96u && ss_kernel_time_now() - start < 7u")
    audit = audit.replace("        for (uint32_t", "        const SsTick start = ss_kernel_time_now();\n        for (uint32_t")
    write(out / "audit.c", audit.replace("ss_service_storage_memory_step", "ss_service_media_step"))
    shutil.copyfile(TWIN / "control.c", out / "control.c")
    write(out / "README.md", f"""# Experimental SDMMC1 + QUADSPI

This project WRITES SDHC/SDXC sector {card} and W25Q64 sectors {journal} and {journal+1}.
Do not run it on a live filesystem or a populated partition. Confirm the pins,
supply and allowed ranges first. It never erases. Stop on full, partial or error.
The first 64 records per erased volume fit. There is no persistent append cursor
or automatic erasure. Rebooting does not locate the next free slot.
""")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--card-sector", type=int, required=True)
    parser.add_argument("--first-nor-sector", type=int, required=True)
    args = parser.parse_args()
    generate(args.out, args.card_sector, args.first_nor_sector)
    print("Generated a WRITE-CAPABLE project only. Check the exact sectors before any use.")

"""Create a Protected two-owner project. Never builds, connects or flashes.
The write example needs explicit, already dedicated physical sector numbers.
"""
import argparse
import tomllib
from pathlib import Path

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

AUDIT_GUARD = """
/* This single worker owns both sectors. Check BOTH halves before touching
 * a slot. Even a previous interrupted run may have left an occupied tail. */
typedef enum { AUDIT_HEAD, AUDIT_BODY, AUDIT_WRITE } AuditPhase;

static SsStorageResult Audit_CheckSlot(const SsStorageOp *op)
{
    SsStoreStats stats;
    if (op->action != SS_STORAGE_WRITE || op->length != 32u ||
        ss_service_store_stats(op->file, &stats) != SS_STORAGE_OK)
    {
        return SS_STORAGE_INVALID;
    }
    /* Once a record failed, leave this file for inspection. The store
     * keeps making progress on the other file if the device is idle. */
    if (stats.errors != 0u || stats.written >= 64u) { return SS_STORAGE_NO_SPACE; }
    const uint32_t at = stats.written * 64u;
    return op->offset == at || op->offset == at + 32u ? SS_STORAGE_OK : SS_STORAGE_DENIED;
}

static SsStorageResult Audit_Append(void *context, SsStoragePhase phase,
                                    const SsStorageOp *op, uint8_t *out)
{
    static AuditPhase stage;
    static uint32_t running;
    if (phase == SS_STORAGE_ABORT)
    {
        if (running == 0u) { return SS_STORAGE_OK; }
        running = 0u;
        return ss_service_media_step(context, phase, op, out);
    }
    if (phase == SS_STORAGE_BEGIN)
    {
        const SsStorageResult check = Audit_CheckSlot(op);
        if (check != SS_STORAGE_OK) { return check; }
        /* The store can start half two only after confirming half one. */
        stage = (op->offset & 32u) == 0u ? AUDIT_HEAD : AUDIT_WRITE;
    }
    const SsStoragePhase next = running == 0u ? SS_STORAGE_BEGIN : SS_STORAGE_POLL;
    SsStorageOp request = *op;
    if (stage != AUDIT_WRITE)
    {
        request.action = SS_STORAGE_READ;
        if (stage == AUDIT_BODY) { request.offset += 32u; }
    }
    const SsStorageResult r = ss_service_media_step(context, next, &request, out);
    running = (uint32_t)(r == SS_STORAGE_WAIT);
    if (r != SS_STORAGE_OK || stage == AUDIT_WRITE) { return r; }
    for (uint32_t i = 0u; i < 32u; ++i)
    {
        if (out[i] != 0xffu) { return SS_STORAGE_NO_SPACE; }
    }
    stage = stage == AUDIT_HEAD ? AUDIT_BODY : AUDIT_WRITE;
    return SS_STORAGE_WAIT;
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


def device_schedule(system, *, two_devices):
    """Use full-card service windows. Keep the control slot and all permissions intact."""
    system = card_timing(system)
    system = system.replace("ticks = 100", "ticks = 500")
    system = system.replace("budget_ticks = 50", "budget_ticks = 380" if two_devices else "budget_ticks = 446")
    system = system.replace("budget_ticks = 46", "budget_ticks = 370" if two_devices else "budget_ticks = 430")
    system = system.replace("length_ticks = 60", "length_ticks = 400" if two_devices else "length_ticks = 460")
    system = system.replace("start_ticks = 80", "start_ticks = 420" if two_devices else "start_ticks = 480")
    if two_devices:
        head, audit = system.split('name = "audit"\n')
        audit = audit.replace("budget_ticks = 15", "budget_ticks = 70", 1)
        audit = audit.replace("budget_ticks = 12", "budget_ticks = 64", 1)
        audit = audit.replace("start_ticks = 420\nlength_ticks = 20", "start_ticks = 420\nlength_ticks = 80")
        system = head + 'name = "audit"\n' + audit
    return system


def check_timing(system, *, two_devices):
    plan = tomllib.loads(system)
    spans = [(w["app"], w["start_ticks"], w["length_ticks"]) for w in plan["windows"]]
    budget = [(a["budget_ticks"], a["threads"][0]["budget_ticks"]) for a in plan["apps"]]
    card, last = (400, 80) if two_devices else (460, 20)
    expected = [(15, 12), (380, 370), (70, 64)] if two_devices else [(15, 12), (446, 430), (15, 12)]
    if (plan["kernel"]["tick_hz"] != 1000 or plan["kernel"]["frame_ticks"] != 500
            or spans != [("control", 0, 20), ("card", 20, card), ("audit", 20 + card, last)]
            or budget != expected or any(len(a["threads"]) != 1 or a["replenish_ticks"] != 500
                or any(a["threads"][0][field] != 500 for field in ("replenish_ticks", "deadline_ticks", "period_ticks"))
                for a in plan["apps"])):
        raise ValueError("unexpected storage service schedule")


def card_worker(sector, *, two_devices):
    code = CARD_APP.replace("CARD_SECTOR", str(sector))
    if code.count("n < 512u") != 1 or code.count("start < 28u") != 1:
        raise ValueError("unexpected card worker template")
    limit = 330 if two_devices else 385
    return code.replace("n < 512u", "n < 16384u").replace("start < 28u", f"start < {limit}u")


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
    system = device_schedule((TWIN / "system.toml").read_text("utf8"), two_devices=True)
    system = native(system, "samples", "card", "SDMMC1", card, card, True)
    system = native(system, "journal", "audit", "archive", journal, journal + 1, True)
    system = system.replace('name = "dual_storage"', 'name = "dual_media"')
    # The smaller audit partition leaves the kernel and both adapters within 128 KiB.
    prefix, audit_app = system.split('name = "audit"\n')
    system = prefix + 'name = "audit"\n' + audit_app.replace("flash_bytes = 8192", "flash_bytes = 4096", 1)
    system = system.replace("slots = 16", "slots = 64").replace("slots = 8", "slots = 64")
    check_timing(system, two_devices=True)
    write(out / "system.toml", system)
    write(out / "card.c", card_worker(card, two_devices=True))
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
    audit = audit.replace("n < 4u", "n < 16384u && ss_kernel_time_now() - start < 46u")
    audit = audit.replace("        for (uint32_t", "        const SsTick start = ss_kernel_time_now();\n        for (uint32_t")
    audit = audit.replace("void Audit_Run", AUDIT_GUARD + "void Audit_Run")
    audit = audit.replace("ss_service_storage_memory_step", "Audit_Append")
    control = (TWIN / "control.c").read_text("utf8")
    # The RAM client loops. A physical timeout can mean the write happened.
    control = control.replace("if (client->active == 0u)",
        "/* One scratch write and one read per boot. A timeout may follow a real write. */\n"
        "    if (client->active == 0u && *errors == 0u && *success < 2u)")
    if ("Audit_Append, &volume" not in audit or "*errors == 0u && *success < 2u" not in control
            or audit.count("n < 16384u && ss_kernel_time_now() - start < 46u") != 1):
        raise ValueError("unexpected dual_storage template")
    write(out / "audit.c", audit)
    write(out / "control.c", control)
    write(out / "README.md", f"""# Experimental SDMMC1 + QUADSPI

This project WRITES SDHC/SDXC sector {card} and W25Q64 sectors {journal} and {journal+1}.
Do not run it on a live filesystem or a populated partition. Confirm the pins,
supply and allowed ranges first. It never erases. Stop on full, partial or error.
A single SD sample write is followed by one read per boot. A timeout, mismatch
or terminal error stops the card client. Inspect the sector before rebooting.
A timed-out write may have reached the medium. Reset starts a new scratch run.
Each NOR file stops programming after 64 records, a failed record, or a nonblank
slot. Both halves are checked before writing. The other file can still progress
when the controller is idle. A reset starts at slot zero with no persistent
cursor. Use a separate recovery procedure after an interruption.

This example uses a 500 ms frame at 1 kHz. Control, SD and NOR get separate
20 / 400 / 80 ms slots. The SD and NOR workers bound each poll loop by both
a step count and a 330 / 46 ms time check. These are service settings, not
physical I/O bounds. The read-only two-device test and separate card write
test do not establish simultaneous write support on your particular media.
""")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--card-sector", type=int, required=True)
    parser.add_argument("--first-nor-sector", type=int, required=True)
    args = parser.parse_args()
    generate(args.out, args.card_sector, args.first_nor_sector)
    print("Generated a WRITE-CAPABLE project only. Check the exact sectors before any use.")

"""Protected H743 physical owners. Read-only NOR sector 7 and TF LBA 0."""
import shutil
import alpha_support as c
import lab_cards
import links
import media
from alpha_support import require


def make(dest):
    lab_cards.make(dest, "h743zi", "Protected", True)
    path = dest/"hardware.toml"
    hw = (c.ROOT/"examples/storage_demo/hardware.toml").read_text("utf8")
    hw = hw.replace("init = 1 }", "init = 1, nor_blocks = 1 }")
    hw = hw.replace("[pins]\n", "[pins]\n" + media.CARD_PINS)
    links.write(path, hw + media.CARD.replace(", write_blocks = 1", ""))
    path = dest/"system.toml"
    sys = media.native(path.read_text("ascii"), "journal", "audit", "archive", 7, 7, False)
    sys = sys.replace("expected_faults = 0", "expected_faults = 1")
    a = sys.index("routes = [")
    b = sys.index("[[apps]]", a)
    sys = sys[:a] + """clients = [
    { app = "control", request = "control.ask", response = "audit.answer", write = false }
]

""" + sys[b:]
    def ports(s, at, alignment):
        start = s.index('    { name = "log"', s.index('name = "' + at + '"\n'))
        end = s.index("\n]", start)
        send, receive = alignment
        return s[:start] + f"""    {{ name = "ask", direction = "{send}", data_type = "StorageRequest", message_bytes = 64, schema_version = 1, accepts = ["Queue"] }},
    {{ name = "answer", direction = "{receive}", data_type = "StorageResponse", message_bytes = 64, schema_version = 1, accepts = ["Queue"] }}""" + s[end:]
    sys = ports(ports(sys,"control",("Output","Input")),"audit",("Input","Output"))
    pos = sys.index('[[connections]]\nfrom = "control.log"')
    sys = sys[:pos] + """[[connections]]
from = "control.ask"
to = "audit.ask"
channel = "Queue"
capacity = 2
max_age_ticks = 2000

[[connections]]
from = "audit.answer"
to = "control.answer"
channel = "Queue"
capacity = 1
max_age_ticks = 2000

""" + sys[sys.index("[[windows]]"):]
    # Reserve a service interval for several stepped NOR status/ID/data phases.
    sys = sys.replace("length_ticks = 460", "length_ticks = 400").replace(
        "start_ticks = 480\nlength_ticks = 20", "start_ticks = 420\nlength_ticks = 80")
    sys = sys.replace("budget_ticks = 446","budget_ticks = 380").replace("budget_ticks = 430","budget_ticks = 370")
    where = sys.index('name = "audit"\n')
    sys = sys[:where] + sys[where:].replace("budget_ticks = 15","budget_ticks = 70",1).replace(
        "budget_ticks = 12","budget_ticks = 64",1)
    links.write(path, sys)
    shutil.copyfile(c.HERE/"twins/supervisor.c", dest/"control.c")
    path = dest/"card.c"
    block = path.read_text("ascii")
    initial = """    SsFault prior;
    if (ss_kernel_fault_read(0u, &prior) != SS_OK)
    {
        if (ss_driver_media_try(SS_STORAGE_DEVICE, SS_MEDIA_READ, 0u, NULL) != SS_WOULD_BLOCK) { return; }
        const SsTick start = ss_kernel_time_now();
        for (uint32_t n = 0u; n < 512u && ss_kernel_time_now()-start < 6u; ++n)
        {
            if (ss_driver_media_try(SS_STORAGE_DEVICE, SS_MEDIA_READ | SS_MEDIA_POLL, 0u, buffer) !=
                SS_WOULD_BLOCK) { return; }
        }
        __asm__ volatile("udf #0");
        return;
    }
    if (prior.app != 1u ||
        ss_driver_media_try(SS_STORAGE_DEVICE, SS_MEDIA_READ | SS_MEDIA_POLL, 0u, buffer) != SS_STALE)
    {
        return;
    }
"""
    links.write(path, '#include "ss_protection.h"\n' + block.replace("    if (ss_driver_media_try(", initial + "    if (ss_driver_media_try(", 1).replace("start < 385u", "start < 330u"))
    nor = block.replace('Card_Run', 'Audit_Run').replace(".first = 0u", ".first = 7u")
    nor = nor.replace("buffer[512]", "buffer[32]").replace("start < 385u", "start < 46u")
    nor = nor.replace(", 1u, NULL", ", 0x6000u, NULL").replace(", 0u, NULL", ", 0x7000u, NULL")
    links.write(dest/"audit.c", nor.replace(", 0u, buffer", ", 0x7000u, buffer"))
    hardware, system = c.config(dest)
    require(hardware["mcu"] == "STM32H743ZIT6" and hardware["flash_bytes"] == 131072
            and [d["settings"] for d in hardware["devices"]] == [{"init":1,"nor_blocks":1},{"init":1,"read_blocks":1}]
            and [(p["device"],p["rights"],p["first"],p["last"],p["exclusive"])
                 for a in system["apps"] for p in a.get("permissions",[])] ==
                [("SDMMC1",["read"],0,0,True),("archive",["read"],7,7,True)], "requires two read-only grants")


def verify(w, lba0):
    require(len(w) == 22 and all(type(v) == int and 0 <= v < 2**32 for v in w)
            and w[:12] == [0x5354574e,10,0,36,16,26,42,0,1,5,1,2]
            and w[12] == w[13] and w[14] == lba0 and 1 <= w[15] <= 4
            and 17500 <= (w[17]-w[16]) % 2**32 < 17520 and w[18] < 20 and 480 < w[19] < 520
            and w[20:] == [0,0x43544d54], "media, restart, pressure or progress mismatch")

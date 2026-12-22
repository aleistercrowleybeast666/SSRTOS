"""Isolated Protected test on disposable 512-byte LBA 128, never enabled by default."""
from pathlib import Path
import shutil
import alpha_support as c
import links
import lab_cards
from alpha_support import require


def make(folder, profile):
    lab_cards.make(folder, profile, "Protected", True)
    hw, cfg, task = [folder/k for k in ("hardware.toml", "system.toml", "card.c")]
    links.write(hw, hw.read_text("ascii").replace("read_blocks = 1", "read_blocks = 1, write_blocks = 1"))
    source = cfg.read_text("ascii").replace("write = false", "write = true")
    source = source.replace('rights = ["read"], first = 0, last = 0', 'rights = ["read", "write"], first = 128, last = 128')
    links.write(cfg, source)
    src = task.read_text("ascii").replace(".first = 0u", ".first = 128u")
    for key in ("SS_MEDIA_READ", "SS_MEDIA_READ | SS_MEDIA_CANCEL", "SS_MEDIA_READ | SS_MEDIA_POLL"):
        src = src.replace(key+", 0u,", key+", 128u,")
    links.write(task, src)
    shutil.copyfile(c.HERE/"links/restore.c", folder/"control.c")
    h, system = c.config(folder)
    require(len(h["devices"]) == 1 and h["devices"][0]["settings"] == dict(init=1,read_blocks=1,write_blocks=1)
            and h["devices"][0]["name"] in ("SDIO","SDMMC1")
            and system["apps"][1]["permissions"] == [dict(device=h["devices"][0]["name"],
                rights=["read","write"], first=128,last=128,exclusive=True)]
            and src.count("128u") == 4 and system["services"]["storage_instances"][0]["clients"][0]["write"],
            "not a strictly scoped disposable-card fixture")


def verify(w):
    require(len(w) == 16 and all(type(v) == int and 0 <= v < 2**32 for v in w)
            and w[:4] == [0x43415244, 9, 0, 35] and w[5:8] == [35, 1, 1]
            and w[10] < 20 and 480 < w[11] < 520 and w[12:] == [0,0,0,0x43544d54]
            and 17500 <= (w[9]-w[8]) % 2**32 < 60000 and 35 <= w[4] <= (w[9]-w[8])//500+1,
            "write, restoration, independent progress or window failure")

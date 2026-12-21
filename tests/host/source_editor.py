"""Round trip a real source through the same API used by SSStudio."""
from hashlib import sha256
import json
import os
import subprocess
from pathlib import Path
import tempfile
from editor import run


def update(d, file, action, error=None, **kw):
    edit = {"action": action, **kw}
    if "digest" in file:
        edit["digest"] = file["digest"]
    info = {"revision": file["revision"], "path": file["path"], "edit": edit}
    return run("source", d, "--edit", data=info, error=error)


def check(d):
    run("new", d, "minimal", "--mcu", "STM32G474RCT6")
    assert all((d / name).is_dir() for name in ("apps", "drivers", "include", "tests", "cubemx"))
    current = run("editor", d)
    config = d / "system.toml"
    config.write_text("# retained\n" + current["raw"]["system"], encoding="utf8", newline="\n")
    base = run("source", d)
    raw = run("source", d, "--read", "blink.c")
    assert base["revision"] == raw["revision"] != current["revision"]
    assert base["files"] == [{"path":"blink.c", "present":True, "apps":["blink"]}]
    assert raw["digest"] == sha256((d / "blink.c").read_bytes()).hexdigest()
    update(d, {**raw,"revision":current["revision"]}, "save", text="stale", error="SS023")

    for path in ("../outer.c", "apps/../../outer.h", "cubemx/main.c", "CuBEmX/file.h",
                 ".ss/build/result.c", "include/.git/hooks/x.c", "NUL.rs", "data.bin",
                 "include\\ext.c", "a:/malformed.c", "./src/x.rs", "node_modules/test.c"):
        run("source", d, "--read", path, error="SS033")
        update(d, {**base, "path":path}, "create", text="x", error="SS033")
    assert not (d.parent / "outer.c").exists()
    update(d, {**base, "path":"include/m.h"}, "create", text="x", app="blink", error="SS033")
    update(d, {**base, "path":"blink.c"}, "create", text="x", error="SS034")
    update(d, {**base, "path":"foo.c"}, "create", text="x", app="unknown", error="SS033")
    update(d, raw, "save", text="\0", error="SS033")
    outer = d.parent / "outer"
    outer.mkdir()
    link = d / "apps" / "link"
    try:
        os.symlink(outer, link, target_is_directory=True)
    except OSError:
        if os.name != "nt":
            raise
        subprocess.run(["pwsh", "-NoProfile", "-Command",
                        "$ErrorActionPreference='Stop'; New-Item -ItemType Junction "
                        "-Path $env:SS_TEST_LINK -Target $env:SS_TEST_OUTER | Out-Null"],
                       env={**os.environ,"SS_TEST_OUTER":str(outer),"SS_TEST_LINK":str(link)},
                       check=True, timeout=10)
    try:
        update(d, {**base, "path":"apps/link/test.c"}, "create", text="x", error="SS033")
        assert not (outer / "test.c").exists()
    finally:
        if link.is_symlink():
            link.unlink()
        else:
            link.rmdir()

    h = update(d, {**base, "path":"include/m.h"}, "create",
               text="#ifndef __M_H\r\n#define __M_H\r\n#define MEASURE 7u\r\n#endif\r\n")
    assert not h["config_changed"] and (d / h["path"]).read_bytes() == h["text"].encode()
    content = '#include "../include/m.h"\nunsigned Measure_ReadPin(void) { return MEASURE; }\n'
    extra = update(d, {**base, "path":"apps/extra.c"}, "create", app="blink", text=content)
    assert extra["config_changed"] and (Path(extra["config_backup"]) / "system.toml").exists()
    original = d / extra["path"]
    original.write_text("/* local */\n", encoding="utf8")
    update(d, extra, "save", text="overwritten", error="SS023")
    update(d, extra, "rename", to="apps/stale.c", error="SS023")
    assert original.read_text().startswith("/* local */") and not (d / "apps/stale.c").exists()
    local = run("source", d, "--read", extra["path"])
    extra = update(d, local, "save", text=content + "/* 测量 */\n")
    folder = Path(extra["source_backup"])
    assert (folder / "source.original").read_bytes() == local["text"].encode()
    assert json.loads((folder / "source.json").read_bytes())["digest"] == local["digest"]
    update(d, extra, "rename", to="apps/measurement.rs", error="SS033")
    update(d, extra, "rename", to="blink.c", error="SS033")
    copy = d / "apps/existing.c"
    copy.write_bytes(b"/* reserved */")
    update(d, extra, "rename", to="apps/existing.c", error="SS034")
    assert copy.read_bytes() == b"/* reserved */"
    renamed = update(d, extra, "rename", to="apps/measurement.c")
    assert renamed["config_changed"] and renamed["digest"] == extra["digest"] and not original.exists()
    assert config.read_text().startswith("# retained")
    assert run("validate", d)["system"]["apps"][0]["sources"] == ["blink.c",renamed["path"]]
    assert (d / renamed["path"]).read_bytes() == extra["text"].encode()
    print("PASS source listing, create, save, rename, conflict, path, backups and TOML",flush=True)

    run("generate",d)
    broken = update(d,renamed,"save",text=content+"\n#error source_test_error\n")
    err = run("build",d,error="SS503")
    pos = err["diagnostic"]
    assert pos and pos["file"] == renamed["path"] and pos["line"] == 4 and pos["column"] > 0, err
    assert "source_test_error" in pos["message"]
    corrected = update(d,broken,"save",text=content)
    result = run("build",d)
    assert result["status"] == "STANDARD" and run("verify",d)["image"] == "IMAGE_CONSISTENT"
    update(d,corrected,"save",text=content+"/* changed */\n")
    run("verify",d,error="SS454")
    rst = update(d,{"path":"apps/extra.rs", "revision":corrected["revision"]},
                 "create", text="#![no_std]\npub fn bad() -> u32 { wrong }\n", app="blink")
    err = run("build",d,error="SS503")
    pos = err["diagnostic"]
    assert pos and pos["file"] == rst["path"] and pos["line"] == 2, err
    print("PASS real C + Rust diagnostic locations, repair, link, verify and stale evidence")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("assertions required")
    with tempfile.TemporaryDirectory(prefix="ss source ") as tmp:
        check(Path(tmp).resolve() / "project")

"""Plan by default. Only explicit --execute with a matching private wiring file contacts a probe."""
import argparse
from pathlib import Path
import re
import struct
import tempfile
import time

import alpha_support as c
from alpha_support import swd, require
import link_check
import links
import night

GROUPS = dict(links.PAIRS, **{k: (k,) for k in ("spi_nor", "i2c_register", "tf_read")})


def plan(which):
    report = c.read(links.SAVED)
    links.check(report)
    return dict(group=which, endpoints={
        k: {**{p: report["profiles"][k][p] for p in ("elf", "board", "pins")}, "probe": ""}
        for k in GROUPS[which]}, internal_flash="08000000-0801ffff", external_write=False,
        wiring_confirmed=False, expected=None)


def validate(which, private):
    desired = plan(which)
    require(private.keys() == desired.keys() and private["endpoints"].keys() == desired["endpoints"].keys()
            and private["wiring_confirmed"] is True and private["external_write"] is False,
            "explicit confirmed plan required")
    seen = set()
    for key in GROUPS[which]:
        probe = private["endpoints"][key]["probe"]
        require(isinstance(probe, str) and re.fullmatch("[A-Za-z0-9_-]{3,64}", probe) and probe not in seen,
                "one specific probe per board")
        seen.add(probe)
        desired["endpoints"][key]["probe"] = probe
    expected = private["expected"]
    if which in links.PAIRS:
        require(expected is None, "built-in peer expectations only")
    elif expected is not None:
        maxval = dict(spi_nor=0xfffffe, i2c_register=0xffff, tf_read=0xffffffff)[which]
        require(type(expected) is int and int(which == "spi_nor") <= expected <= maxval, "bad reference")
    require(private == dict(desired, wiring_confirmed=True, expected=expected), "different authorization")


def context(root, k, endpoint):
    folder = root / k
    fixture = c.describe(links.make, k)
    _, hw, _ = fixture
    out, image, segments = c.confirmed(folder, fixture, endpoint["elf"])
    with tempfile.TemporaryDirectory() as tmp:
        addr = swd.application_symbol(out, Path(tmp), image, "link", "s_link_report", 44)
    require(hw["mcu"] == c.prepare.BOARDS[endpoint["board"]][0] and hw["pins"] == endpoint["pins"],
            "different target")
    return dict(project=folder, probe=endpoint["probe"], board=endpoint["board"], model=hw["mcu"],
                confirm=hw["mcu"]+"@"+hw["board"], sdk=c.ROOT, ranges=segments, code=endpoint["elf"],
                config=image["configuration_sha256"], address=addr)


def collect(ctx, flash):
    model, addr = ctx["model"], ctx["address"]
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        body = [*swd.identity(model), *c.dump_segments(ctx["ranges"], "firmware"),
                'echo [format "SS_SYNDROME %08x %08x" [ss_read 0xe000ed28 32] [ss_read 0xe000ed2c 32]]',
                f"dump_image result1.bin {addr:#x} 44", f"dump_image result2.bin {addr:#x} 44"]
        cmd = ["init", *swd.identity(model, core_only=True), "halt 3000",
               "set failed [catch {" + "\n".join(body) + "} reason]",
               "if {$failed} {resume; echo $reason; shutdown error}", "resume", "shutdown"]
        output = c.connection(ctx["probe"], model, t, cmd)
        c.verify_segments(t, ctx["ranges"], "firmware")
        values, = re.findall(r"(?m)^SS_LIVE (\w+) (\w+) (\d+)\s*$", output)
        require(values == (flash["cpuid"], flash["idcode"], str(flash["flash_kib_observed"])), "different CPU")
        syndrome, = re.findall(r"(?m)^SS_SYNDROME (\w+) (\w+)\s*$", output)
        require(not any(int(n, 16) for n in syndrome), "fault on target")
        raw = (t / "result1.bin").read_bytes()
        require(raw == (t / "result2.bin").read_bytes(), "unstable readback")
        return list(struct.unpack("<11I", raw))


def exercise():
    n = 0
    for group in GROUPS:
        from copy import deepcopy
        p = plan(group)
        for i, ep in enumerate(p["endpoints"].values()):
            ep["probe"] = f"mock{i}"
        n += link_check.reject(validate, group, p)
        p["wiring_confirmed"] = True
        validate(group, p)
        for field, value in [("external_write", True), ("internal_flash", "all"), ("expected", -1)]:
            n += link_check.reject(validate, group, dict(p, **{field:value}))
        for key in p["endpoints"]:
            for field, value in [("board", "wrong"), ("pins", {}), ("probe", ""), ("elf", "0"*64)]:
                bad = deepcopy(p)
                bad["endpoints"][key][field] = value
                n += link_check.reject(validate, group, bad)
        if group in links.PAIRS:
            for e in p["endpoints"].values():
                e["probe"] = "same"
            n += link_check.reject(validate, group, p)
    print("PASS", n, "preflight rejections, no probe")


def execute(which, root, entry, output):
    # Match every image and every probe before writing the first internal sector.
    private = c.read(entry)
    validate(which, private)
    targets = {k: context(root, k, private["endpoints"][k]) for k in GROUPS[which]}
    require(not output.exists(), "use a new output directory")
    for ctx in targets.values():
        cmd = night.command(ctx)
        require(cmd["dry_run"] and cmd["command"] == swd.program_command(ctx["probe"], ctx["model"]),
                "different flash preview")
        swd.identify(ctx["probe"], ctx["model"])
    output.mkdir(parents=True)
    programs, replies = {}, {}
    for k, ctx in targets.items():
        p = night.program(ctx)
        programs[k] = p
        c.write_new(output / (k + "-flash.json"), {f: p[f] for f in
                    ("board", "model", "elf", "config", "verified", "segments", "cpuid", "idcode")})
    time.sleep({"can": 4, "uart": 6, "tf_read": 26}.get(which, 3))
    for k, ctx in targets.items():
        replies[k] = collect(ctx, programs[k])
        c.write_new(output / (k + "-report.json"), dict(words=replies[k], utc=c.now()))
    verdict = "PASS"
    if which in links.PAIRS:
        link_check.pair(which, replies)
    else:
        verdict = link_check.verify(which, replies[which], private["expected"])
    c.write_new(output / "summary.json", dict(group=which, endpoint_check=verdict,
                reports=replies, expectations=private["expected"], image=c.identity(plan(which))))
    print(which, verdict, "specific endpoints only")
    if verdict != "PASS":
        raise SystemExit("reference missing. Observation retained, do not claim a device identity.")


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    a.add_argument("group", choices=GROUPS)
    a.add_argument("--plan", type=Path, help="new private file")
    a.add_argument("--negative", action="store_true")
    a.add_argument("--projects", type=Path)
    a.add_argument("--wiring", type=Path)
    a.add_argument("--output", type=Path)
    a.add_argument("--execute", action="store_true")
    x = a.parse_args()
    if x.execute:
        require(x.projects and x.wiring and x.output and not (x.negative or x.plan),
                "use --projects --wiring --output after confirming actual wiring")
        execute(x.group, x.projects.resolve(), x.wiring, x.output)
    else:
        require(not (x.projects or x.wiring or x.output), "plan only")
        if x.negative:
            exercise()
        if x.plan:
            c.write_new(x.plan, plan(x.group))
        print(plan(x.group))

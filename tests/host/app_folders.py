"""Exercise composable, per-application sources with the same CLI as both editors."""
from pathlib import Path
import argparse
import tempfile
import tomllib

from editor import ROOT, run

PART = "STM32F407VET6"


def build(folder, simulate=True):
    run("build", folder)
    v = run("verify", folder)
    assert v["verification"]["status"] == "PASS" and v["image"] == "IMAGE_CONSISTENT"
    if simulate:
        run("test", folder)
        sim = run("verify", folder, "--simulation")
        assert sim["simulation"] and sim["verification"]["status"] == "PASS"
    print("PASS", folder.name, "target", v["elf_sha256"][:12], "QEMU" if simulate else "", flush=True)


def make(root, template):
    dest = root / template
    args = ["new", dest, template]
    if template not in {"driver", "bus", "protected_device"}:
        args += ["--mcu", PART]
    plan = run(*args, "--app-folders", "--preview")
    assert not dest.exists()
    run(*args, "--review", plan["review"], error="SS617")
    assert not dest.exists()
    run(*args, "--app-folders", "--review", plan["review"])
    assert (dest/"system.toml").read_text("utf8") == plan["system_toml"]
    model = run("validate", dest)
    for app in model["system"]["apps"]:
        packages = {s:d["name"] for d in app.get("drivers",[]) for s in d["sources"]}
        for name in app["sources"]:
            directory = f"drivers/{packages[name]}/" if name in packages else f"apps/{app['name']}/"
            assert name.startswith(directory)
            old = Path(name).name
            assert (dest/name).read_bytes() == (ROOT/"examples"/template/old).read_bytes()
            assert not (dest/old).exists()
    for header in (ROOT/"examples"/template).glob("*.h"):
        apps = model["system"]["apps"]
        target = dest/"apps"/apps[0]["name"] if len(apps) == 1 else dest/"include"
        if template == "driver":
            target = dest/"drivers"/"echo"
        assert (target/header.name).read_bytes() == header.read_bytes()
        assert not (dest/header.name).exists()
    if template == "driver":
        package = dest/"drivers"/"echo"
        manifest = package/"driver.toml"
        assert manifest.read_bytes() == (ROOT/"examples"/"driver"/"driver.toml").read_bytes()
        assert all((package/name).is_file() for name in tomllib.loads(manifest.read_text())["sources"])
        reg, = model["system"]["apps"][0]["drivers"]
        assert reg["sources"] == ["drivers/echo/echo.c", "drivers/echo/pattern.c"]
        assert not (dest/"driver.toml").exists()
    assert not run("scaffold", dest, "--apply")["created"]
    return dest


def add_workers(folder):
    system = folder/"system.toml"
    paths = ["apps/status/main.c", "apps/counter/main.rs"]
    for name, entry, path in zip(("status","counter"), ("Status_Run","counter_run"), paths):
        with system.open("a",encoding="utf8") as f:
            f.write(f'\n[[apps]]\nname = "{name}"\nsources = ["{path}"]\n'
                    f'threads = [{{ entry = "{entry}", priority = 12, stack_bytes = 2048 }}]\n')
    assert len(run("editor", folder)["model"]["system"]["apps"]) == 4
    plan = run("scaffold", folder)
    assert [r["file"] for r in plan["preview"]] == paths and not plan["manual"]
    assert all(not (folder/p).parent.exists() for p in paths)
    assert run("scaffold", folder, "--apply")["created"] == paths
    assert all((folder/p).read_text("utf8") == row["code"] for p,row in zip(paths,plan["preview"]))
    (folder/paths[0]).write_text("// user-owned\n" + plan["preview"][0]["code"], "utf8")
    assert not run("scaffold", folder, "--apply")["created"]
    assert (folder/paths[0]).read_text("utf8").startswith("// user-owned")
    assert {"status","counter"} <= {a["name"] for a in run("validate",folder)["system"]["apps"]}


def rewire(folder):
    # Neither endpoint imports its peer, even when both names and wiring change.
    system = folder/"system.toml"
    raw = system.read_text("utf8")
    original = {p:p.read_bytes() for p in (folder/"apps").rglob("*") if p.is_file()}
    raw = raw.replace('name = "sensor"', 'name = "input_stage"').replace('name = "filter"', 'name = "consumer"')
    raw = raw.replace('from = "sensor.sample"', 'from = "@samples"').replace('to = "filter.reading"', 'to = "consumer.reading"')
    raw += '\n[[topics]]\nname = "samples"\nsource = "input_stage.sample"\n'
    system.write_text(raw,"utf8")
    model = run("editor", folder)["model"]["system"]
    assert model["connections"][0]["from"] == "@samples" and model["connections"][0]["to"] == "consumer.reading"
    assert model["topics"][0]["source"] == "input_stage.sample"
    assert {p:p.read_bytes() for p in original} == original
    assert tomllib.loads(raw)["apps"][0]["sources"] == ["apps/sensor/sensor.c"]


def exercise(root, compile_images):
    catalog = run("catalog")
    supported = {t["id"] for t in catalog["templates"] if t.get("app_folders")}
    assert supported == {"minimal", "components", "protected_small", "protected_app", "protected_records", "mixed", "rust_app", "driver", "bus", "protected_device"}
    run("new", root/"unsupported", "shell", "--app-folders", error="SS015")
    assert not (root/"unsupported").exists()
    for template in sorted(supported):
        folder = make(root, template)
        if template == "components":
            rewire(folder)
            add_workers(folder)
        if compile_images:
            build(folder, simulate=template != "driver")
        else:
            print("PASS", template, flush=True)
    driver = root/"driver_flat"
    run("new", driver, "driver")
    claim, = run("editor", driver)["driver_requirements"]
    assert (claim["app"],claim["package"],claim["interface"]) == ("probe","echo","spi_transfer_word")
    assert claim["permission"]["rights"] == ["read","write"] and claim["covering_grants"] == [0]
    flat = root/"flat"
    run("new",flat,"minimal")
    assert (flat/"blink.c").is_file()
    # Do not generate a driver implementation or overwrite a non-file.
    raw = (flat/"system.toml").read_text("utf8")
    (flat/"system.toml").write_text(raw.replace("blink.c","drivers/sensor.c"),"utf8")
    assert run("scaffold",flat,"--apply")["manual"] and not (flat/"drivers/sensor.c").exists()
    (flat/"system.toml").write_text(raw.replace("blink.c","apps/collision/main.c"),"utf8")
    (flat/"apps/collision").write_text("owned","utf8")
    run("scaffold",flat,"--apply",error="SS033")
    assert (flat/"apps/collision").read_text("utf8") == "owned"
    print("PASS application directory layout, review binding, source preservation, TOML rewiring")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--build", action="store_true")
    with tempfile.TemporaryDirectory(prefix="ss-apps-") as d:
        exercise(Path(d)/"中文 工程", parser.parse_args().build)

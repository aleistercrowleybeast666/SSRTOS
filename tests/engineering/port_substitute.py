"""Use an installed Windows kit to replace PortPair's producer in a fresh private project.

Run both with and without --keep-timer. Only the hardware declaration changes
between those two runs. Compare each result with the same unmodified reference.
No real device or programming interface is opened.
"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import tempfile


REPLAY = """#include "ss_app.h"
#include "ss_config.h"
#include "ss_kernel.h"

void Replay_Run(void)
{
    uint32_t value = 0u;
    for (;;)
    {
        SsDelivery delivery;
        if (ss_app_port_write(SS_PORT_POINT, ++value, &delivery) != SS_OK ||
            delivery.failed != 0u || ss_kernel_job_complete() != SS_OK)
        {
            return;
        }
    }
}
"""


def require(condition, why):
    if not condition:
        raise RuntimeError(why)


def digest(file):
    return sha256(file.read_bytes()).hexdigest()


def section(image, name, temp):
    target = temp / "section.bin"
    subprocess.run(["arm-none-eabi-objcopy", "-O", "binary", "-j", name, image, target],
                   capture_output=True, check=True, timeout=30)
    body = target.read_bytes()
    require(body, "Empty " + name)
    return body


def compare(sdk, reference, project, keep_timer):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("SSRTOS_")}
    env["SSRTOS_HOME"] = str(project.parent/"home")

    def run(*args, reject=None):
        r = subprocess.run([sdk/"dist/ss.exe", *args, "--json"], cwd=sdk,
                           capture_output=True, env=env, timeout=360)
        reply = json.loads(r.stdout)
        if reject:
            require(r.returncode and not reply["ok"] and reply["code"] == reject, reply)
            return
        require(r.returncode == 0 and reply["ok"], reply)
        return reply["data"]

    files = sdk/"community/structure"
    client = Path("apps/client/client.c")
    require(digest(reference/client) == digest(files/"client.c"), "Use an unmodified PortPair client")
    require(json.loads((reference/"ssrtos.lock").read_bytes())["snapshot"] == digest(sdk/"project-sdk.json"),
            "Different SDK")
    run("new", project, "protected_app", "--app-folders", "--embed-sdk", "--mcu", "STM32F407VET6")
    if keep_timer:
        # Keep the peripheral declaration, without assigning it to any app.
        (project/"hardware.toml").write_bytes((reference/"hardware.toml").read_bytes())
    (project/client).write_bytes((reference/client).read_bytes())
    (project/"apps/replay").mkdir()
    (project/"apps/replay/replay.c").write_text(REPLAY, "utf8", newline="\n")
    # Replace one side of the contract only. Start with the stale route.
    raw = (files/"pair.toml").read_text("utf8")
    system = project/"system.toml"
    text = "\n".join(s for s in raw.splitlines() if not s.startswith("permissions =")) + "\n"
    text = text.replace('"PortPair"', '"PortReplay"').replace("meter", "replay").replace("Meter_Run", "Replay_Run")
    text = text.replace('name = "sample"', 'name = "point"')
    system.write_text(text, "utf8", newline="\n")
    run("validate", project, reject="SS319")
    system.write_text(text.replace('"replay.sample"', '"replay.point"'), "utf8", newline="\n")
    model = run("validate", project)
    devices = [d["name"] for d in model["hardware"]["devices"]]
    require(devices == (["TIM2"] if keep_timer else []) and len(model["system"]["apps"]) == 2
            and not run("editor", project)["driver_requirements"]
            and all(not a["permissions"] and not a.get("drivers") for a in model["system"]["apps"]),
            "Unexpected devices, drivers or grants")
    result = dict(client_source=digest(project/client), changes="meter.sample to replay.point",
                  stale_route="SS319", physical="NOT_RUN", devices=devices, grants=0,
                  sdk=digest(sdk/"project-sdk.json"), system=digest(system), hardware=digest(project/"hardware.toml"))
    require((project/client).read_bytes() == (reference/client).read_bytes(), "Consumer source changed")
    for folder, cmd, options in (("build", "build", []), ("simulation", "test", ["--simulation"])):
        run(cmd, project)
        report = run("verify", project, *options)
        require(report["image"] == "IMAGE_CONSISTENT" and report["verification"]["status"] == "PASS"
                and report["simulation"] == bool(options), "Incorrect artifact scope")

        def identities(root):
            path = root/".ss"/folder
            image = json.loads((path/"image.json").read_bytes())
            app, = (a for a in image["applications"] if a["name"] == "client")
            require(image["elf_sha256"] == digest(path/"firmware.elf")
                    and app["elf_sha256"] == digest(path/"app_1/app.elf")
                    and app["bin_sha256"] == digest(path/"app_1/app.bin"), "Changed image")
            abi = section(path/"app_1/app.elf", ".ss_abi", project.parent)
            text = section(path/"user_1_0.o", ".text.Client_Run", project.parent)
            ids = dict(elf_sha256=app["elf_sha256"], bin_sha256=app["bin_sha256"],
                       header=digest(path/"app_1/ss_config.h"), abi_bytes=len(abi),
                       client_text=sha256(text).hexdigest(), client_bytes=len(text))
            return ids, image["elf_sha256"]

        old, first = identities(reference)
        new, second = identities(project)
        require(first != second and report["elf_sha256"] == second, "Expected a newly built full image")
        require(old["header"] == new["header"] and old["client_text"] == new["client_text"],
                "Local port constants or pre-link client code changed")
        result[folder] = dict(before=old, after=new, same_payload=old["bin_sha256"] == new["bin_sha256"],
                              old_firmware=first, new_firmware=second)
        if options:
            outcome = (project/".ss/simulation/simulation.log").read_text("utf8").strip().splitlines()[-1]
            require(outcome == "RESULT 0 FAULTS 0", outcome)
            result[folder]["result"] = outcome
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sdk", required=True, type=Path)
    parser.add_argument("--reference", required=True, type=Path, help="Embedded PortPair built with --verify")
    parser.add_argument("--keep-timer", action="store_true", help="Leave TIM2 configured with no application grants")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="ss-port-swap-") as d:
        print(json.dumps(compare(args.sdk.resolve(strict=True), args.reference.resolve(strict=True), Path(d)/"PortReplay", args.keep_timer),
                         sort_keys=True, indent=2))

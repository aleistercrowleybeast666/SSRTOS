"""Build a local per-user SSStudio installer from the verified, unmodified Windows ZIP."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from zipfile import ZipFile

import release as kit
from kit_layout import require

ROOT = kit.ROOT
SETUP = ROOT / "tools/studio/Setup"
HOST = ROOT / "tools/studio/Host"


def compile_windows(sources, out, icon, resources, install=False, entry=None):
    csc = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    require(csc.is_file(), ".NET Framework x64 compiler is required")
    cmd = [csc, "/utf8output", "/nologo", "/target:winexe", "/platform:x64",
           "/codepage:65001", "/optimize+", "/warn:4", "/warnaserror+",
           "/reference:Microsoft.CSharp.dll", "/reference:System.Windows.Forms.dll",
           "/reference:System.Web.Extensions.dll", "/reference:System.IO.Compression.dll",
           "/reference:System.Drawing.dll", "/win32manifest:" + str(HOST / "app.manifest"),
           "/win32icon:" + str(icon), "/out:" + str(out)]
    if install:
        cmd.append("/define:INSTALL")
    if entry:
        cmd.append("/main:" + entry)
    for name, path in resources.items():
        require("," not in str(path), "use a build folder without commas")
        cmd.append("/resource:" + str(path) + "," + name)
    subprocess.run([*cmd, *sources], check=True)


def check(setup, archive, expected=None):
    """Compare the embedded bytes directly. Do not execute downloaded installers."""
    binary = setup.read_bytes()
    require(len(binary) <= kit.MAX_KIT, "oversized installer")
    if expected is not None:
        require(kit.digest(binary) == expected, "installer digest mismatch")
    kit.layout.windows_x64(setup.name, binary)
    kit.layout.public_data(setup.name, binary)
    kit.layout.check_build_paths(setup.name, binary, ROOT, setup.parent)
    body = archive.read_bytes()
    require(binary.count(body) == 1, "installer must embed exactly the supplied Windows kit")
    return dict(sha256=kit.digest(binary), bytes=len(binary), archive=kit.digest(body))


def compile_setup(archive, out, info, work, test=None):
    with ZipFile(archive) as z:
        receipt = z.read(kit.BASENAME + "/" + kit.MANIFEST)
        icon = work / "studio.ico"
        icon.write_bytes(z.read(kit.BASENAME + "/dist/studio.ico"))
        release = json.loads(z.read(kit.BASENAME + "/website/release.json"))
    require(re.fullmatch(r"v[0-9A-Za-z.\-]+", release["tag"]) and
            release["components"] == kit.VERSION, "invalid release identifier")
    digest = kit.digest(archive.read_bytes())
    values = {
        "Version": release["tag"][1:], "Revision": info["git"],
        "Id": f"SSStudio-{release['tag']}-{digest[:12]}",
        "Title": f"SSStudio {release['tag']} · {info['git'][:8]}",
        "Prefix": kit.BASENAME + "/", "ManifestHash": kit.digest(receipt),
        "ArchiveHash": digest, "Count": len(info["files"]),
        "KiB": (sum(f["bytes"] for f in info["files"].values()) + len(receipt) + 1023) // 1024,
        "MaxPath": max(map(len, info["files"])) + 1,
    }
    data = work / "receipt.json"
    data.write_bytes(receipt)
    meta = work / "Package.cs"
    meta.write_text("namespace SSStudioSetup { internal static class Package {\n" +
                    "".join("internal const " + ("int" if isinstance(v, int) else "string") + " " +
                            k + " = " + json.dumps(v) + ";\n" for k, v in values.items()) +
                    "} }\n", "utf8")
    helper = work / "Maintenance.exe"
    resources = dict(receipt=data)
    sources = [SETUP / (k+".cs") for k in ("Kit", "Program", "Registration")] + [meta]
    compile_windows(sources, helper, icon, resources)
    resources.update(kit=archive, maintenance=helper)
    compile_windows(sources, out, icon, resources, install=True)
    if test:
        harness, instrument = test
        compile_windows([*sources, harness], instrument, icon, resources, True, "SSStudioSetup.RegistrationFixture")
    return values


def build(archive, destination, expected, test=None):
    archive = archive.resolve(strict=True)
    info = kit.verify(archive, expected=expected)
    require(destination.suffix.lower() == ".exe" and not destination.exists(),
            "choose a new setup .exe output path")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="ss-setup-", dir=destination.parent) as tmp:
        work = Path(tmp).resolve()
        path = work / "Install.exe"
        values = compile_setup(archive, path, info, work, test)
        result = check(path, archive)
        require(result["archive"] == expected == values["ArchiveHash"],
                "Windows kit changed during compilation")
        subprocess.run([path, "--verify-payload"], check=True, creationflags=subprocess.CREATE_NO_WINDOW)
        path.rename(destination)
    return {**result, "git": info["git"], "entries": len(info["files"]), "signed": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(json.dumps(build(args.archive, args.output, kit.checksum_for(args.archive)), indent=2))

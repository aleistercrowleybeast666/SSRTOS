"""Opt-in bench inputs for the post-Alpha port revision, independent of frozen Alpha records."""
import os
from pathlib import Path

import alpha_support as c
from alpha_support import require

MANIFEST = Path(__file__).with_name("port-night-sdk.json")
PIN = "5264e282e843230726331f8b5422bb75e3c7f2da74e3bdb47a25d2e7567030a5"
SDK = "088eed6938df1257af52c19c918556dd314716ef88a0e5972bea6fc508264184"
TOOLS = {"ss.exe": "4622becc8857c8123366488dfae402fbb28f6ae23ac591f42c79cf7fa2ae7ae0",
         "ss-verify.exe": "10bf6700837fdc7d13ee9a816a71ea28387a2a8c6ac63d08c797c946d1566bdf"}
SCHEMA = "ssrtos-port-monitor-1"


def descriptor():
    require(c.digest(MANIFEST) == PIN, "unrecognized port bench descriptor")
    data = c.read(MANIFEST)
    require(data["schema"] == 1 and data["id"] == SDK and set(data["toolchains"]) == {"h743zi", "f407ve"}
            and len(set(data["files"])) == len(data["files"]) == 460, "incomplete port bench inputs")
    return data


def inputs():
    files = {}
    for key in descriptor()["files"]:
        path = (c.ROOT / key).resolve(strict=True)
        require(path.is_relative_to(c.ROOT) and path.is_file() and path.relative_to(c.ROOT).as_posix() == key,
                "unrecognized port input")
        files[key] = c.digest(path)
    require(c.identity(files) == SDK, "changed port diagnostic SDK")
    return files


def toolchain(board, value):
    return board in ("f407ve", "h743zi") and descriptor()["toolchains"][board] == value


def check_host():
    # Programming must use the measured release executables. Replay is host independent.
    cli = Path(os.environ.get("SSRTOS_CLI", "ss")).resolve(strict=True)
    require(cli.name == "ss.exe" and all(c.digest(cli.with_name(k)) == v for k, v in TOOLS.items()),
            "different port bench CLI or verifier")

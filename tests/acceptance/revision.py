"""Identify the reviewed device configuration and exact SDK input set."""
import baseline
import board_delta as bd
from baseline import identity, replay, require, ROOT

PUBLIC = bd.PUBLIC
SDK = PUBLIC / "device-revision.json"
REBUILT = PUBLIC / "device-builds.json"
RETEST = PUBLIC / "device-reruns.json"
PIN = "1a7123b11afaf1be88ad17d504795380aa5815e4"
OLD = "5d96bca87aba2a1a7795e140e1230b4b6b5877eb9a8c9289a86cc9575efeb5ed"
CURRENT = "b99ac7beaf93b4d6ea45c0d8579900b45b9e764c6bb4f886cd05dddb8c25dc1b"


def current_sdk():
    ref, change = replay.read(bd.BUILDS), replay.read(SDK)
    require(identity(ref) == OLD and change["reference"] == OLD and change["revision"] == PIN,
            "different reference or runtime revision")
    before = ref["sdk"]
    patch = change["changes"]
    require(set(patch) <= before.keys() and all(before[k] != v for k, v in patch.items()),
            "unexpected SDK membership or unchanged patch input")
    sdk = {**before, **patch}
    require(identity(sdk) == CURRENT == change["sdk"], "unrecognized SDK revision")
    baseline.file_map(ROOT, sdk, "reviewed SDK")
    return sdk

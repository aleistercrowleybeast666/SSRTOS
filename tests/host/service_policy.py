"""Check the two independent Shell grants using drafts. No builds or hardware."""
import copy
from itertools import product
from pathlib import Path
import tempfile

from editor import run


def check(project):
    run("new", project, "services")
    state = run("editor", project)
    accepted = 0
    for supervises, control, admin, custom in product((False, True), repeat=4):
        model = copy.deepcopy(state["model"])
        system = model["system"]
        apps = {app["name"]: app for app in system["apps"]}
        apps["console"]["supervises"] = ["sensor"] if supervises else []
        apps["sensor"]["shell_control"] = control
        system["services"]["shell_admin"] = admin
        if not custom:
            system["commands"] = [cmd for cmd in system["commands"] if not cmd["admin"]]
        assert any(cmd["admin"] for cmd in system["commands"]) == custom
        assert any(not cmd["admin"] for cmd in system["commands"])
        error = None
        if control and not supervises:
            error = "SS328"
        elif custom and not (admin and supervises):
            error = "SS321"
        data = dict(model=model, revision=state["revision"])
        reply = run("draft", project, data=data, error=error)
        if not error:
            assert reply["model"] == model
            accepted += 1
    assert accepted == 8
    assert run("editor", project) == state
    print("PASS 16 Shell policy drafts, 8 accepted, 8 rejected, source unchanged")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable Python assertions")
    with tempfile.TemporaryDirectory() as directory:
        check(Path(directory) / "policy")

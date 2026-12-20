"""Offline comparison of the two specific HIL populations, requiring local archives."""
import argparse
import json
import struct
from common import ROOT, fingerprints, require, run, save, sha

REVISIONS = ("ed1c65b93e7d9321f9bc5cbcfdf720dd9ffb53df",
             "5029f77316910748582f123424f0b057c916ec16")
FILE = "kernel/src/scheduler.rs"
RESULT_PATH = ROOT / "tests/hardware/results"


def capture(board, suffix):
    name = board + "-lifecycle"
    path = RESULT_PATH / (name + suffix + ".json")
    record = json.loads(path.read_bytes())
    installed = record["program"]["elf"]
    require(record["observation"]["result"] == "PASS" and record["observation"]["matched_elf"]
            and record["observation"]["elf"] == installed and record["program"]["verified"]
            and not record["program"]["verified_protected"], "unconfirmed HIL artifact")
    folder = ROOT / "target/bench/artifacts" / name / installed[:16]
    require(sha((folder / "firmware.elf").read_bytes()) == installed, "incorrect archived ELF")
    evidence = json.loads((folder / "evidence.json").read_bytes())
    for rel in ("firmware.elf", "firmware.bin", "resolved.json", "toolchain.json",
                "commands.json", "app_0/app.elf", "app_0/app.bin",
                "app_1/app.elf", "app_1/app.bin", "proof.json", "Evidence.lean"):
        require(sha((folder / rel).read_bytes()) == evidence["files"][rel], f"archive mismatch {rel}")
    return folder, evidence, path


def differences(a, b, sources):
    require(len(a) == len(b), "image size changed")
    changed = [i for i, (x, y) in enumerate(zip(a, b)) if x != y]
    rows = []
    for offset in sorted({i & ~3 for i in changed}):
        require(8 <= offset <= len(a) - 8, "unclassified changed word")
        previous, current = [struct.unpack_from("<IIII", block, offset - 8) for block in (a, b)]
        ptr, size, old_line, column = previous
        new_line = current[2]
        begin = ptr - 0x08000000
        require(previous[:2] == current[:2] and previous[3] == current[3] and begin >= 0
                and a[begin:begin + size] == b[begin:begin + size]
                and a[begin:begin + size].replace(b"\\", b"/") == b"/sdk/kernel/src/scheduler.rs",
                "change is not in a scheduler source location")
        require(0 < old_line <= len(sources[0]) and 0 < new_line <= len(sources[1])
                and sources[0][old_line - 1] == sources[1][new_line - 1] and column > 0,
                "different source text at changed location")
        rows.append([hex(0x08000000 + offset), old_line, new_line, column])
    require(rows, "expected a distinct historical load image")
    return {"different_bytes": len(changed), "source_location_words": rows}


def compare(board, sources):
    before, after = [capture(board, suffix) for suffix in ("", "-delta")]
    first, last = before[1], after[1]
    for label in ("images", "dependencies", "toolchain"):
        require(first[label] == last[label], "unexplained component change " + label)
    require(first["inputs"]["project"] == last["inputs"]["project"], "changed project")
    for item in ("app_0/app.elf", "app_1/app.elf", "resolved.json", "proof.json", "Evidence.lean"):
        require(first["files"][item] == last["files"][item], "review " + item)
    a, b = [(row[0] / "firmware.bin").read_bytes() for row in (before, after)]
    result = differences(a, b, sources)
    result["identical_app_bins"] = first["images"]
    result["identical_files"] = {k: first["files"][k] for k in (
        "app_0/app.elf", "app_1/app.elf", "resolved.json", "proof.json", "toolchain.json")}
    result["revisions"] = []
    for index, (_, data, path) in enumerate((before, after)):
        require(data["inputs"]["sdk"][FILE] == sha(("\n".join(sources[index]) + "\n").encode()),
                "wrong scheduler revision")
        result["revisions"].append({
            "source": REVISIONS[index], "inputs": fingerprints([path]), "kernel": data["kernel"],
            "commands": data["command_digest"], "bin": data["files"]["firmware.bin"],
            "elf": data["files"]["firmware.elf"],
        })
    require(first["kernel"] != last["kernel"], "changed load must trigger integration review")
    print("PASS", board, len(result["source_location_words"]), "location words,",
          result["different_bytes"], "bytes, two independent application image pairs unchanged")
    return result


def main(check):
    source = [run("git", "show", rev + ":" + FILE).splitlines() for rev in REVISIONS]
    results = {board: compare(board, source) for board in ("f407ve", "g474rc", "h743zi")}
    save("delta.json", {
        "scope": "Historical load comparison with both HIL runs. No binary semantics or timing proof.",
        "scheduler": FILE, "columns": ["flash_address", "old_line", "new_line", "column"],
        "observations": results, "automatic_credit": False,
        "tool": fingerprints(["tests/assurance/delta.py"]),
    }, check)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    main(parser.parse_args().check)

"""Check three local lab specimens or prepare a private workspace for offline review.

The public source tree contains only the digest table. No Git write,
network operation, CLI build or device interaction is performed here.
"""
import argparse
from io import BytesIO
import json
import subprocess
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

import binary
from common import ROOT, LOCAL, RESULTS, fingerprints, require, run, save, sha

BOARDS = ("f407ve","g474rc","h743zi")
NAMES = ("worker","supervisor")


def recipe(target, review):
    require(target["status"] == review["status"] == "PROTECTED_DEV_UNVERIFIED"
            and not target["simulation"] and target["same_as_observed_elf"] is True
            and review["approved"] is False and not review["automatic_credit"]
            and target["elf"] == review["firmware_elf"] and target["commands"] == review["commands"]
            and target["toolchain"] == review["toolchain"], "specimen identity")
    expected = {"firmware.elf":target["elf"],"firmware.bin":target["bin"],
                "commands.json":target["commands"],"toolchain.json":target["toolchain"],
                "resolved.json":review["project"],"proof.json":target["proof_sha256"],
                "Evidence.lean":review["model"]}
    for i,name in enumerate(NAMES):
        item = review["apps"][name]
        require(item["bin"] == target["applications"][name], "app identity")
        for ext in ("bin","elf"):
            expected[f"app_{i}/app.{ext}"] = item[ext]
    return expected


def inspect(raw, target, review):
    expected = recipe(target,review)
    require(raw.keys() == expected.keys() | {"image.json"} and
            all(sha(raw[k]) == v for k,v in expected.items()), "specimen file mismatch")
    image = json.loads(raw["image.json"])
    require(not image["verified_protected"] and not image["simulation"]
            and image["outcome"] == "IMAGE_CONSISTENT" and image["flash"]["base"] == 0x08000000
            and image["configuration_sha256"] == target["configuration"]
            and image["elf_sha256"] == target["elf"] and image["bin_sha256"] == target["bin"],
            "wrong image metadata")
    for i,(name,app) in enumerate(zip(NAMES,image["applications"],strict=True)):
        ref = review["apps"][name]
        region = ref["partition"]
        require(app["name"] == name == region["app"] and app["partition"] == region
                and app["elf_sha256"] == ref["elf"] and app["bin_sha256"] == ref["bin"], "wrong partition")
        offset = region["flash"] - image["flash"]["base"]
        blob = raw[f"app_{i}/app.bin"]
        require(offset >= 0 and 0 < len(blob) <= region["flash_bytes"]
                and blob == raw["firmware.bin"][offset:offset+len(blob)], "application load mismatch")
    return {k:sha(v) for k,v in raw.items()}


def replay(table, targets, admissions):
    require(table["private_review_only"] is True and table["approved"] is False and
            table["negative_controls"] == 9 and set(table["fixtures"]) == set(BOARDS), "review scope")
    for board,row in table["fixtures"].items():
        expected = recipe(targets["fixtures"][board][0],admissions["fixtures"][board])
        require(len(row) == 12 and row.keys() == expected.keys() | {"image.json"}
                and all(row[k] == v for k,v in expected.items()) and len(row["image.json"]) == 64,
                "different specimen recipe")


def package(blobs):
    require(not run("git","status","--porcelain").strip(), "pack only after a clean checkpoint")
    source = run("git","rev-parse","HEAD").strip()
    prefix = f"SSRTOS-local-review-{source[:7]}"
    destination = LOCAL / (prefix+".zip")
    data = BytesIO(subprocess.check_output(["git","archive","--format=zip","--prefix="+prefix+"/",source],
                                          cwd=ROOT))
    with ZipFile(data,"a") as z:
        require(z.comment.decode() == source, "archive revision")
        for relative,payload in sorted(blobs.items()):
            member = ZipInfo(prefix+"/"+relative)
            member.compress_type = ZIP_DEFLATED
            z.writestr(member,payload)
    with ZipFile(data) as z:
        require(z.testzip() is None and len(set(z.namelist())) == len(z.namelist()), "damaged archive")
        require(all(z.read(prefix+"/"+k)==v for k,v in blobs.items()), "archived bytes")
        require(z.read(prefix+"/tests/assurance/results/index.json") == (RESULTS/"index.json").read_bytes(),
                "uncommitted evidence")
    archive = data.getvalue()
    digest = sha(archive)
    outputs = [(destination,archive),(destination.with_suffix(".zip.sha256"),
                                    (digest+"  "+destination.name+"\n").encode())]
    for file,payload in outputs:
        require(not file.is_symlink() and (not file.exists() or file.read_bytes() == payload),
                "will not overwrite an existing artifact")
    for file,payload in outputs:
        if not file.exists():
            with file.open("xb") as stream:
                stream.write(payload)
    print("LOCAL ONLY",destination.relative_to(ROOT),digest)


def main(args):
    targets,admissions = [json.loads((RESULTS/(k+".json")).read_bytes()) for k in ("targets","admission")]
    fixtures,blobs = {},{}
    for board in BOARDS:
        t,a = targets["fixtures"][board][0],admissions["fixtures"][board]
        folder = LOCAL/f"targets/{board}-lifecycle/.ss/protected-dev"
        raw = {}
        for name in sorted(recipe(t,a).keys() | {"image.json"}):
            path = folder/name
            require(path.resolve(strict=True) == path.absolute(), "linked specimen")
            raw[name] = path.read_bytes()
            blobs[path.relative_to(ROOT).as_posix()] = raw[name]
        fixtures[board] = inspect(raw,t,a)
        binary.denied(inspect,raw | {"app_0/app.elf":raw["app_1/app.elf"]},t,a)
        binary.denied(inspect,raw | {"firmware.bin":raw["firmware.bin"][:-1]},t,a)
        wrong = json.loads(raw["image.json"])
        wrong["applications"][0]["partition"]["flash"] += 32
        binary.denied(inspect,raw | {"image.json":json.dumps(wrong).encode()},t,a)
    files = [__file__,RESULTS/"targets.json",RESULTS/"admission.json","tests/assurance/binary.py"]
    table = dict(private_review_only=True,approved=False,negative_controls=9,
                 inputs=fingerprints(files),fixtures=fixtures)
    replay(table,targets,admissions)
    save("specimens.json",table,not args.write)
    print("PASS 3 hardware-bound images, 6 app copies, 36 file digests, 9 negative controls")
    if args.pack:
        import check
        check.main(argparse.Namespace(history=True,write=False))
        package(blobs)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write",action="store_true",help="record new digests after review")
    mode.add_argument("--check",action="store_true",help="default read-only local comparison")
    mode.add_argument("--pack",action="store_true",help="local review ZIP with sources and private binaries")
    main(parser.parse_args())

"""F4-A only, after both CAN monitors have completed. No writes to the card or external Flash."""
import argparse
from pathlib import Path

import alpha_support as c
from alpha_support import require
import adc_contrast
import bench_sites as sites
import endpoints
import field30
import four_results as four
import lab_cards
import lab_vcp

BOARD = "F4-A"
CASES = ("tf_f4", "vcp")
SAVED = c.RECORDS / "rerun-a.json"


def plan(root, key, known):
    dest = root / key
    current = known["current"][key]
    require(current == endpoints.inspect(dest), "untested project or build")
    if key == "tf_f4":
        ctx = lab_cards.context(dest, "f407ve", "Standard")
        _, cfg = c.config(dest)
        grants = cfg["apps"][0]["permissions"]
        require(len(grants) == 1 and grants[0]["rights"] == ["read"]
                and grants[0]["device"] == "SDIO" and grants[0]["first"] == grants[0]["last"] == 0,
                "only the first block may be read")
    else:
        require(key == "vcp", "unexpected endpoint")
        ctx, _ = adc_contrast.plan(dest)
    require(ctx["code"] == current["elf"] and ctx["config"] == current["config"] and
            ctx["model"] == "STM32F407VET6" and ctx["board"] == "f407ve", "image mismatch")
    return ctx


def validate(key, row, images):
    p, r = row["program"], row["sample"]
    want = images["current"][key]
    require(p.get("elf") == want["elf"] and p["verified"] is True and p["artifact"] == "PASS"
            and p.get("rdp") == "aa"
            and p["write_protection"] is False and p["model"] == "STM32F407VET6"
            and p["mode"] == want["mode"]
            and p["config"] == want["config"] and p["lean_theorems"] == want["lean"]
            and p["status"] == want["mode"].upper(), "not the reevaluated firmware")
    end = 0x08000000
    require(p["segments"] and p["segments"][0][0] == hex(end), "no initial vector")
    for base, size in p["segments"]:
        at = int(base, 16)
        require(end <= at < at+size <= 0x08020000, "not a bench segment")
        end = at+size
    if key == "tf_f4":
        w = four.sample(row, BOARD, "Standard")
        require(lab_cards.verify(row, "Standard", field30.reference()[BOARD]) == "PASS", "different sector")
        return dict(reads=w[3], size=w[4], ticks=(w[9] - w[8]) % 2**32)
    require(key == "vcp" and all(r[k] == p[k] for k in ("board", "model", "elf", "cpuid", "idcode"))
            and r["matched_elf"] is True and r["matching_halted_copies"] == 2
            and r["cfsr"] == 0 and r["vtor"] == "0x8000000"
            and c.replay.utc(p["observed_utc"]) <= c.replay.utc(r["observed_utc"]), "invalid witness")
    return dict(lab_vcp.verify(row))


def check(data):
    known = endpoints.load()
    require(data["schema"] == "ssrtos-physical-followup-1" and data["comparison"] == endpoints.PIN
            and data["site"] == BOARD and data["runs"].keys() == set(CASES), "missing physical evidence")
    stats = {k: validate(k, data["runs"][k], known) for k in CASES}
    adc_contrast.review(data["contrast"], data["runs"]["vcp"], known["current"]["vcp"]["elf"])
    return stats


def collect(directory):
    sd = c.read(directory / "tf_f4" / BOARD / "observed.json")
    vcp = c.read(directory / "vcp" / "observation.json")
    contrast = c.read(directory / "contrast" / "contrast.json")
    data = dict(schema="ssrtos-physical-followup-1", site=BOARD, comparison=endpoints.PIN,
                runs=dict(tf_f4=sd, vcp=vcp), contrast=contrast)
    check(data)
    return data


def execute(root, key, known, targets, output):
    ctx = plan(root, key, known)
    dest = output / key
    mapping = sites.validate(c.read(targets))
    bound = sites.bind(ctx, BOARD, mapping[BOARD])
    require(not dest.exists(), "new output required")
    output.mkdir(exist_ok=True, parents=True)
    if key == "tf_f4":
        lab_cards.capture(bound, dest, "Standard")
        record = c.read(dest / BOARD / "observed.json")
    else:
        lab_vcp.execute(ctx["project"], mapping, dest)
        record = c.read(dest / "observation.json")
    print(key, validate(key, record, known))


def controls(known):
    count = 0
    expired = dict(tf_f4=c.read(four.SAVED)["card_std"][BOARD], vcp=c.read(field30.SAVED)["records"]["vcp"])
    for key in CASES:
        try:
            validate(key, expired[key], known)
        except ValueError:
            count += 1
        else:
            raise ValueError("accepted superseded run")
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--root", type=Path)
    parser.add_argument("--targets", type=Path)
    parser.add_argument("--output", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--program-and-run", choices=CASES)
    mode.add_argument("--collect", type=Path)
    mode.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    images = endpoints.load()
    print("PASS", controls(images), "prior runs rejected", flush=True)
    if args.program_and_run:
        require(args.targets and args.output and args.root, "explicit experiment inputs required")
        execute(args.root.resolve(), args.program_and_run, images, args.targets, args.output)
    elif args.collect:
        require(args.output and not args.root and not args.targets, "use a fresh staging file")
        c.write_new(args.output, collect(args.collect))
    else:
        require(not args.targets and not args.output, "explicit physical step required")
        if args.root:
            for name in CASES:
                print("Offline", name, plan(args.root.resolve(), name, images)["code"][:12], flush=True)
        if args.replay:
            print("PASS", check(c.read(SAVED)))

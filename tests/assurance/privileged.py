"""Direct cross-symbol references in the three tested ARM lifecycle images.

This is a review inventory, not an executable control-flow model. It joins
all branches in a symbol, keeps indirect sites unresolved and assumes no
timing, exception return or asynchronous interrupt semantics.
"""
import argparse
from collections import Counter, defaultdict, deque
import csv
from copy import deepcopy
import io
import json
import re

import binary
from common import LOCAL, RESULTS, fingerprints, require, run, save, sha

CSV = RESULTS / "privileged.csv"
FIELDS = ("board", "address", "limit", "symbol", "other_names", "calls", "jumps", "falls",
          "nonforward", "computed", "events")
BRANCH = re.compile(r"(?:bl|cbn?z|b(?:eq|ne|cs|cc|mi|pl|vs|vc|hi|ls|ge|lt|gt|le)?(?:[.]n|[.]w)?)")
FAULTS = {"BusFault_Handler", "HardFault_Handler", "MemManage_Handler", "NMI_Handler",
          "UsageFault_Handler", "DebugMon_Handler"}
FALLS = {"BusFault_Handler":"fault_entry", "PendSV_Handler":"restore"}
EVENTS = {"cpsid i":"mask", "cpsie i":"enable", "wfi":"wait", "svc 0":"svc",
          "udf #0":"udf", "udf #254":"udf"}
WIDTH = {"f407ve":414, "g474rc":414, "h743zi":420}


def code_symbols(path, start, end):
    aliases = defaultdict(list)
    text = run("arm-none-eabi-nm", "-S", "-n", path)
    for addr, name in re.findall(r"^([0-9a-f]+) (?:[0-9a-f]+ )?[TtWw] (\S+)$", text, re.M):
        at = int(addr,16)
        if start <= at < end:
            require(re.fullmatch(r"[\w.$]+",name), "unsupported symbol spelling")
            aliases[at].append(name)
    return aliases


def record_site(name, at, body, row, locations, entries):
    op = body.split()[0]
    if BRANCH.fullmatch(op):
        target = re.fullmatch(r"\S+ (?:r\d+, )?([0-9a-f]+) <[^>]+>", body)
        require(target, "unexpected direct transfer")
        dest = int(target[1],16)
        require(dest in locations, "target not on a decoded instruction in privileged text")
        if op == "bl" or locations[dest] != name:
            require(dest in entries, "direct transfer into another symbol's interior")
            row["calls" if op == "bl" else "jumps"].append((at,dest))
        elif dest <= at:
            row["nonforward"].append((at,dest))
    elif body in EVENTS:
        row["events"].append((at,EVENTS[body]))
    elif re.fullmatch(r"(?:blx|bx) r[0-9]+|tbb \[pc, r[0-9]+\]", body):
        row["computed"].append((at,op))
    elif body == "bx lr" or re.fullmatch(r"(?:pop|popcc) \{[^}]+pc\}",body):
        return
    else:
        # Explicitly stop on other register transfers, on a new mask
        # operation, or on a new branch spelling in these fixtures.
        require(not body.startswith(("bx","blx","tbb","tbh","cps","svc","udf","wfi","wfe","cb"))
                and not re.match(r"msr (PRIMASK|BASEPRI|FAULTMASK)", body, re.I) and "<" not in body
                and not re.match(r"\S+ pc[, ]", body) and "pc}" not in body, "unclassified operation")


def extract(board, path, expected):
    fw = binary.elf_data(path,expected["elf"])
    base, flags, payload = fw["sections"][".text"]
    end = fw["symbols"]["fp_zero"]
    require(flags == 6 and sha(payload) == expected["text"] and base == fw["symbols"]["Reset_Handler"]
            and base < end < base+len(payload), "unexpected text span")
    asm = binary.disassembly(path)
    raw = path.with_suffix(".bin").read_bytes()
    require(raw[base-0x08000000:base-0x08000000+len(payload)] == payload, "BIN versus ELF")
    require(all(expected[k] == v for k,v in binary.inspect(asm, raw, fw).items()), "assembly baseline")
    # fp_zero and following constants share .text with code in these images.
    # A new symbol or a changed linker layout needs explicit review.
    require(list(asm)[-1] == "fp_zero", "unexpected symbol after data boundary")
    asm.pop("fp_zero")
    names = code_symbols(path,base,end)
    entries = {s[0][0]:k for k,s in asm.items()}
    require(len(entries) == len(asm) and entries.keys() == names.keys(), "nm/objdump disagreement")
    locations = {}
    for k,lines in asm.items():
        for a,v in lines:
            require(base <= a < end and a not in locations, "unexpected symbol range")
            if not v.startswith("."):
                locations[a] = k
    rows = []
    starts = sorted(entries)
    limits = dict(zip(starts,starts[1:]+[end],strict=True))
    for k,lines in asm.items():
        start = lines[0][0]
        aliases = set(names[start])
        if k not in aliases:
            prefix = {"activate":"_ZN7runtime3mpu8activate17h","fatal":"_ZN7runtime5fatal17h"}.get(k)
            require(prefix and len(aliases) == 1 and next(iter(aliases)).startswith(prefix), "mangled label")
        sites = {key:[] for key in FIELDS[5:]}
        for a,v in lines:
            if a in locations:
                record_site(k,a,v,sites,locations,entries)
        if k in FALLS:
            # These assembly labels continue into the following block.
            last, insn = lines[-1]
            require(entries.get(last+4) == FALLS[k] and
                    ((k == "BusFault_Handler" and insn == "mrs r2, IPSR") or
                     (k == "PendSV_Handler" and insn.endswith("<ss_arch_switch>"))), "fallthrough")
            sites["falls"].append((last,last+4))
        encoded = [" ".join(f"{a:08x}:"+ (f"{b:08x}" if isinstance(b,int) else b)
                            for a,b in sites[key]) for key in FIELDS[5:]]
        rows.append([board,f"{start:08x}",f"{limits[start]:08x}",k," ".join(sorted(aliases-{k})),*encoded])
    return rows


def references(field):
    for item in field.split():
        a,b = item.split(":")
        require(re.fullmatch("[0-9a-f]{8}",a) and b, "reference format")
        yield int(a,16), b


def walk(edges, start):
    paths = {start:[start]}
    queue = deque([start])
    while queue:
        here = queue.popleft()
        for target in sorted(edges[here]):
            if target not in paths:
                paths[target] = [*paths[here],target]
                queue.append(target)
    return paths

def examine(board, rows, expected):
    addresses = [int(r["address"],16) for r in rows]
    names = {a:r["symbol"] for a,r in zip(addresses,rows,strict=True)}
    require(addresses == sorted(set(addresses)) and len(set(names.values())) == len(rows) == WIDTH[board],
            "symbol set size/order")
    require(" ".join(names.values()).split() == list(names.values()), "ambiguous symbol")
    limits = [int(r["limit"],16) for r in rows]
    require(limits[:-1] == addresses[1:] and addresses[0] == expected["mask_sites"]["Reset_Handler"]
            and addresses[-1] < limits[-1] <= min(p[0] for p in expected["application_ranges"].values())
            and all(a % 2 == 0 for a in addresses + limits), "inconsistent text boundaries")
    require(names[addresses[-1]].startswith("_ZN17compiler_builtins3mem6memcpy"), "final symbol")
    edges = {k:set() for k in names.values()}
    events, indirect = defaultdict(dict), defaultdict(list)
    jumps, falls, calls = defaultdict(list), {}, defaultdict(list)
    local_back = Counter()
    for row,lo,hi in zip(rows,addresses,limits,strict=True):
        k = names[lo]
        if k == "BusFault_Handler":
            require({k,*row["other_names"].split()} == FAULTS, "shared fault symbols")
        for typ in FIELDS[5:]:
            for site,token in references(row[typ]):
                require(lo <= site < hi and not site % 2, "site outside symbol")
                if typ == "computed":
                    require(token in ("blx","bx","tbb"), "unclassified indirect transfer")
                    indirect[k].append((site,token))
                elif typ == "events":
                    require(token in EVENTS.values() and k not in events[token], "duplicate event")
                    events[token][k] = site
                elif typ == "nonforward":
                    require(lo <= int(token,16) <= site, "nonforward edge outside symbol")
                    local_back[k] += 1
                else:
                    dest = int(token,16)
                    require(dest in names, "unbound direct target")
                    target = names[dest]
                    edges[k].add(target)
                    if typ == "falls":
                        require(site+4 == dest == hi and k not in falls, "bad fallthrough")
                        falls[k] = target
                    elif typ == "jumps":
                        jumps[k].append(target)
                    else:
                        calls[k].append(target)
    require(falls == FALLS and jumps["SVC_Handler"] == ["restore","restore"]
            and jumps["PendSV_Handler"] == ["bad_stack"] and jumps["bad_stack"] == ["fault_entry"]
            and jumps["fault_entry"] == ["restore"], "missing exception hand-off")
    for name,links in expected["selected_calls"].items():
        require(calls[name] == links, "wrong handler references")
    require("fatal" in calls["ss_platform_irq"] and calls["Reset_Handler"] == ["ss_arch_init"]
            and events["mask"] == expected["mask_sites"]
            and events["enable"] == expected["unmask_sites"] and set(events["wait"]) == {"fatal","ss_arch_idle"}
            and events["mask"]["fatal"] < events["wait"]["fatal"] and local_back["fatal"] > 0,
            "mask/wait inventory")
    for k in binary.MASKS - {"fatal"}:
        require(names[events["mask"][k]] == k, "unexpected instruction before mask")
    kinds = Counter(item for site_list in indirect.values() for _,item in site_list)
    require(kinds == {"blx":14,"bx":4,"tbb":8}, "indirect inventory")
    covered, paths = set(), {}
    for k in sorted(binary.MASKS - {"fatal"}):
        found = walk(edges,k)
        require("fatal" in found, "missing fatal reference chain")
        paths[k] = dict(labels=len(found), fatal_example=found["fatal"],
                        enable_labels=sorted(binary.UNMASKS.intersection(found)),
                        indirect_counts=dict(Counter(t for s in found for _,t in indirect.get(s,[]))),
                        local_nonforward_sites=sum(local_back[s] for s in found))
        covered.update(found)
    require(len(covered) == WIDTH[board]-14 and "ss_arch_idle" not in covered, "review set drift")
    return dict(elf=expected["elf"], text=expected["text"], labels=len(names),
                code_range=[addresses[0],limits[-1]],
                direct_call_sites=sum(map(len,calls.values())), cross_symbol_branches=sum(map(len,jumps.values())),
                fallthrough=falls, indirect_counts=dict(kinds), from_mask_entries=len(covered), roots=paths,
                outside_direct_search=sorted(set(edges)-covered))


def controls(board, rows, expected):
    def change(k, field, replacement):
        copy = deepcopy(rows)
        row = next(r for r in copy if r["symbol"] == k)
        require(row[field] != replacement, "empty negative test")
        row[field] = replacement
        binary.denied(examine,board,copy,expected)
    change("Reset_Handler","limit","08000000")
    change("ss_arch_idle","events","")
    change("BusFault_Handler","other_names","")
    change("BusFault_Handler","falls","")
    change("PendSV_Handler","calls","")
    change("SVC_Handler","jumps","")
    change("fatal","events","")
    change("restore","events","")
    change(next(r["symbol"] for r in rows if r["computed"]),"computed","")
    change("Reset_Handler","calls",f"{expected['mask_sites']['Reset_Handler']+2:08x}:0801e120")
    return 10


def aggregate(payload, expected):
    reader = csv.DictReader(io.StringIO(payload.decode("utf-8")))
    require(tuple(reader.fieldnames) == FIELDS, "inventory header")
    data = defaultdict(list)
    for r in reader:
        require(r.keys() == set(FIELDS) and all(isinstance(v,str) for v in r.values()), "malformed record")
        data[r["board"]].append(r)
    require(data.keys() == expected.keys() == WIDTH.keys(), "unknown board set")
    return {board:examine(board,rows,expected[board]) for board,rows in data.items()},data


def runtime_profile(folder, target):
    raw = (folder/"commands.json").read_bytes()
    commands = json.loads(raw)
    selected = [c for c in commands if c[0] == "rustc" and "ss_mpu" in c]
    require(sha(raw) == target["commands"] and len(selected) == 1, "unbound runtime invocation")
    argv, = selected
    flags = [argv[i+1] for i,x in enumerate(argv) if x == "--cfg"]
    require("ss_dma" not in raw.decode("utf-8") and {"ss_mpu","ss_time","ss_lifecycle"} <= set(flags),
            "different IRQ or lifecycle profile")
    return dict(commands=target["commands"],cfg=flags)


def replay(record, evidence):
    require(record["inventory_sha256"] == sha(CSV.read_bytes()) and record["complete_reachability"] is False
            and record["maximum_nonpreemptible"] is None and record["safe_shutdown_time"] is None
            and record["controls"] == 30, "unjustified review claim")
    targets = json.loads((RESULTS/"targets.json").read_bytes())["fixtures"]
    require(record["profiles"].keys() == WIDTH.keys(), "profile set changed")
    for b,profile in record["profiles"].items():
        require(targets[b][0]["elf"] == evidence["fixtures"][b]["elf"]
                and targets[b][0]["commands"] == profile["commands"]
                and "ss_dma" not in profile["cfg"] and "ss_lifecycle" in profile["cfg"], "profile mismatch")
    observed,_ = aggregate(CSV.read_bytes(),evidence["fixtures"])
    require(observed == record["fixtures"], "direct references do not match summary")


def main(check):
    base = json.loads((RESULTS/"binary.json").read_bytes())["fixtures"]
    output = io.StringIO()
    writer = csv.writer(output,lineterminator="\n")
    writer.writerow(FIELDS)
    targets = json.loads((RESULTS/"targets.json").read_bytes())["fixtures"]
    profiles = {}
    for board in WIDTH:
        elf = LOCAL/f"targets/{board}-lifecycle/.ss/protected-dev/firmware.elf"
        profiles[board] = runtime_profile(elf.parent,targets[board][0])
        writer.writerows(extract(board,elf,base[board]))
    payload = output.getvalue().encode("utf-8")
    report,data = aggregate(payload,base)
    n = sum(controls(b,rows,base[b]) for b,rows in data.items())
    if check:
        require(CSV.read_bytes() == payload, "symbol inventory drift")
    else:
        CSV.write_bytes(payload)
    files = [__file__, RESULTS/"binary.json", RESULTS/"targets.json", CSV, "tests/assurance/binary.py",
             "arch/arm/entry.S", "arch/arm/runtime.rs", "arch/arm/mpu.rs"]
    record = dict(scope="Lifecycle only. Direct symbol references, no feasibility or time bound.",
                  fixtures=report, profiles=profiles, inputs=fingerprints(files), inventory_sha256=sha(payload),
                  controls=n, complete_reachability=False, maximum_nonpreemptible=None,
                  safe_shutdown_time=None, nm=run("arm-none-eabi-nm","--version").splitlines()[0],
                  objdump=run("arm-none-eabi-objdump","--version").splitlines()[0])
    replay(record,{"fixtures":base})
    save("privileged.json",record,check)
    for b,r in report.items():
        print(f"PASS {b}: {r['labels']} labels, {r['direct_call_sites']} BL, "
              f"{r['from_mask_entries']} from six entries, {sum(r['indirect_counts'].values())} indirect")
    print(f"PASS {n} negative controls, no timing or exhaustive reachability claim")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check",action="store_true")
    main(cli.parse_args().check)

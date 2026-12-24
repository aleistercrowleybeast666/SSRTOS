"""Review GPIOv2 signal alternatives shared by compatible adapters.

Run with --local and optionally --suggest NEW.toml. This does not edit the
maintained input or Rust driver. Only export facts for implemented roles.
"""
from collections import defaultdict
from pathlib import Path
import argparse
import json
import re
import tomllib

import cube
import inventory
import silicon
from inventory import checked_file, digest, require

CONFIG=silicon.ROOT/"platform/stm32/alternates.toml"
PAD=r"P[A-K](?:[0-9]|1[0-5])"


def roles(adapter,name):
    """A matching AF number never confers a protocol or mode by itself."""
    kind=silicon.GROUPS[re.sub(r"\d+$","",name)]
    if kind=="uart":
        return {"TX","RX"} if adapter=="f407" and name.startswith("UART") else {"TX","RX","RTS","CTS"}
    if kind=="timer":
        last=4 if adapter=="g474" else 3
        extra=last if name in ("TIM1","TIM8","TIM20") else int(name in ("TIM15","TIM16","TIM17"))
        return {"CH"+str(n) for n in range(1,5)}|{"CH"+str(n+1)+"N" for n in range(extra)}
    return {"spi":{"NSS","SCK","MISO","MOSI"},"can":{"TX","RX"},"i2c":{"SCL","SDA"}}.get(kind,set())


def matches(adapter,labels,sig,af):
    def has(signal):
        return any(d["signal"]==signal and af in d["af"] for d in labels)
    return has(sig) and (not sig.endswith("_RTS") or adapter=="f407" or has(sig[:-3]+"DE"))


def records(routes):
    """Reject bad tokens, role collisions and attempts to replace a primary choice."""
    import pads
    base={(key,name):primary for key,name,primary in routes}
    used={}
    for group,items in tomllib.loads(checked_file(CONFIG).decode("utf8")).items():
        require(group in pads.CATALOG_PARTS and group!="f103","unknown GPIOv2 group "+group)
        adapter=pads.adapter(group)
        for name,tokens in items.items():
            primary=base.get((group,name),base.get((adapter,name)))
            require(primary is not None and isinstance(tokens,list) and tokens,"unreviewed route "+name)
            entries=[]
            for token in tokens:
                m=re.fullmatch(f"({PAD})[.](1[0-5]|[0-9]):([A-Z0-9]+)",token)
                require(m is not None,"invalid AF option "+token)
                pin,af,role=m.groups()
                require(role in roles(adapter,name),"unsupported signal "+token)
                signal=name+"_"+("CS" if role=="NSS" else role)
                require(pin not in primary or primary[pin][0]!=signal,"overrides primary "+token)
                used_by=used.setdefault((name,pin,signal),set())
                require(group not in used_by and adapter not in used_by and
                        (adapter!=group or not any(pads.adapter(g)==adapter for g in used_by)),
                        "more than one AF for a pin and signal in "+group+" "+token)
                used_by.add(group)
                entries.append((pin,signal,int(af)))
            yield group,name,entries


def candidates(rows,db,primary):
    import pads
    import variants
    known={(d,n):{(pin,pads.reference_signal(d,s),int(a)) for pin,(s,a) in opts.items()}
           for d,n,opts in primary}
    allowed={k:roles(pads.adapter(k[0]),k[1]) for k in known}
    products=inventory.products(db)
    found=defaultdict(set)
    cache={}
    for row in rows:
        driver=row["driver"]
        if driver=="f103":
            continue # AFIO remap is a shared control, not an AFR selection.
        part=row["mcu"]
        xml=inventory.lookup(products,part)["group"]
        if xml not in cache:
            cache[xml]=cube.details(db,part)
        for pad,labels in cache[xml]["pads"].items():
            if not re.fullmatch(PAD,pad) or not variants.admitted(row["gpio"],pad):
                continue
            for entry in labels:
                sig=entry["signal"]
                name,_,role=sig.partition("_")
                key=row["family"] if name in row["extra"] else driver
                if name in row["omit"] or role not in allowed.get((key,name),()):
                    continue
                for af in entry["af"]:
                    if (pad,sig,af) in known[key,name] or not matches(driver,labels,sig,af):
                        continue
                    found[key,name,pad,role,af].add(part)
    out=defaultdict(lambda:defaultdict(list))
    withheld=[]
    for (key,name,pad,role,af),accepted in sorted(found.items()):
        # A single reference package is insufficient. A new cross-series AF
        # must be present on every admitted package exposing both endpoints.
        applicable=[row for row in rows if (row["family"] if name in row["extra"] else row["driver"])==key
                    and name not in row["omit"] and variants.admitted(row["gpio"],pad)]
        groups=defaultdict(set)
        for row in applicable:
            groups[row["clock"] or row["driver"]].add(row["mcu"])
        if accepted=={r["mcu"] for r in applicable}:
            groups={key:accepted}
        for group,parts in groups.items():
            if not accepted&parts:
                continue
            if group not in pads.CATALOG_PARTS or not parts<=accepted or group==key and len(groups)>1:
                withheld.append([group,name,pad,role,af])
                continue
            out[group][name].append(f"{pad}.{af}:{role}")
    return out,withheld


def render(grouped):
    result=["# Additional GPIOv2 choices. Each token means pad.AF:signal.",
            "# Recheck local candidates with tools/stm32/alternates.py before promotion.",
            "# The first admitted choice supplements, never replaces, a primary pad."]
    for group,items in sorted(grouped.items()):
        result+=["",f"[{group}]"]
        for name,tokens in sorted(items.items()):
            result.append(name+"="+json.dumps(sorted(tokens),separators=(",",":")))
    return "\n".join(result)+"\n"


def main():
    import pads
    import variants
    parser=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument("--local",type=Path,required=True)
    parser.add_argument("--suggest",type=Path)
    parser.add_argument("--record",type=Path)
    args=parser.parse_args()
    db=Path(json.loads(checked_file(args.local))["mx"])
    rows=list(variants.entries())
    primary=list(pads.records(silicon.load(),None))
    options,withheld=candidates(rows,db,primary)
    proposal=render(options)
    if args.suggest:
        with args.suggest.open("x",encoding="utf8",newline="\n") as f:
            f.write(proposal)
    available={(g,n,t) for g,ips in options.items() for n,tokens in ips.items() for t in tokens}
    checked=set()
    if CONFIG.exists():
        for group,name,choices in records(primary):
            for pin,signal,af in choices:
                role=pads.reference_signal(group,signal).split("_",1)[1]
                checked.add((group,name,f"{pin}.{af}:{role}"))
    require(not checked-available,"disagreement in reviewed alternatives "+str(sorted(checked-available)[:8]))
    fact={"db":inventory.database_version(db),"devices":len(rows),"reviewed":len(checked),
          "candidates":len(available),"unreviewed":len(available-checked),"withheld_partial":withheld,
          "proposal_sha256":digest(proposal.encode()),"primary_sha256":digest(checked_file(pads.CONFIG)),
          "scope":"Host AF availability only. No firmware behavior or board claim."}
    if CONFIG.exists():
        fact["reviewed_sha256"]=digest(checked_file(CONFIG))
    if args.record:
        with args.record.open("x",encoding="utf8",newline="\n") as f:
            json.dump(fact,f,sort_keys=True,indent=2)
            f.write("\n")
    print("PASS",len(checked),"reviewed,",len(available-checked),"pending,",len(withheld),"incomplete groups")


if __name__=="__main__":
    main()

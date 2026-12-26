"""Public projection. Read verified observations, never connect to probes or infer a bound."""
import csv
from io import StringIO
import re
import sys
import tomllib
from binding import HERE, ROOT, digest, load, require

sys.path.insert(0, str(ROOT / "tests/alpha"))
import alpha_support as c
import pll
import pll_reuse
import scope
import engineering as links

BOARDS = {"f407ve": "F407", "g474rc": "G474", "h743zi": "H743"}
METRICS = {
    "switch": ("上下文选择", "Context selection"),
    "mpu": ("MPU 更新", "MPU update"),
    "wake": ("通知唤醒", "Notification wake"),
    "restart": ("重启交接", "Restart handoff"),
    "budget_stop": ("预算耗尽后选出下一上下文", "Budget to next selection"),
    "systick_phase": ("SysTick 周期内相位", "SysTick phase"),
    "tick_body": ("节拍处理", "Tick handler body"),
    "thread_id": ("线程标识", "Thread ID"),
    "notify_send": ("通知发送", "Notify"),
    "semaphore_take": ("获取信号量", "Take semaphore"),
    "mutex_lock": ("互斥锁", "Lock mutex"),
    "queue_send": ("队列发送", "Queue send"),
    "state_write": ("单目标状态写入", "State write"),
    "fanout_write": ("多目标发布", "Fan-out write"),
}
INTERVALS = [
    "Rust context selection · DWT", "Timer compare to first IRQ count · TIM5",
    "Runtime interrupt masking sample · TIM5", "Notify to waiter return · SysTick",
    "Expiry to accounting marker · TIM5", "Window start to first dispatch charge · TIM5",
    "Fault to new generation pulse · ticks", "Minimum service charged under load · TIM5",
]


def measured():
    data = load(pll.RESULT)
    reuse = load(pll_reuse.DATA)
    pll_reuse.check(reuse)
    out = []
    for key in pll.CASES:
        row = data[key]
        hw, obs, src = row["rates"], row["observation"], row["source"]
        require(obs["summary"].keys() == METRICS.keys() and obs["result"] == "PASS", "SSC1 data set")
        physical = "STM32G474RET6" if key == "g474rc" else obs["model"]
        out.append(dict(sample_mcu=physical, id=key, board=BOARDS[key.split("-")[0]], model=obs["model"], elf=obs["elf"],
                        original=src["sdk"], captured=obs["observed_utc"], cache=key.endswith("-i"),
                        mhz=hw["cpu_hz"] // 1_000_000, rates=hw, flash=row["image"]["flash"], ram=row["image"]["ram"],
                        distinct=len({b["sha256"] for b in obs["boots"]}), values=obs["summary"]))
    return out


def followups():
    import after_night
    import followup
    import relay
    out = {}
    for kind, (_, name) in after_night.KINDS.items():
        record = load(c.RECORDS / (name+".json"))
        out[kind] = after_night.validate(kind, record, after_night.plan(kind))
    repeated = load(followup.SAVED)
    out["card"] = followup.check(repeated)["tf_f4"]
    out["relay"] = relay.validate(load(relay.RESULT), relay.load())
    out["adc"] = {}
    for field_name, key in (("vectors", "flash"), ("reference", "reference"), ("frozen", "copy")):
        counts = [group for batch in repeated["contrast"]["runs"]
                  for name, group in batch["summary"].items() if name.endswith("_"+field_name)]
        out["adc"][key] = {k:sum(e[k] for e in counts) for k in ("wrong", "words", "alias")}
    return out


def bench():
    import endpoints
    import field30
    import four_results
    transfer = endpoints.load()
    field = load(field30.SAVED)["records"]
    first = load(four_results.SAVED)["links"]
    for key in ("can_request", "can_reply", "tf_h7", "owner_c", "twins"):
        require(transfer["current"][key]["elf"] == field[key]["program"]["elf"], "field transfer " + key)
    w = {key: r["sample"]["words"] for key, r in field.items()}
    can, dual, tf = w["can_request"], w["twins"], w["tf_h7"]
    return dict(
        followup=followups(),
        serial={direction: first[pair][pair + "_receive"]["sample"]["words"][4]
                for direction, pair in (("to_b", "uart"), ("to_c", "back"))},
        can=dict(rounds=can[3], silent=can[6], accepted=can[7], received=can[8], blocked=can[9]),
        card=dict(reads=tf[3], size=tf[4], ticks=tf[9]-tf[8], requests=w["owner_c"][3],
                  audit=w["owner_c"][4]),
        dual=dict(rounds=dual[3], card=dual[4], nor=dual[5], busy=dual[6], stopped=dual[9],
                  generation=dual[11], isolated=dual[15], gap=dual[19], missed=dual[20]),
        adc=dict(vcp_round=field["vcp"]["vcp"][6], comparisons=w["vcp"][9],
                 online=len(field["vcp"]["sample"]["live"]), sdk=field["vcp"]["source"]["sdk"]))


def engineering():
    text = (ROOT / "docs/acceptance/ALPHA_TIMING.md").read_text("utf8")
    rows = []
    for line in text.splitlines():
        if not re.match(r"^\| [1-8]\. ", line):
            continue
        label, *cells = [s.strip() for s in line.strip("|").split("|")]
        require(len(cells) == 3 and label.startswith(f"{len(rows) + 1}. "), "timing row order")
        for cell in cells:
            require(re.fullmatch(r"[0-9]+ / [0-9]+\.\d+", cell), "missing measurement")
        rows.append(dict(title=[label[3:], INTERVALS[len(rows)]], values=cells))
    record = load(c.RECORDS / "timing.json")
    require(record["WCET"] is None and len(rows) == 8 and record["C03"] == record["C12"] == "UNKNOWN",
            "timing assumptions require review")
    require(digest(c.RECORDS / "timing.json") == "3f963055b87540ab7717d142edf22219dc80af8b74bd10bb532d1aced90132a3"
            and digest(ROOT / "docs/acceptance/ALPHA_TIMING.md") == "8bfd55d643e3a8dd6336f38b7b533c3356fe2e59c4075390c9e9d74cf3bfa31a",
            "review timing observations and intervals before replacing the original figures")
    for board in BOARDS:
        report = record["boards"][board]
        require(report["model"]["conditional_only"] and report["model"]["implementation_upper_bound"] is None
                and record["sdk"] == c.identity(c.lineage.campaign()), "unexpected interpretation of timing")
    return rows


def matrix(draft):
    title = [s.split(maxsplit=1) for s in (HERE / "requirements.en.txt").read_text("utf8").splitlines()]
    en = dict(title)
    old = scope.historical()
    rows = scope.catalogue(old)
    current = load(scope.CURRENT)
    results = scope.evaluate(rows, current, selected=set(rows) if draft else None)
    require(rows.keys() == en.keys() and len(en) == len(title), "translation coverage")
    if not draft:
        require(scope.OUTPUT.read_bytes() == scope.render(evaluated=results).encode(), "stale matrix")
        for r in current["checks"]:
            require(all(dict(results[k])[r["id"]] == r["status"] for k in r["claims"]), "stale " + r["id"])
    refs = {r["id"]: dict(path=r["record"], sha=r["sha256"], inputs=r["input_id"]) for r in current["checks"]}
    modes = {mode: scope.assess(mode, [], rows, results) for mode in ("Standard", "Protected")}
    # Cross references to actual test fixtures, not a new per-model verdict.
    fixtures = load(c.RECORDS / "rebuild31.json")["cases"]
    related = {}
    for claims, _, _, _, samples in links.GROUPS:
        targets = {name.split("-", 1)[0] for name in fixtures if name.split("-", 1)[1] in samples.split()}
        for claim in claims.split():
            related[claim] = targets
    related["B13h"] = set(load(c.RECORDS / "storage-boards.json"))
    related["A22c"] = related["A22a"] | related["A22b"]
    for claim, samples in links.supplements().items():
        # Include related target builds. Do not assert the presence of a peer.
        related[claim] = related[claim] | {name.split("-", 1)[0] for name in samples
                                           if name.split("-", 1)[0] in BOARDS}
    require(related.keys() == rows.keys() and related["B13h"] == BOARDS.keys(), "fixture map")
    entries = []
    for code, (label, parents) in sorted(rows.items()):
        section = "R" if code in scope.EXTENSIONS else code[0]
        entries.append(dict(id=code, section=section, title=[label, en[code]], status=scope.outcome(code, results),
                            modes=[m for m, v in modes.items() if code in v["criteria"]],
                            boards=sorted(BOARDS[key] for key in related[code]),
                            history=[dict(id=k, grade=old[k][1]) for k in parents],
                            evidence=results.get(code, [])))
    return entries, refs, {k: dict(status=v["result"], total=len(v["criteria"])) for k, v in modes.items()}


def overnight(draft, paths):
    """Expose only replayed, completed campaign records, never a live sample or probe ID."""
    import soak_results as soak
    if draft and not soak.ARCHIVE.exists():
        return None
    data = soak.check(load(soak.ARCHIVE))
    require(soak.REPORT.read_bytes() == soak.report(data).encode("utf8"), "stale four-board report")
    paths.extend([soak.REPORT, soak.ARCHIVE, soak.book.HISTORY, soak.soak.PILOT, c.RECORDS / "can-acquisition.json"])
    rows = []
    for name in soak.ORDER:
        r = data["cpu"][name]
        rows.append(dict(name=name, status=r["status"], elapsed=r["host_ms"], groups=r["group_count"],
                         usable=r["usable"], loops=r["delta"]["rounds"], restarts=r["delta"]["restarts"],
                         missed=r["missed"], start=r["start_boot"], end=r["final_boot"], elf=r["elf"]))
    return dict(sites=rows, can_complete=data["can_audit"]["complete"])


def project():
    model = tomllib.loads((ROOT / "examples/dual_storage/system.toml").read_text("utf8"))
    owners = {a["name"]: a for a in model["apps"]}
    settings = model["kernel"]
    windows = []
    for w in model["windows"]:
        app = owners[w["app"]]
        thread, = app["threads"]
        windows.append(dict(**w, budget=app["budget_ticks"], thread=thread["budget_ticks"], rt=app["rt_class"]))
    require(model["mode"] == "Protected" and settings["frame_ticks"] == 60 and settings["tick_hz"] == 500
            and [w["app"] for w in windows] == ["control", "card", "audit"], "diagram assumptions changed")
    return windows


def snapshot(meta, git, draft):
    if draft:
        import preview
        return preview.snapshot(meta, git, project())
    require(meta["firmware_sdk"] == c.identity(c.lineage.current()), "different active firmware SDK")
    rows, refs, modes = matrix(draft)
    paths = [pll.RESULT, pll_reuse.DATA, c.RECORDS / "timing.json", ROOT / "docs/acceptance/ALPHA_TIMING.md",
             scope.CURRENT, scope.OUTPUT, c.RECORDS / "rebuild31.json", c.RECORDS / "storage-boards.json",
             ROOT / "tests/acceptance/engineering.py", ROOT / "examples/dual_storage/system.toml"]
    paths.extend(c.RECORDS / (k + ".json") for k in (
        "installed", "mixed-pll", "edges", "media-builds", "pair-guard", "storage-files", "links",
        "four-fixtures", "field30", "endpoints", "supply", "adc-path", "rebuild", "templates33",
        "tf-owner", "adc-witness", "adc-idle", "nor-revoke", "sector7", "mixstore", "impact", "studio-storage",
        "media32", "withdraw", "withdraw-v2", "withdraw-incomplete", "withdraw-read", "mailboxes", "mailboxes-live",
        "relay-builds", "relay-failed", "relay-display", "relay-interrupted", "relay-builds-v2", "relay-live", "installed34", "rerun-a", "rebuild31", "retest31", "trace31"))
    night = overnight(draft, paths)
    inputs = {f.relative_to(ROOT).as_posix(): digest(f) for f in paths}
    if not draft:
        for ref in refs.values():
            require(inputs.setdefault(ref["path"], ref["sha"]) == ref["sha"], "mixed evidence revisions")
    return dict(tag=meta["tag"], git=git, firmware=meta["firmware_sdk"], draft=draft,
                profiles=measured(), labels=METRICS, timing=engineering(), criteria=rows, records=refs,
                modes=modes, windows=project(), bench=bench(), timing_sdk=c.lineage.CAMPAIGN,
                inputs=inputs, overnight=night)


def export(data):
    buf = StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    keys = ("mean", "p99", "p999", "maximum")
    fields = ["git", "firmware_sdk"] if data["draft"] else []
    source = [data["history"]["git"], data["history"]["firmware"]] if fields else []
    writer.writerow(["tag", "mcu", "sample_mcu", "mode", "mhz", "icache", "dcache", "metric", "samples", "unit", *keys, "elf_sha256", *fields])
    for case in data["profiles"]:
        for code, measurements in case["values"].items():
            for unit in ("cycles", "us"):
                writer.writerow([data["tag"], case["model"], case["sample_mcu"], "Standard", case["mhz"], int(case["cache"]), 0, code,
                                 measurements["count"], unit, *[measurements[unit][k] for k in keys], case["elf"], *source])
    performance = buf.getvalue()
    buf.seek(0)
    buf.truncate()
    writer.writerow(["tag", "criterion", "section", "status", "zh", "en", "related_boards", "history", "evidence", *fields])
    for row in data["criteria"]:
        writer.writerow([data["tag"], row["id"], row["section"], row["status"], *row["title"], " ".join(row["boards"]),
                         " ".join(t["id"] for t in row["history"]), " ".join(e[0] for e in row["evidence"]), *source])
    return {"performance.csv": performance, "verification.csv": buf.getvalue()}

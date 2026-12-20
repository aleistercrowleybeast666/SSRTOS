"""Produce a single offline view of the same rows used in the Markdown reports."""
import json
from pathlib import Path
import re

from boards_report import BOARDS, SCENARIOS, SHORT, count_sample
from replay import require

TEMPLATE = Path(__file__).with_name("report.html.in")


def link_data(values):
    items = []
    cases = []
    for link in values:
        if link.startswith("实板 "):
            cases.extend(re.findall(chr(96) + "([a-z0-9_]+)" + chr(96), link))
            require(cases and all(c in SCENARIOS for c in cases), "unknown source case")
        else:
            match = re.fullmatch(r"\[([^]]+)\]\(([A-Za-z0-9_.#/-]+)\)", link)
            require(match and not match[2].startswith(("/", "#")), "review report link " + link)
            items.append([match[1], match[2]])
    return {"links": items, "cases": cases}


def board_data(evidence, code):
    short, model, cpu, hz, notes = BOARDS[code]
    runs = []
    for case, build, kind, tag, obs in evidence.selected(code):
        image = build["image"]
        halted = obs.get("halted_for_snapshots", obs.get("halted_for_sampling"))
        runs.append(dict(case=case, name=SCENARIOS[case], key=code, source=SHORT[kind],
                         tag=tag, mode=build["mode"], scope=kind, sample=count_sample(case, obs),
                         read="暂停" if halted is True else "在线" if halted is False else "见记录",
                         flash=image["flash"], ram=image["ram"], elf=build["elf"],
                         status=evidence.status(code, case)))
    sample = evidence.sample(code, "quota")
    timing = None
    if sample:
        summary = sample["trace"]["summary"]
        peak = summary["observed_peak_excess"]
        timing = dict(excess=peak, us=f"{peak / hz:.5f}", segments=summary["intervals"],
                      thread=summary["thread_stop_events"], app=summary["app_stop_events"])
    return dict(code=code, short=short, model=model, cpu=cpu, mhz=hz, timing=timing, runs=runs,
                note=re.sub(r"\[([^]]+)\]\([^)]+\)", r"\1", notes))


def encode(data):
    # A literal tag in a title must not be able to end the script element.
    return (json.dumps(data, ensure_ascii=False, separators=(",", ":"))
            .replace("&", r"\u0026").replace("<", r"\u003c").replace(">", r"\u003e"))


def render(functions, protection, evidence, host_ids):
    data = {
        "revision": evidence.data["revision"],
        "boards": [board_data(evidence, code) for code in BOARDS],
        "host": {ident: cmd for cmd, ident in host_ids.items()},
        "groups": [[dict(row, **link_data(row["links"])) for row in rows]
                   for rows in (functions, protection)],
    }
    template = TEMPLATE.read_text(encoding="utf8")
    require(template.count("@R1_DATA@") == 1, "missing data slot")
    return template.replace("@R1_DATA@", encode(data))

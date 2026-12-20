"""Create a local, filterable companion to the Markdown review. No external assets."""
import argparse
from html import escape
from pathlib import Path
import re

from common import ROOT, require, sha

VIEW = ROOT/"docs/ASSURANCE_GAP.html"
TEMPLATE = Path(__file__).with_name("view.html.in")
TITLES = {
    "P": ["应用内存与栈保护","窗口与预算","设备访问","跨应用通信","异常现场","暂停、恢复与重建",
          "重试饱和边界","在途资源清理","故障后的物理安全状态"],
    "B": ["特权代码边界","注册包准入","直接编译的外部代码","设备调用权限","官方驱动契约"],
    "I": ["应用 ELF 与固件副本","依赖与影响分析","变化字节的归属","证据失效及替换条件","独立审查与签署"],
    "T": ["上下文切换","外部中断响应","最长不可抢占时间","IPC 端到端延迟","预算停止延迟",
          "时间窗口误差","故障恢复时间","CPU 供应保证"],
    "F": ["模型及传递公理","就绪队列对照","汇编与架构探针","已链接任务路径","从模型到硬件的精化"],
    "Q": ["安全需求追踪","C 主机 MC/DC","Rust 内核 MC/DC","圈复杂度","unsafe 与汇编",
          "编译参数与运行库","第三方依赖与许可"],
    "R": ["分层复用规则","F407VET6","G474RCT6","H743ZIT6","F103C8T6","F103 的 Protected 范围"],
    "O": ["交付与维护责任","项目源码授权","长期及实验室验证","正式认证"],
}
STATES = {"已验证":"yes","部分验证":"some","未验证":"open","不适用":"na"}
MARKS = re.compile(r"\[([^\]]+)\]\(([^)]+)\)|`([^`]+)`|\*\*([^*]+)\*\*")


def inline(text):
    out, end = [], 0
    for m in MARKS.finditer(text):
        out.append(escape(text[end:m.start()]))
        label, href, code, strong = m.groups()
        if href:
            require(href.startswith("https://") or (":" not in href and not href.startswith(("/","\\"))),
                    "unexpected link")
            if href.startswith("#"):
                href = "ASSURANCE_GAP.md"+href
            out.append(f'<a href="{escape(href)}">{escape(label)}</a>')
        elif code:
            out.append("<code>"+escape(code)+"</code>")
        else:
            out.append("<b>"+escape(strong)+"</b>")
        end = m.end()
    return "".join(out) + escape(text[end:])


def render(gap, matrix):
    rows = matrix["requirements"]
    names = {prefix+f"{i:02d}":title for prefix,titles in TITLES.items()
             for i,title in enumerate(titles,1)}
    require(rows.keys() == names.keys(), "review names do not match requirements")
    groups = re.findall(r"^### (\d+)[.] (.+)$", gap, re.M)
    topics = {key:title for key,(_,title) in zip(TITLES,groups,strict=True)}
    lines = [s for s in gap.splitlines() if re.match(r"^\| [A-Z]\d\d \|",s)]
    findings = {}
    for s in lines:
        _, code, state, fact, todo, _ = [x.strip() for x in s.split("|")]
        require(state == rows[code]["status"], "review status mismatch")
        findings[code] = (fact,todo)
    cards, menu, filters = [], [], []
    for state, kind in [("全部","all"), *STATES.items()]:
        n = len(rows) if kind == "all" else matrix["status_counts"][state]
        active = "true" if kind == "all" else "false"
        filters.append(f'<button type="button" data-kind="{kind}" aria-pressed="{active}">'
                       f'<i></i>{state} <strong>{n}</strong></button>')
    for key in ["all",*TITLES]:
        name = topics.get(key,"所有主题")
        active = "true" if key == "all" else "false"
        n = len(rows) if key == "all" else len(TITLES[key])
        menu.append(f'<button type="button" data-area="{key}" aria-pressed="{active}">'
                    f'<span>{escape(name)}</span><small>{n}</small></button>')
    for code,(fact,todo) in findings.items():
        row = rows[code]
        state, section = row["status"],code[0]
        tags = " · ".join(row["risks"])
        cards.append(f"""<article id="{code}" data-group="{section}" data-status="{STATES[state]}">
<div class="summary"><a class="num" href="#{code}">{code}</a>
<span class="badge">{state}</span><span class="risk">{tags}</span></div>
<div class="fact"><h2>{escape(names[code])}</h2>{inline(fact)}</div>
<div class="limit"><h3>边界与待办</h3>{inline(todo)}</div></article>""")
    sample_rows = []
    for line in gap.splitlines():
        if not line.startswith("| STM32"):
            continue
        _,board,elf,size,progress,method,_ = [v.strip() for v in line.split("|")]
        sample_rows.append(f'<li><b>{inline(board)}</b><span>{inline(elf)}</span><span>{escape(size)} B</span>'
                           f'<span>{escape(progress)}</span><span>{escape(method)}</span></li>')
    require(len(sample_rows) == 3 and len(cards) == len(rows), "missing board or requirement")
    values = {"menu":"\n".join(menu),"cards":"\n".join(cards),"filters":"\n".join(filters),
              "boards":"\n".join(sample_rows), "digest":sha(gap.encode())[:16],"total":str(len(rows))}
    template = TEMPLATE.read_text(encoding="utf-8")
    for k,v in values.items():
        template = template.replace("@@"+k+"@@",v)
    require("@@" not in template, "unfilled field")
    return template.encode("utf-8")


if __name__ == "__main__":
    from check import GAP, CASE, trace
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check", action="store_true")
    gap = GAP.read_text(encoding="utf-8")
    payload = render(gap,trace(gap,CASE.read_text(encoding="utf-8")))
    if cli.parse_args().check:
        require(VIEW.read_bytes() == payload, "stale review page")
    else:
        VIEW.write_bytes(payload)
    print("PASS assurance HTML", sha(payload)[:16])

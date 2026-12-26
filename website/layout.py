"""Shared, dependency-free layout. All navigation also works from a local folder."""
from html import escape as esc
from posixpath import relpath

PAGES = {
    "home": ("首页", "Home"),
    "quickstart": ("快速入门", "Quick start"),
    "docs": ("文档", "Docs"),
    "performance": ("性能", "Performance"),
    "verification": ("验证", "Verification"),
    "downloads": ("下载", "Downloads"),
}
PATHS = {
    "arrow": "M4 12h16m-6-6 6 6-6 6",
    "right": "m9 5 7 7-7 7",
    "external": "M6 18 18 6M7 6h11v11",
    "sun": "M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5M17 12a5 5 0 1 1-10 0 5 5 0 0 1 10 0",
    "moon": "M20.5 14A9 9 0 0 1 10 3.5a9 9 0 1 0 10.5 10.5Z",
    "menu": "M3 6h18M3 12h18M3 18h18",
    "copy": "M8 8h12v13H8zM4 16V3h12",
    "check": "m4 12 5 5L20 6",
    "globe": "M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0M2 12h20M12 2q-9 10 0 20 9-10 0-20",
    "down": "M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4",
    "chip": "M6 6h12v12H6zM10 10h4v4h-4zM9 3v3m6-3v3M9 18v3m6-3v3M3 9h3m-3 6h3m12-6h3m-3 6h3",
    "layers": "M2 7 12 2l10 5-10 5ZM2 12l10 5 10-5M2 17l10 5 10-5",
    "calendar": "M3 5h18v15H3zM8 2v6m8-6v6M3 10h18M7 15h4m3 0h3",
    "terminal": "M3 5h18v14H3zM7 9l3 3-3 3m6 0h4",
    "pulse": "M2 13h5l3-9 4 16 3-10 2 3h3",
    "shield": "M12 2 3 6v6q0 6 9 10 9-4 9-10V6ZM8 12l3 3 5-6",
    "search": "M16 16l6 6M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0",
    "folder": "M2 5h8l3 3h9v12H2zM3 11h18",
    "book": "M5 4h15v16H5q-2 0-2-2V6q0-2 2-2ZM3 17q0-2 2-2h15M8 8h7",
}


def icon(name):
    return (f'<svg class="icon {name}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
            'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
            f'<path d="{PATHS[name]}"/></svg>')


def route(page, lang):
    path = ("en/" if lang else "") + (page + "/" if page != "home" else "")
    return path + "index.html"


class Page:
    def __init__(self, name, lang, data, meta, links=None):
        self.lang, self.name, self.data, self.meta, self.links = lang, name, data, meta, links
        self.dir = route(name, lang).removesuffix("index.html")
        self.prefix = "../" * self.dir.count("/")
        self.tag = esc(meta["tag"])

    def t(self, zh, en):
        return en if self.lang else zh

    def url(self, k, fragment="", other=False):
        return relpath(route(k, self.lang ^ other), self.dir or ".") + fragment

    def link(self, name, title=None, cls="plain", symbol="arrow", fragment=""):
        return (f'<a class="{cls}" href="{self.url(name, fragment)}">{title or PAGES[name][self.lang]}'
                f'{icon(symbol) if symbol else ""}</a>')

    def heading(self, title, intro):
        return f"""<div class="intro"><div class="eyebrow">{PAGES[self.name][1]} <i></i> {self.tag}</div>
<h1>{title}</h1><p class="lead">{intro}</p></div>"""

    def code(self, source, shell="PowerShell"):
        return f"""<div class="code"><div><span>{icon('terminal')}{esc(shell)}</span>
<button data-copy type="button" aria-label="{self.t('复制命令','Copy commands')}">{icon('copy')}
<span>{self.t('复制','Copy')}</span></button></div><pre tabindex="0"><code>{esc(source)}</code></pre></div>"""

    def wrap(self, body):
        t, p = self.t, self.prefix
        lang = t("zh-CN", "en")
        prefix = t("面向 Cortex-M 的实时操作系统", "A real-time OS for Cortex-M")
        title = (PAGES[self.name][self.lang] if self.name != "home" else prefix) + " · SSRTOS"
        nav, footer = "", ""
        for key, names in PAGES.items():
            current = ' aria-current="page"' if key == self.name else ""
            nav += f'<a href="{self.url(key)}"{current}>{names[self.lang]}</a>'
            if key != "home":
                footer += f'<a href="{self.url(key)}">{names[self.lang]}</a>'
        logo = f'<a class="brand" href="{self.url("home")}"><img width="35" height="35" alt="" src="{p}mark.svg">SSRTOS</a>'
        label = t("切换深浅主题", "Toggle dark mode")
        names = t("主导航", "Main navigation")
        jump = t("跳至正文", "Skip to content")
        state = t("本地预览", "Local preview")
        if self.links and self.links["public"]:
            state = t("预发布", "Pre-release") if self.meta["prerelease"] else t("正式版", "Release")
        note = ""
        if self.data["draft"]:
            port = esc(self.data["git"][:8])
            old = esc(self.data["history"]["git"][:8])
            note = (f'<p class="draft">{t("本地预览 · 当前移植", "Local preview · Current ports")} {port}'
                    f' · {t("历史性能与验收", "Historical timing and checks")} {old}</p>')
        sha = esc((self.data["git"] or t("未绑定", "Unbound"))[:12])
        return f"""<!doctype html>
<html lang="{lang}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark"><meta name="description" content="{prefix} · C + Rust · Standard &amp; Protected · {self.tag}">
<link rel="icon" href="{p}mark.svg"><title>{title}</title>
<script src="{p}theme.js"></script><link rel="stylesheet" href="{p}style.css">
<script defer src="{p}app.js"></script></head><body data-page="{self.name}">
<a class="skip" href="#main">{jump}</a>
<header><div class="shell head">{logo}<nav id="menu" aria-label="{names}">{nav}</nav>
<div class="actions"><a class="language" lang="{t('en','zh-CN')}" data-language href="{self.url(self.name, other=True)}">{icon('globe')}{t('EN','中文')}</a>
<button type="button" aria-label="{label}" title="{label}" id="theme">{icon('moon')}{icon('sun')}</button>
<button id="menubtn" aria-label="{names}" type="button" aria-controls="menu" aria-expanded="false">{icon('menu')}</button></div></div></header>
{note}<main id="main" class="shell">{body}</main>
<footer><div class="shell"><div class="foot">{logo}<div>{footer}</div></div>
<div class="fine"><span>{state} · {self.tag} · <code>{sha}</code></span>
<span>{t("工程数据仅适用于所列制品与配置。未取得安全认证。","Evidence applies to the listed builds and configurations. No safety certification is claimed.")}</span></div>
</div></footer></body></html>
"""

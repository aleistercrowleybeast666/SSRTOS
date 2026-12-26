"""SSRTOS static site. Default is a local preview. No network or deployment operations."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys

import binding
from binding import HERE, ROOT, load, require
from layout import PAGES, Page, route
import pages
import silicon
import site_data

COPY = ["app.js", "theme.js", "mark.svg", "style.css"]
GUIDES = ["APPLICATION_DEVELOPMENT", "API_INDEX", "SERVICE_GUIDE", "STORAGE",
          "acceptance/ALPHA_TIMING", "SAFETY_MANUAL", "PERFORMANCE", "ALPHA_RELEASE"]
HEADERS = """/*
  X-Content-Type-Options: nosniff
  X-Frame-Options: DENY
  Referrer-Policy: no-referrer
  Content-Security-Policy: default-src 'self'; img-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'
  Permissions-Policy: camera=(), microphone=(), geolocation=()

/data/*
  Cache-Control: no-cache

/*.html
  Cache-Control: no-cache
"""
HOME = re.compile(rb"(?i)[A-Z]:[\\/]+(?:users|documents and settings|ssrtos|tools)[\\/]+|/(?:home|Users)/")


def links(opts, git, meta):
    if not opts.assets:
        require(not opts.event, "release event requires downloaded assets")
        return None
    require(not opts.draft, "draft pages do not serve downloads")
    payload = binding.verify_files(opts.assets, git, meta)
    if opts.event:
        require(os.environ.get("GITHUB_SHA") == git, "release and checked-out revision differ")
        urls = binding.published(load(opts.event), meta, git, payload)
    else:
        require(opts.assets.resolve() == opts.out.parent.resolve(), "local site must be next to the archives")
        urls = {k: "../../" + k for k in payload}
    return dict(files=payload, urls=urls, public=bool(opts.event))


def write(root, name, data):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = data.encode("utf8") if isinstance(data, str) else data
    require(raw and not HOME.search(raw) and b"\0" not in raw, "empty or local-only data in " + name)
    with path.open("xb") as file:
        file.write(raw)


def build(opts):
    meta, git = binding.ident(), binding.revision()
    release = links(opts, git, meta)
    data = site_data.snapshot(meta, git, opts.draft)
    if release:
        binding.verify_evidence(load(opts.assets / binding.SUMMARY), data["inputs"])
    target = opts.out.resolve()
    require(not target.exists(), "select a new output directory")
    target.mkdir(parents=True)
    try:
        for file in COPY:
            write(target, file, (HERE / file).read_bytes())
        write(target, "silicon.svg", silicon.chip())
        write(target, "_headers", HEADERS)
        for name in GUIDES:
            path = "docs/" + name + ".md"
            write(target, "manual/" + path, (ROOT / path).read_bytes())
        if opts.draft:
            import preview
            for name, raw in preview.assets():
                write(target, name, raw)
        for key, table in site_data.export(data).items():
            write(target, "data/" + key, table)
        write(target, "data/snapshot.json", json.dumps(data, separators=(",", ":"), ensure_ascii=False, sort_keys=True))
        for lang in (0, 1):
            for key in PAGES:
                page = Page(key, lang, data, meta, release)
                path = route(key, lang)
                if key == "downloads" and release and not opts.event:
                    page.links = dict(release, urls={k: page.prefix + "../" + k for k in release["files"]})
                body = getattr(pages, key)(page)
                write(target, path, page.wrap(body))
        write(target, "404.html", '<!doctype html><html lang="en"><meta charset="UTF-8"><title>404 · SSRTOS</title>'
              '<h1>404</h1><a href="/">SSRTOS · 首页</a> / <a href="/en/">Home</a></html>\n')
        write(target, "robots.txt", "User-agent: *\n" + ("Allow: /\n" if opts.event else "Disallow: /\n"))
        checksum = sha256((target / "data/snapshot.json").read_bytes()).hexdigest()
        print("PASS static pages", 2 * len(PAGES), meta["tag"], git, "data", checksum)
    except Exception:
        print("Incomplete preview. Do not publish this output directory.", file=sys.stderr)
        raise


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("--out", type=Path, default=ROOT / "target/website")
    cli.add_argument("--draft", action="store_true", help="offline platform preview alongside historical Alpha measurements, no downloads")
    cli.add_argument("--assets", type=Path, help="local release package folder")
    cli.add_argument("--event", type=Path, help="published GitHub Release event JSON, requires --assets and approval")
    options = cli.parse_args()
    require(__debug__, "keep Python checks enabled")
    build(options)

"""Offline checks for the generated website and the exact release binding."""
import argparse
from collections import Counter
from copy import deepcopy
import csv
from html.parser import HTMLParser
import json
from pathlib import Path
import tempfile
from urllib.parse import unquote, urlparse

import binding
import build
import site_data
from binding import load, require
from layout import PAGES, route


class Audit(HTMLParser):
    def __init__(self):
        super().__init__()
        self.count = Counter()
        self.ids, self.links = set(), []
        self.marks = set()

    def handle_starttag(self, tag, attrs):
        item = dict(attrs)
        self.count[tag] += 1
        require(not any(k.startswith("on") for k in item), "inline script")
        if "id" in item:
            require(item["id"] not in self.ids, "duplicate id")
            self.ids.add(item["id"])
        if tag in ("link", "script", "img", "a"):
            link = item.get("href", item.get("src"))
            require(link and (not urlparse(link).scheme or tag == "a"), "non-local dependency")
            self.links.append(link)
            if tag == "img" or tag == "link" and item.get("rel") == "icon":
                self.marks.add((tag, link))


def check(site):
    site = site.resolve()
    for asset in build.COPY:
        require((site / asset).read_bytes() == (binding.HERE / asset).read_bytes(), "stale site asset " + asset)
    meta = binding.ident()
    snapshot = load(site / "data/snapshot.json")
    original = snapshot["history"] if snapshot["draft"] else snapshot
    require(snapshot["tag"] == meta["tag"] and snapshot["git"] == binding.revision()
            and original["firmware"] == meta["firmware_sdk"], "release identity changed")
    if snapshot["draft"]:
        import preview
        for name, raw in preview.assets():
            require((site / name).read_bytes() == raw, "stale platform evidence " + name)
    for k, digest in snapshot["inputs"].items():
        require(binding.digest(binding.ROOT / k) == digest, "stale website source " + k)
    expected_data = site_data.snapshot(meta, snapshot["git"], snapshot["draft"])
    require(json.loads(json.dumps(expected_data)) == snapshot, "site data differs from verified inputs")
    exports = site_data.export(expected_data)
    identifiers = {s["id"] for s in snapshot["criteria"]}
    for file, expected in (("performance", 112), ("verification", len(identifiers))):
        source = site / f"data/{file}.csv"
        require(source.read_bytes() == exports[source.name].encode("utf8"), "CSV content changed " + file)
        with source.open(encoding="utf8", newline="") as f:
            table = list(csv.DictReader(f))
            require(len(table) == expected and all(r["tag"] == snapshot["tag"] for r in table), "CSV drift")
    pages = {}
    for lang in (0, 1):
        for page in PAGES:
            path = site / route(page, lang)
            text = path.read_text("utf8")
            require(meta["tag"] in text and 'lang="' + ("en" if lang else "zh-CN") + '"' in text, "locale")
            audit = Audit()
            audit.feed(text)
            audit.close()
            marks = {tag for tag, link in audit.marks if (path.parent / link).resolve() == site / "mark.svg"}
            require(marks == {"img", "link"}, "missing SSRTOS mark or favicon " + page)
            require(audit.count["main"] == audit.count["h1"] == 1 and audit.count["script"] == 2,
                    "incomplete page " + page)
            if page == "verification":
                require(identifiers | {"bench", "duration"} <= audit.ids and audit.count["details"] == len(identifiers), "lost evidence")
            pages[path] = audit
    assets = set(binding.names(meta).values()) | {binding.SUMMARY, binding.CHECKSUMS}
    for doc, audit in pages.items():
        for ref in audit.links:
            u = urlparse(ref)
            if u.scheme:
                allowed = "https://github.com/" + meta["repository"] + "/releases/download/" + meta["tag"] + "/"
                require(meta["publication"] == "approved" and ref in {allowed + s for s in assets},
                        "unapproved public link")
                continue
            target = (doc.parent / unquote(u.path)).resolve() if u.path else doc
            require(target.is_file() and (target.is_relative_to(site)
                    or target.parent == site.parent and target.name in assets), "missing target " + ref)
            if u.fragment:
                require(target in pages and unquote(u.fragment) in pages[target].ids, "missing anchor " + ref)
    require((site / "_headers").is_file() and not list(site.rglob("*.zip")), "site payload")
    print("PASS 12 pages, all internal links, locales, exports and", len(identifiers), "criteria")


def controls():
    # Synthetic event and tiny fixtures exercise binding only. Nothing is published.
    meta = dict(binding.ident(), publication="approved")
    git = "a" * 40
    repo = "https://github.com/" + meta["repository"]
    n = 0

    def deny(fn, *args):
        nonlocal n
        try:
            fn(*args)
        except (KeyError, ValueError, FileNotFoundError):
            n += 1
            return
        raise AssertionError("accepted altered publication")

    if (binding.ROOT / "tests/engineering/site-history.json").is_file():
        from argparse import Namespace
        import preview
        deny(preview.snapshot, meta, git, site_data.project())
        deny(preview.snapshot, dict(meta, publication="hold", firmware_sdk="f"*64), git, site_data.project())
        deny(build.links, Namespace(assets=Path("."), event=None, draft=True), git, meta)
        deny(build.links, Namespace(assets=None, event=Path("."), draft=True), git, meta)
        _, stock = preview.selector()
        for key in ("measured", "prior", "reuse"):
            changed = deepcopy(stock)
            changed[key].pop(next(iter(changed[key])))
            deny(preview.platforms, changed)
        changed = deepcopy(stock)
        changed["reuse"][next(iter(changed["measured"]))][2] = False
        deny(preview.platforms, changed)
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        packages = {}
        for name in binding.names(meta).values():
            (base / name).write_bytes(name.encode())
            packages[name] = binding.describe(base / name)
        item = dict(schema="ssrtos-release-1", packages=packages, release=meta, git=git,
                    identity=binding.digest(binding.CONFIG))
        source = "tests/acceptance/validation/current.json"
        fixture = {source: "d" * 64}
        valid = {"evidence": {source: {"sha256": fixture[source], "bytes": 123}}}
        binding.verify_evidence(valid, fixture)
        deny(binding.verify_evidence, valid, {})
        deny(binding.verify_evidence, {}, fixture)
        deny(binding.verify_evidence, valid, {source: "e" * 64})
        deny(binding.verify_evidence, {"evidence": {source: {"sha256": fixture[source], "bytes": 0}}}, fixture)
        manifest = base / binding.SUMMARY
        manifest.write_text(json.dumps(item), encoding="utf8")
        sums = base / binding.CHECKSUMS
        sums.write_bytes(binding.checksums({**packages, binding.SUMMARY: binding.describe(manifest)}))
        files = binding.verify_files(base, git, meta)
        event = dict(action="published", repository=dict(full_name=meta["repository"], private=False),
                     release=dict(tag_name=meta["tag"], draft=False, prerelease=meta["prerelease"],
                                  html_url=repo + "/releases/tag/" + meta["tag"], assets=[
                                      dict(name=k, state="uploaded", size=v["bytes"], digest="sha256:" + v["sha256"],
                                           browser_download_url=repo + "/releases/download/" + meta["tag"] + "/" + k)
                                      for k, v in files.items()]))
        require(binding.published(event, meta, git, files).keys() == files.keys(), "missed allowed fixture")
        deny(binding.published, event, dict(meta, publication="hold"), git, files)
        deny(binding.published, dict(event, action="created"), meta, git, files)
        deny(binding.published, dict(event, repository=dict(event["repository"], private=True)), meta, git, files)
        for patch in [dict(tag_name="v0.0.0"), dict(draft=True), dict(prerelease=not meta["prerelease"]),
                      dict(assets=[]), dict(html_url=repo + "/releases/latest")]:
            altered = dict(event, release=dict(event["release"], **patch))
            deny(binding.published, altered, meta, git, files)
        for patch in [dict(digest=None), dict(size=0), dict(state="new"), dict(name="../a"), dict(browser_download_url=repo)]:
            altered = deepcopy(event)
            altered["release"]["assets"][0].update(patch)
            deny(binding.published, altered, meta, git, files)
        deny(binding.verify_files, base, "b" * 40, meta)
        old = sums.read_bytes()
        sums.write_bytes(b"")
        deny(binding.verify_files, base, git, meta)
        sums.write_bytes(old)
        (base / next(iter(packages))).write_bytes(b"changed")
        deny(binding.verify_files, base, git, meta)
    print("PASS", n, "rejected changes to release identity, events and assets")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", type=Path)
    args = parser.parse_args()
    if args.site:
        check(args.site)
    controls()

"""Static preview identity. Downloads are exposed only for an exact local bundle or reviewed Release."""
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import tomllib

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CONFIG = HERE / "release.json"
SUMMARY = "release.json"
CHECKSUMS = "SHA256SUMS.txt"
PUBLIC_REPO = "aleistercrowleybeast666/SSRTOS"


def require(test, reason):
    if not test:
        raise ValueError(reason)


def load(file):
    return json.loads(file.read_bytes())


def digest(path):
    with path.open("rb") as f:
        return sha256(f.read()).hexdigest()


def ident():
    data = load(CONFIG)
    package = tomllib.loads((ROOT / "Cargo.toml").read_text("utf8"))["workspace"]["package"]
    match = re.fullmatch(r"v(\d+\.\d+\.\d+)(?:-(alpha|beta|rc)\.([1-9]\d*))?", data["tag"])
    require(match and match[1] == data["components"] == package["version"]
            and bool(match[2]) is data["prerelease"] and data["repository"] == PUBLIC_REPO
            and data["packages"] == ["windows-x64", "sdk", "examples", "verification"]
            and data["publication"] in ("hold", "approved") and data["license"] == "Apache-2.0",
            "release identity mismatch")
    return data


def names(meta):
    return {k: f"SSRTOS-{meta['tag']}-{k}.zip" for k in meta["packages"]}


def revision():
    if (ROOT / "manifest.json").is_file():
        value = load(ROOT / "manifest.json")["git"]
    elif (ROOT / ".git").exists():
        value = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    else:
        return None
    require(re.fullmatch(r"[a-f0-9]{40}", value), "invalid commit")
    return value


def checksums(records):
    return "".join(f"{records[n]['sha256']}  {n}\n" for n in sorted(records)).encode("ascii")


def describe(path):
    return dict(bytes=path.stat().st_size, sha256=digest(path))


def verify_files(folder, git, meta):
    require(git, "a Git or installed SDK identity is required for distribution")
    summary = load(folder / SUMMARY)
    require(summary["release"] == meta and summary["git"] == git
            and summary["identity"] == digest(CONFIG)
            and summary["packages"].keys() == set(names(meta).values())
            and summary["schema"] == "ssrtos-release-1", "wrong release manifest")
    files = {k: describe(folder / k) for k in names(meta).values()}
    require(summary["packages"] == files, "different package size or digest")
    files[SUMMARY] = describe(folder / SUMMARY)
    require(checksums(files) == (folder / CHECKSUMS).read_bytes(), "checksum file differs")
    files[CHECKSUMS] = describe(folder / CHECKSUMS)
    return files


def verify_evidence(summary, inputs):
    """Cross-check the local data shown on the site with the exact candidate inventory."""
    entries = summary.get("evidence", {})
    require(inputs and inputs.keys() <= entries.keys(), "release is missing website inputs")
    for path, expected in inputs.items():
        item = entries[path]
        require(re.fullmatch("[a-f0-9]{64}", expected) and item["sha256"] == expected
                and type(item["bytes"]) is int and item["bytes"] > 0, "different website evidence " + path)


def published(event, current, git, files):
    require(current["publication"] == "approved", "not cleared for public distribution")
    r = event["release"]
    require(event["action"] == "published" and event["repository"]["full_name"] == current["repository"]
            and event["repository"]["private"] is False and r["draft"] is False
            and r["prerelease"] is current["prerelease"] and r["tag_name"] == current["tag"],
            "not the expected public Release")
    repo = "https://github.com/" + current["repository"]
    require(r["html_url"] == repo + "/releases/tag/" + current["tag"]
            and re.fullmatch("[0-9a-f]{40}", git), "invalid release identity")
    items = {v["name"]: v for v in r["assets"]}
    require(len(items) == len(r["assets"]) and set(files) == set(items), "asset set mismatch")
    links = {}
    for key, file in files.items():
        item = items[key]
        url = repo + "/releases/download/" + current["tag"] + "/" + key
        require(item["state"] == "uploaded" and item["size"] == file["bytes"]
                and item["digest"] == "sha256:" + file["sha256"] and item["browser_download_url"] == url,
                "unbound Release asset " + key)
        links[key] = url
    return links

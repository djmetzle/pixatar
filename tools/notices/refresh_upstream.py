"""Move tools/notices/upstream.toml's entries to the crate versions in Cargo.lock.

    cargo fetch --locked && python3 -I tools/notices/refresh_upstream.py

After a dependency change, notices.sh --check fails on any entry whose crate version moved ("isn't in
the build"). This moves each such entry to the locked version: it reads the commit the new version was
published from (the crate's .cargo_vcs_info.json, in cargo's registry sources), fetches the repository's
LICENSE at that commit (the crate's own folder first, then the repository root) from
raw.githubusercontent.com, and rewrites the entry's version, file, sha256 and source.
- A fetched file byte-equal to one already in tools/notices/licenses/ reuses it.
- A different file is written beside them as <owner>-<repo>-<commit 12>.LICENSE and printed as NEW:
  read it before committing.
It prints what it changed and exits 1 if an entry can't be refreshed (no single locked version, no
registry source, no GitHub repository, or no LICENSE at the commit, as when a crate was published from a
commit that was never pushed): fix those by hand, with a `note` saying what was done; it keeps notes. It never touches
THIRD_PARTY_NOTICES.txt: run notices.sh afterwards. GETs only. Stdlib only.
"""
import glob
import hashlib
import json
import os
import re
import sys
import tomllib
import urllib.error
import urllib.request
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
UPSTREAM = os.path.join(HERE, "upstream.toml")
LICENSES = os.path.join(HERE, "licenses")
CARGO_HOME = os.environ.get("CARGO_HOME") or os.path.expanduser("~/.cargo")
REGISTRY = os.path.join(CARGO_HOME, "registry/src/*")
NAMES = ("LICENSE", "LICENSE-MIT", "LICENSE.md", "LICENSE.txt")
UA = {"User-Agent": "djmetzle-org-notices-refresh"}


def fetch(url):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def main():
    text = Path(UPSTREAM).read_text(encoding="utf-8")
    header = text.split("[[crate]]", 1)[0].rstrip("\n")
    entries = tomllib.loads(text).get("crate", [])
    lock = Path(ROOT, "Cargo.lock").read_text(encoding="utf-8")
    locked = {}
    for name, version in re.findall(r'name = "([^"]+)"\nversion = "([^"]+)"', lock):
        locked.setdefault(name, []).append(version)
    existing = {}
    for path in sorted(glob.glob(os.path.join(LICENSES, "*"))):
        existing[Path(path).read_bytes()] = "licenses/" + os.path.basename(path)
    failed = 0
    for e in entries:
        versions = locked.get(e["name"], [])
        if e["version"] in versions:
            continue
        if len(versions) != 1:
            print(f"FAIL  {e['name']}: Cargo.lock has {versions or 'none'}; fix this entry by hand")
            failed = 1
            continue
        new = versions[0]
        src = glob.glob(os.path.join(REGISTRY, f"{e['name']}-{new}"))
        if not src:
            print(f"FAIL  {e['name']} {new}: no registry source (run cargo fetch --locked)")
            failed = 1
            continue
        vcs = json.loads(Path(src[0], ".cargo_vcs_info.json").read_text(encoding="utf-8"))
        sha, sub = vcs["git"]["sha1"], vcs.get("path_in_vcs", "")
        repo = re.search(r'^repository = "https://github\.com/([^"/]+/[^"/]+?)(?:\.git)?/?"',
                         Path(src[0], "Cargo.toml").read_text(encoding="utf-8"), re.MULTILINE)
        if not repo:
            print(f"FAIL  {e['name']} {new}: no GitHub repository in its Cargo.toml; fix by hand")
            failed = 1
            continue
        repo = repo.group(1)
        found = None
        for folder in ([sub] if sub else []) + [""]:
            for name in NAMES:
                path = f"{folder}/{name}" if folder else name
                data = fetch(f"https://raw.githubusercontent.com/{repo}/{sha}/{path}")
                if data is not None:
                    found = (path, data)
                    break
            if found:
                break
        if not found:
            print(f"FAIL  {e['name']} {new}: no LICENSE at {repo}@{sha}; fix by hand")
            failed = 1
            continue
        path, data = found
        file = existing.get(data)
        tag = "reused"
        if not file:
            file = f"licenses/{repo.replace('/', '-')}-{sha[:12]}.LICENSE"
            Path(HERE, file).write_bytes(data)
            existing[data] = file
            tag = "NEW (read it before committing)"
        print(f"ok    {e['name']} {e['version']} -> {new}: {repo}@{sha[:12]} {path}, {file} {tag}")
        e.update(version=new, file=file, sha256=hashlib.sha256(data).hexdigest(),
                 source=f"https://github.com/{repo}/blob/{sha}/{path}")
    Path(UPSTREAM).write_text(dump(header, entries), encoding="utf-8")
    return failed


def string(value):
    """A TOML basic string."""
    return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")


def dump(header, entries):
    """upstream.toml's text: the header comments, then one [[crate]] table per entry.

    Each value is a TOML basic string written by json.dumps: JSON's escapes (\\", \\\\, \\n, \\t, \\uXXXX)
    are all TOML escapes too, so a note holding a quote, a backslash or a newline still parses.
    JSON leaves DEL (U+007F) as it is and TOML doesn't allow it raw, so string() escapes it.
    tools/notices/test_refresh_upstream.py holds both.
    """
    out = [header, ""]
    for e in entries:
        keys = ("name", "version", "license", "file", "sha256", "source") + (("note",) if "note" in e else ())
        out += ["[[crate]]"] + [f"{k} = {string(e[k])}" for k in keys] + [""]
    return "\n".join(out)


if __name__ == "__main__":
    sys.exit(main())

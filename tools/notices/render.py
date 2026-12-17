"""Render THIRD_PARTY_NOTICES.txt from cargo-about's JSON, for exactly the crates in the wasm.

    python3 -I tools/notices/render.py <tree.txt> <about.json> <root crate name>

tree.txt is `cargo tree --locked --target wasm32-unknown-unknown -e normal,no-proc-macro --prefix none
-f '{p}'`: the crates compiled into the release .wasm (no dev, build-only or proc-macro crates, which
run on the build machine and never reach the browser). about.json is `cargo about generate --format json`
(tools/notices/about.toml), which knows each crate's license and its text but also lists the proc-macros.
This keeps cargo-about's data for the tree's crates only, and fails (exit 1) if a tree crate has none.

Some crates ship no license file in their crates.io package, and cargo-about, offline, falls back to SPDX's
bare template, which names no copyright holder. For those, tools/notices/upstream.toml names the upstream
file committed beside it; this uses that file for exactly that crate and version, and fails if the locked
version differs, the file's sha256 differs, or an entry names a crate the build no longer has. Last, it
fails if any template placeholder ("<year>", "<copyright holders>", "<owner>", "<organization>") is left.

The output is plain text, sorted, the same bytes for the same inputs: no date, no paths, no tool output
but the crates, their licenses and the license texts. Stdlib only.
"""
import hashlib
import json
import os
import re
import sys
import tomllib
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
UPSTREAM = os.path.join(HERE, "upstream.toml")
# SPDX's template fields for MIT, BSD, ISC and zlib. Apache-2.0's "[yyyy] [name of copyright owner]" is
# its own appendix (how to apply the license), part of the license's text, so it isn't one.
PLACEHOLDER = re.compile(r"<(year|copyright holders?|owner|organization)>", re.IGNORECASE)

HEADER = """Third-party software in pixatar

The pixatar app (the .wasm and its JavaScript glue on this site) is built from the Rust crates below,
under their licenses. Each crate's license text follows the list, once per distinct text, with the
crates it covers. Where a crate offers a choice of licenses ("A OR B"), the one used here is named.
Where a crate's package ships no license file, its upstream repository's file is used, and named.

Generated from Cargo.lock by tools/notices/notices.sh (cargo-about). Don't edit it by hand.
"""


def main(tree_path, about_path, root):
    tree = set()
    for line in Path(tree_path).read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] != root:
            tree.add((parts[0], parts[1].lstrip("v")))
    about = json.loads(Path(about_path).read_text(encoding="utf-8"))
    chosen = {}
    for lic in about["licenses"]:
        for use in lic["used_by"]:
            key = (use["crate"]["name"], use["crate"]["version"])
            if key in tree:
                chosen.setdefault(key, set()).add(lic["id"])
    meta = {(c["package"]["name"], c["package"]["version"]): c for c in about["crates"]}
    names = {lic["id"]: lic["name"] for lic in about["licenses"]}
    errors = []

    # The upstream files, for the crates whose package ships none.
    upstream = {}
    locked = {}
    for name, version in tree:
        locked.setdefault(name, []).append(version)
    for e in tomllib.loads(Path(UPSTREAM).read_text(encoding="utf-8")).get("crate", []):
        key = (e["name"], e["version"])
        if key not in tree:
            have = ", ".join(sorted(locked.get(e["name"], []))) or "none"
            errors.append(f"upstream.toml: {e['name']} {e['version']} isn't in the build (Cargo.lock has: {have});"
                          " re-fetch its license at the new version's commit, or drop the entry")
            continue
        data = Path(HERE, e["file"]).read_bytes()
        if hashlib.sha256(data).hexdigest() != e["sha256"]:
            errors.append(f"upstream.toml: {e['file']} doesn't match its sha256 for {e['name']} {e['version']}")
            continue
        upstream[key] = (e["license"], data.decode("utf-8"), re.split(r"/(?:blob|tree)/", e["source"])[0])
        chosen[key] = {e["license"]}

    missing = sorted(tree - set(chosen))
    for name, version in missing:
        errors.append(f"no license data for {name} {version}")
    if errors:
        for err in errors:
            print(f"render.py: {err}", file=sys.stderr)
        return 1

    out = [HEADER, f"Crates ({len(tree)})", ""]
    for name, version in sorted(tree):
        c = meta.get((name, version), {}).get("package", {})
        declared = c.get("license") or "(none declared)"
        used = " AND ".join(sorted(chosen[(name, version)]))
        repo = c.get("repository") or ""
        line = f"- {name} {version}: {declared}"
        if used != declared:
            line += f" (used: {used})"
        if repo:
            line += f" <{repo}>"
        out.append(line)

    def tidy(text):
        return "\n".join(l.rstrip() for l in text.strip("\n").splitlines())

    texts = {}
    for lic in about["licenses"]:
        users = sorted({(u["crate"]["name"], u["crate"]["version"]) for u in lic["used_by"]} & tree - set(upstream))
        if not users:
            continue
        entry = texts.setdefault((lic["id"], tidy(lic["text"]), ""), {"name": lic["name"], "users": set()})
        entry["users"].update(users)
    for key, (lid, text, repo) in upstream.items():
        entry = texts.setdefault((lid, tidy(text), repo), {"name": names.get(lid, lid), "users": set()})
        entry["users"].add(key)
    out += ["", f"License texts ({len(texts)})"]
    for (lid, text, repo), entry in sorted(texts.items(), key=lambda kv: (kv[0][0], sorted(kv[1]["users"]))):
        out += ["", "=" * 78, f"{entry['name']} ({lid})", "Used by: " + ", ".join(f"{n} {v}" for n, v in sorted(entry["users"]))]
        if repo:
            out.append(f"From: {repo} (the crates' packages ship no license file; tools/notices/upstream.toml)")
        out += ["=" * 78, "", text]
    rendered = "\n".join(out) + "\n"
    left = [(rendered.count("\n", 0, m.start()) + 1, m.group(0)) for m in PLACEHOLDER.finditer(rendered)]
    if left:
        for line, token in left:
            print(f"render.py: line {line}: the template placeholder {token} (a license text names no copyright holder)",
                  file=sys.stderr)
        return 1
    sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 4:
        print("usage: render.py <tree.txt> <about.json> <root crate name>", file=sys.stderr)
        sys.exit(2)
    sys.exit(main(*sys.argv[1:]))

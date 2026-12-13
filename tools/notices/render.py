"""Render THIRD_PARTY_NOTICES.txt from cargo-about's JSON, for exactly the crates in the wasm.

    python3 -I tools/notices/render.py <tree.txt> <about.json> <root crate name>

tree.txt is `cargo tree --locked --target wasm32-unknown-unknown -e normal,no-proc-macro --prefix none
-f '{p}'`: the crates compiled into the release .wasm (no dev, build-only or proc-macro crates, which
run on the build machine and never reach the browser). about.json is `cargo about generate --format json`
(tools/notices/about.toml), which knows each crate's license and its text but also lists the proc-macros.
This keeps cargo-about's data for the tree's crates only, and fails (exit 1) if a tree crate has none.

The output is plain text, sorted, the same bytes for the same inputs: no date, no paths, no tool output
but the crates, their licenses and the license texts. Stdlib only.
"""
import json
import sys

HEADER = """Third-party software in pixatar

The pixatar app (the .wasm and its JavaScript glue on this site) is built from the Rust crates below,
under their licenses. Each crate's license text follows the list, once per distinct text, with the
crates it covers. Where a crate offers a choice of licenses ("A OR B"), the one used here is named.

Generated from Cargo.lock by tools/notices/notices.sh (cargo-about). Don't edit it by hand.
"""


def main(tree_path, about_path, root):
    tree = set()
    for line in open(tree_path, encoding="utf-8"):
        parts = line.split()
        if len(parts) >= 2 and parts[0] != root:
            tree.add((parts[0], parts[1].lstrip("v")))
    about = json.load(open(about_path, encoding="utf-8"))
    chosen = {}
    for lic in about["licenses"]:
        for use in lic["used_by"]:
            key = (use["crate"]["name"], use["crate"]["version"])
            if key in tree:
                chosen.setdefault(key, set()).add(lic["id"])
    meta = {(c["package"]["name"], c["package"]["version"]): c for c in about["crates"]}
    missing = sorted(tree - set(chosen))
    if missing:
        for name, version in missing:
            print(f"render.py: no license data for {name} {version}", file=sys.stderr)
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

    texts = {}
    for lic in about["licenses"]:
        users = sorted({(u["crate"]["name"], u["crate"]["version"]) for u in lic["used_by"]} & tree)
        if not users:
            continue
        text = "\n".join(l.rstrip() for l in lic["text"].strip("\n").splitlines())
        entry = texts.setdefault((lic["id"], text), {"name": lic["name"], "users": set()})
        entry["users"].update(users)
    out += ["", f"License texts ({len(texts)})"]
    for (lid, text), entry in sorted(texts.items(), key=lambda kv: (kv[0][0], sorted(kv[1]["users"]))):
        out += ["", "=" * 78, f"{entry['name']} ({lid})", "Used by: " + ", ".join(f"{n} {v}" for n, v in sorted(entry["users"])), "=" * 78, "", text]
    sys.stdout.write("\n".join(out) + "\n")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 4:
        print("usage: render.py <tree.txt> <about.json> <root crate name>", file=sys.stderr)
        sys.exit(2)
    sys.exit(main(*sys.argv[1:]))

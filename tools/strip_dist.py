"""Take what's ours out of a staged release build, before it's checked and served.

    python3 -I tools/strip_dist.py <dir>

Trunk.toml runs it (tools/post-build.sh) after every release build, on trunk's
staging directory, and then tools/check_dist.py. The site's own files stay as
they are written; only the build's output changes:

- HTML comments come out of every .html, .svg and .xml file. trunk's minify
  already drops them from index.html; this reaches the files trunk copies
  as-is (copy-file), such as 404.html.
- The `name` and `producers` custom sections come out of every .wasm: the
  release profile's `strip = true` leaves none from rustc, but wasm-bindgen
  adds a producers section of its own, and trunk runs no wasm-opt here.
  Removing a custom section changes no code. A page's integrity attribute
  for that file (trunk's SRI) is recomputed to match, so the browser
  still accepts it.

Stdlib only.
"""
import base64
import hashlib
import os
import re
import sys
from pathlib import Path

HTML_LIKE = (".html", ".svg", ".xml")
DROP_SECTIONS = {"name", "producers"}
# A comment on lines of its own goes with those lines; any other goes alone.
WHOLE_LINE_COMMENT = re.compile(r"(?m)^[ \t]*<!--.*?-->[ \t]*\r?\n", re.DOTALL)
COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)


def leb128(b, i):
    value = shift = 0
    while True:
        byte = b[i]
        i += 1
        value |= (byte & 0x7F) << shift
        shift += 7
        if byte < 0x80:
            return value, i


def strip_sections(b):
    """Return the module without its DROP_SECTIONS custom sections, and their names."""
    if b[:4] != b"\0asm":
        raise ValueError("not a wasm module")
    out, dropped, i = bytearray(b[:8]), [], 8
    while i < len(b):
        sid = b[i]
        size, body = leb128(b, i + 1)
        end = body + size
        if sid == 0:
            length, at = leb128(b, body)
            name = b[at:at + length].decode("utf-8", "replace")
            if name in DROP_SECTIONS:
                dropped.append(name)
                i = end
                continue
        out += b[i:end]
        i = end
    return bytes(out), dropped


def sri(data, algo):
    return f"{algo}-" + base64.b64encode(hashlib.new(algo, data).digest()).decode()


def main(argv):
    if len(argv) != 2 or not os.path.isdir(argv[1]):
        print("usage: strip_dist.py <dir>", file=sys.stderr)
        return 2
    root = argv[1]
    files = []
    for base, dirs, names in os.walk(root):
        dirs.sort()
        files += [os.path.join(base, n) for n in sorted(names)]
    pages = [f for f in files if f.endswith(".html")]
    for path in files:
        rel = os.path.relpath(path, root)
        if path.endswith(".wasm"):
            old = Path(path).read_bytes()
            new, dropped = strip_sections(old)
            if not dropped:
                continue
            Path(path).write_bytes(new)
            fixed = 0
            for algo in ("sha256", "sha384", "sha512"):
                before, after = sri(old, algo), sri(new, algo)
                for page in pages:
                    text = Path(page).read_text(encoding="utf-8")
                    if before in text:
                        fixed += text.count(before)
                        Path(page).write_text(text.replace(before, after), encoding="utf-8")
            print(f"strip_dist: {rel}: dropped {', '.join(dropped)}; {len(old) - len(new)} bytes; {fixed} integrity attribute(s) updated")
        elif path.endswith(HTML_LIKE):
            text = Path(path).read_text(encoding="utf-8")
            count = len(COMMENT.findall(text))
            if not count:
                continue
            text = COMMENT.sub("", WHOLE_LINE_COMMENT.sub("", text))
            Path(path).write_text(text, encoding="utf-8")
            print(f"strip_dist: {rel}: {count} HTML comment(s) removed")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

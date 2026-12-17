"""Fail when a built site would send the public anything meant for us.

    python3 -I tools/check_dist.py <dir>

Trunk.toml runs it after every release build, on the staging directory, so a
failure fails `trunk build --release`. It reads every file under <dir> and fails on:

- a comment in a page or a text asset: `<!--` in .html, .svg, .xml or
  .webmanifest; `/*` in CSS, in .css files and in each page's <style> blocks;
  `//` or `/*` in JavaScript, in .js files and in each page's inline <script>
  blocks (the wasm-bindgen glue included: trunk's minify strips its comments);
- `sourceMappingURL` in any file;
- in a .wasm: the build machine's paths (`/.cargo/registry`, `/home/`), and a
  `producers` or `name` custom section;
- any `#` in a .txt: robots.txt's comment (RFC 9309) runs from `#` to the line's
  end, on a line of its own or after a rule, and robots.txt names no URL with a
  fragment. THIRD_PARTY_NOTICES.txt has its own rule instead, since license
  texts aren't robots rules: it must be UTF-8, open with its generated header,
  and hold no build-machine path (NOTICE_NEEDLES); it has no comment syntax;
- a missing file the build always holds (REQUIRED_FILES, and one of each of
  REQUIRED_SUFFIXES), so an empty or wrong folder fails instead of passing;
- a file of any other type: every file is read by a rule here or is a binary
  type named in BINARY, so a new text type gets a rule before it ships, and a
  source map (.map) or a file with no extension never ships unread.

Comment markers inside JavaScript and CSS strings (and JavaScript regex
literals and template literals) are not comments, so the scan reads past them.
A regex literal it can't tell from a division makes it read a comment where
there isn't one: the check then fails, which is the safe side; it never passes
a real comment.

Stdlib only.
"""
import os
import re
import sys
from pathlib import Path

HTML_LIKE = (".html", ".svg", ".xml", ".webmanifest")
WASM_NEEDLES = (b"/.cargo/registry", b"/home/")
WASM_SECTIONS = ("producers", "name")
# What a release build always holds: a folder without them isn't this site's build, so a check of
# it (an empty or wrong folder) fails instead of passing on nothing.
REQUIRED_FILES = ("index.html", "404.html", "robots.txt", "sitemap.xml", "THIRD_PARTY_NOTICES.txt")
# The licenses of the crates in the .wasm (tools/notices/notices.sh): its own rule, not robots.txt's.
NOTICES = "THIRD_PARTY_NOTICES.txt"
NOTICES_HEADER = "Third-party software in pixatar\n"
NOTICE_NEEDLES = ("/home/", "/.cargo/registry", "/tmp/", "/root/")
REQUIRED_SUFFIXES = (".wasm", ".js")
BINARY = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".ico", ".woff", ".woff2")

# After one of these, a `/` starts a regex literal rather than a division.
REGEX_AFTER_PUNCT = set("(,=:[!&|?{};+-*%<>~^")
# Words after which a "/" starts a regex. Only reserved words: "of", "yield" and "await" can be
# identifiers ("let of = 4; of / 2"), and reading a division as a regex would skip a real comment.
REGEX_AFTER_WORDS = {
    "return", "typeof", "instanceof", "in", "new", "delete", "void",
    "throw", "case", "do", "else",
}


def js_comments(src):
    """Yield (offset, text) for each comment in JavaScript source."""
    i, n = 0, len(src)
    prev = ""  # the last significant token: a punctuator, or a word
    braces = []  # for each open `${` in a template literal, the brace depth inside it
    while i < n:
        c = src[i]
        if c in " \t\r\n":
            i += 1
            continue
        if src.startswith("//", i):
            end = src.find("\n", i)
            end = n if end < 0 else end
            yield i, src[i:end]
            i = end
            continue
        if src.startswith("/*", i):
            end = src.find("*/", i + 2)
            end = n if end < 0 else end + 2
            yield i, src[i:end]
            i = end
            continue
        if c in "'\"":
            i += 1
            while i < n and src[i] != c:
                i += 2 if src[i] == "\\" else 1
            i += 1
            prev = "str"
            continue
        if c == "`" or (c == "}" and braces and braces[-1] == 0):
            if c == "}":
                braces.pop()
            i += 1
            while i < n and src[i] != "`":
                if src[i] == "\\":
                    i += 2
                elif src.startswith("${", i):
                    braces.append(0)
                    i += 2
                    break
                else:
                    i += 1
            else:
                i += 1
                prev = "str"
            if braces and src[i - 2:i] == "${":
                prev = "{"
            continue
        if c == "/" and (prev == "" or prev in REGEX_AFTER_PUNCT or prev in REGEX_AFTER_WORDS):
            i += 1
            in_class = False
            while i < n:
                ch = src[i]
                if ch == "\\":
                    i += 2
                    continue
                if ch == "[":
                    in_class = True
                elif ch == "]":
                    in_class = False
                elif (ch == "/" and not in_class) or ch == "\n":
                    break
                i += 1
            i += 1
            while i < n and (src[i].isalnum() or src[i] == "_"):
                i += 1
            prev = "regex"
            continue
        m = re.compile(r"[A-Za-z0-9_$]+").match(src, i)
        if m:
            prev = m.group(0)
            i = m.end()
            continue
        if c == "{" and braces:
            braces[-1] += 1
        elif c == "}" and braces:
            braces[-1] -= 1
        prev = c
        i += 1


def css_comments(src):
    """Yield (offset, text) for each comment in CSS source."""
    i, n = 0, len(src)
    while i < n:
        c = src[i]
        if c in "'\"":
            i += 1
            while i < n and src[i] != c and src[i] != "\n":
                i += 2 if src[i] == "\\" else 1
            i += 1
            continue
        if src.startswith("/*", i):
            end = src.find("*/", i + 2)
            end = n if end < 0 else end + 2
            yield i, src[i:end]
            i = end
            continue
        i += 1


def leb128(b, i):
    value = shift = 0
    while True:
        byte = b[i]
        i += 1
        value |= (byte & 0x7F) << shift
        shift += 7
        if byte < 0x80:
            return value, i


def wasm_custom_sections(b):
    """Return the names of a wasm module's custom sections, in order."""
    if b[:4] != b"\0asm":
        raise ValueError("not a wasm module")
    names, i = [], 8
    while i < len(b):
        sid = b[i]
        size, body = leb128(b, i + 1)
        if sid == 0:
            length, at = leb128(b, body)
            names.append(b[at:at + length].decode("utf-8", "replace"))
        i = body + size
    return names


def line_of(text, offset):
    return text.count("\n", 0, offset) + 1


def short(text):
    text = " ".join(text.split())
    return text if len(text) <= 70 else text[:67] + "..."


def check_file(path, rel):
    problems = []
    data = Path(path).read_bytes()
    if b"sourceMappingURL" in data:
        problems.append(f"{rel}: sourceMappingURL")
    if rel.endswith(".wasm"):
        for needle in WASM_NEEDLES:
            count = data.count(needle)
            if count:
                problems.append(f"{rel}: {count} x {needle.decode()} (a build-machine path)")
        for name in wasm_custom_sections(data):
            if name in WASM_SECTIONS:
                problems.append(f"{rel}: a `{name}` custom section")
        return problems
    lower = rel.lower()
    if rel == NOTICES:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as e:
            return problems + [f"{rel}: not UTF-8 ({e.reason} at byte {e.start})"]
        if not text.startswith(NOTICES_HEADER):
            problems.append(f"{rel}: doesn't open with its generated header ({NOTICES_HEADER.strip()!r})")
        for needle in NOTICE_NEEDLES:
            if needle in text:
                problems.append(f"{rel}:{line_of(text, text.find(needle))}: {needle} (a build-machine path)")
        return problems
    if lower.endswith(".txt"):
        text = data.decode("utf-8", "replace")
        for m in re.finditer(r"#", text):
            problems.append(f"{rel}:{line_of(text, m.start())}: '#' in a text file (a robots.txt comment)")
        return problems
    if lower.endswith(BINARY):
        return problems
    if not lower.endswith(HTML_LIKE + (".css", ".js", ".mjs")):
        problems.append(f"{rel}: a file of a type no rule reads: give it a rule, or name it in BINARY")
        return problems
    text = data.decode("utf-8", "replace")
    if lower.endswith(HTML_LIKE):
        for m in re.finditer(r"<!--", text):
            end = text.find("-->", m.start())
            body = text[m.start():(len(text) if end < 0 else end + 3)]
            problems.append(f"{rel}:{line_of(text, m.start())}: HTML comment: {short(body)}")
    if lower.endswith(".html"):
        for m in re.finditer(r"<(script|style)\b([^>]*)>(.*?)</\1\s*>", text, re.DOTALL | re.IGNORECASE):
            tag, attrs, body = m.group(1).lower(), m.group(2), m.group(3)
            if tag == "script" and re.search(r"\bsrc\s*=", attrs, re.IGNORECASE):
                continue
            if tag == "script" and re.search(r"\btype\s*=\s*[\"']?application/(ld\+)?json", attrs, re.IGNORECASE):
                continue
            scan = js_comments if tag == "script" else css_comments
            for off, comment in scan(body):
                at = m.start(3) + off
                problems.append(f"{rel}:{line_of(text, at)}: comment in an inline <{tag}>: {short(comment)}")
    elif lower.endswith(".css"):
        for off, comment in css_comments(text):
            problems.append(f"{rel}:{line_of(text, off)}: CSS comment: {short(comment)}")
    elif lower.endswith((".js", ".mjs")):
        for off, comment in js_comments(text):
            problems.append(f"{rel}:{line_of(text, off)}: JS comment: {short(comment)}")
    return problems


def main(argv):
    if len(argv) != 2 or not os.path.isdir(argv[1]):
        print("usage: check_dist.py <dir>", file=sys.stderr)
        return 2
    root = argv[1]
    problems, checked = [], 0
    for base, dirs, files in os.walk(root):
        dirs.sort()
        for name in sorted(files):
            path = os.path.join(base, name)
            rel = os.path.relpath(path, root)
            checked += 1
            problems += check_file(path, rel)
    names = [os.path.relpath(os.path.join(b, f), root) for b, _, fs in os.walk(root) for f in fs]
    for required in REQUIRED_FILES:
        if required not in names:
            problems.append(f"{required}: missing (a release build always holds it)")
    for suffix in REQUIRED_SUFFIXES:
        if not any(n.endswith(suffix) for n in names):
            problems.append(f"no {suffix} file (a release build always holds one)")
    for p in problems:
        print(f"check_dist: FAIL {p}")
    if problems:
        print(f"CHECK_DIST: FAIL ({len(problems)} problems in {checked} files)")
        return 1
    print(f"CHECK_DIST: PASS ({checked} files)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

"""refresh_upstream.dump writes TOML that reads back to the same entries, whatever a string holds.

    python3 -I -m unittest discover -s tools/notices -p 'test_*.py'
"""
import os
import sys
import tomllib
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import refresh_upstream

HEADER = "# upstream.toml's header\n# a second line"
BASE = {
    "name": "some-crate",
    "version": "1.2.3",
    "license": "MIT",
    "file": "licenses/some-crate.LICENSE",
    "sha256": "0" * 64,
    "source": "https://github.com/owner/repo/blob/" + "a" * 40 + "/LICENSE",
}


class Dump(unittest.TestCase):
    def roundtrip(self, entries):
        text = refresh_upstream.dump(HEADER, entries)
        self.assertTrue(text.startswith(HEADER + "\n"))
        self.assertEqual(tomllib.loads(text)["crate"], entries)

    def test_plain(self):
        self.roundtrip([dict(BASE), dict(BASE, name="other")])

    def test_note_with_quote_backslash_newline_and_unicode(self):
        note = 'a "quoted" word, a back\\slash, a C:\\path\\, a\nnew line, a tab\t, and Dönszelmann'
        self.roundtrip([dict(BASE, note=note)])

    def test_every_control_character(self):
        # TOML allows none of these raw in a basic string except tab; DEL is the one JSON doesn't escape.
        for code in [*range(0x20), 0x7F]:
            with self.subTest(code=hex(code)):
                self.roundtrip([dict(BASE, note=f"a{chr(code)}b")])

    def test_every_field_with_quotes(self):
        self.roundtrip([{k: v + '"\\' for k, v in BASE.items()}])

    def test_the_committed_file_reads_back(self):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "upstream.toml")
        text = Path(path).read_text(encoding="utf-8")
        entries = tomllib.loads(text)["crate"]
        header = text.split("[[crate]]", 1)[0].rstrip("\n")
        self.assertEqual(tomllib.loads(refresh_upstream.dump(header, entries))["crate"], entries)


if __name__ == "__main__":
    unittest.main()

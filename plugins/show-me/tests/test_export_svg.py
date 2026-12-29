"""export_svg.py must never overwrite the file it reads.

Run: python3 -m unittest discover -s plugins/show-me/tests
"""

import hashlib
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "skills/show-me/scripts/export_svg.py"
SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 20">'
       '<rect width="40" height="20" fill="#ffffff"/></svg>\n')


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class SourceIsNeverOverwritten(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.source = self.dir / "figure.svg"
        self.source.write_text(SVG, encoding="utf-8")
        self.before = sha(self.source)

    def run_script(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)],
                              capture_output=True, text=True, cwd=self.dir)

    def assert_refused(self, result):
        self.assertEqual(sha(self.source), self.before, "the source file changed")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("refuse to overwrite the source", result.stderr)
        self.assertIn("<out.svg>", result.stderr)

    def test_svg_source_without_output(self):
        self.assert_refused(self.run_script(self.source))

    def test_output_is_the_source(self):
        self.assert_refused(self.run_script(self.source, "./figure.svg"))

    def test_output_links_to_the_source(self):
        link = self.dir / "link.svg"
        try:
            os.symlink(self.source, link)
        except OSError:
            self.skipTest("no symlinks here")
        self.assert_refused(self.run_script(self.source, link))

    def test_svg_source_with_another_output(self):
        out = self.dir / "out.svg"
        result = self.run_script(self.source, out)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(sha(self.source), self.before, "the source file changed")
        self.assertIn("<svg", out.read_text(encoding="utf-8"))

    def test_html_source_without_output(self):
        page = self.dir / "page.html"
        page.write_text(f"<!doctype html><html><body>{SVG}</body></html>", encoding="utf-8")
        before = sha(page)
        result = self.run_script(page)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(sha(page), before, "the source file changed")
        self.assertTrue((self.dir / "page.svg").is_file())


if __name__ == "__main__":
    unittest.main()

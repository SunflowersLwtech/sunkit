"""A page that navigates away or keeps reloading must not pass: nothing was checked.

Run: python3 -m unittest discover -s plugins/show-me/tests
Needs a chrome-headless-shell in the Playwright cache; skipped without one.
"""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / "skills/show-me"
sys.path.insert(0, str(SKILL / "gates"))
import _browser  # noqa: E402

FIGURE = ('<svg viewBox="0 0 300 160" width="300" height="160" role="img" aria-label="x">'
          '<rect x="10" y="92" width="60" height="16" fill="#fff"/>'
          '<rect x="100" y="40" width="120" height="60" fill="#eee"/>'
          '<text x="{x}" y="70" font-size="12">label</text></svg>')
GOOD, OVERFLOWING = FIGURE.format(x=110), FIGURE.format(x=290)

LEAVING = {
    "meta refresh": '<meta http-equiv="refresh" content="0;url=other.html">',
    "late meta refresh": '<meta http-equiv="refresh" content="3;url=other.html">',
    "location": '<script>location.href = "other.html"</script>',
    "location.replace on load": '<script>onload = () => location.replace("other.html")</script>',
    "blocked external address": '<script>location.href = "http://127.0.0.1:9/x"</script>',
    "about:blank": '<script>onload = () => { location.href = "about:blank" }</script>',
    "away and back": '<script>if (!location.search) location.href = "bounce.html"</script>',
}
STAYING = {
    "anchor": '<script>onload = () => { location.hash = "part" }</script>',
    "meta refresh to an anchor": '<meta http-equiv="refresh" content="0;url=#part">',
    "meta refresh much later": '<meta http-equiv="refresh" content="30">',
    "one reload": '<script>if (performance.getEntriesByType("navigation")[0].type !== "reload")'
                  ' location.reload()</script>',
    "same page with a query": '<script>if (!location.search) location.search = "?v=1"</script>',
    "history.replaceState": '<script>history.replaceState(0, "", "#part")</script>',
    "frame navigates": '<iframe srcdoc="<script>location.href=\'about:blank\'</script>"></iframe>',
}
RELOADING = {
    "meta refresh every second": '<meta http-equiv="refresh" content="1">',
    "meta refresh at once": '<meta http-equiv="refresh" content="0">',
    "reload on load": '<script>onload = () => location.reload()</script>',
}


class PageNavigation(unittest.TestCase):
    def setUp(self):
        if not _browser.find_headless_shell():
            self.skipTest("no chrome-headless-shell in the Playwright cache")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.write("other.html", "", GOOD)
        self.write("bounce.html", '<script>location.href = "page%20%E5%9B%BE.html?back"</script>', GOOD)

    def write(self, name, head, body):
        path = self.dir / name
        path.write_text(f'<!doctype html><html><head><meta charset="utf-8"><title>t</title>{head}</head>'
                        f'<body><p id="part">x</p>{body}</body></html>', encoding="utf-8")
        return path

    def run_tool(self, tool, *args):
        return subprocess.run([sys.executable, str(SKILL / tool), *map(str, args)],
                              capture_output=True, text=True)

    def test_leaving_is_an_error(self):
        for name, head in LEAVING.items():
            page = self.write("page 图.html", head, OVERFLOWING)
            for args in (("gates/geometry.py", page, "--render"), ("gates/fontload.py", page, "--system-fonts")):
                with self.subTest(name, tool=args[0]):
                    result = self.run_tool(*args)
                    self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                    self.assertIn("navigated away", result.stdout)

    def test_leaving_keeps_the_existing_png(self):
        page = self.write("page.html", LEAVING["meta refresh"], GOOD)
        out = self.dir / "out.png"
        out.write_bytes(b"old")
        result = self.run_tool("scripts/export-png.py", page, out)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("navigated away", result.stderr)
        self.assertEqual(out.read_bytes(), b"old")

    def test_endless_reloading_is_an_error(self):
        for name, head in RELOADING.items():
            page = self.write("page 图.html", head, OVERFLOWING)
            for args in (("gates/geometry.py", page, "--render"), ("gates/fontload.py", page, "--system-fonts")):
                with self.subTest(name, tool=args[0]):
                    result = self.run_tool(*args)
                    self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                    self.assertIn("keeps reloading itself", result.stdout)

    def test_endless_reloading_keeps_the_existing_png(self):
        page = self.write("page.html", RELOADING["meta refresh at once"], GOOD)
        out = self.dir / "out.png"
        out.write_bytes(b"old")
        result = self.run_tool("scripts/export-png.py", page, out)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(out.read_bytes(), b"old")

    def test_slow_refresh_never_hides_a_problem(self):
        # Depending on the browser version this is checked (1) or refused (2).
        page = self.write("page.html", '<meta http-equiv="refresh" content="3">', OVERFLOWING)
        result = self.run_tool("gates/geometry.py", page, "--render")
        self.assertIn(result.returncode, (1, 2), result.stdout + result.stderr)

    def test_page_that_reloaded_once_exports_the_figure(self):
        plain = self.write("plain.html", "", GOOD)
        page = self.write("page.html", STAYING["one reload"], GOOD)
        shots = []
        for source in (plain, page):
            out = self.dir / (source.stem + ".png")
            result = self.run_tool("scripts/export-png.py", source, out)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            shots.append(out.read_bytes())
        self.assertEqual(*shots)

    def test_staying_is_fine(self):
        for name, head in STAYING.items():
            with self.subTest(name):
                page = self.write("page 图.html", head, GOOD)
                result = self.run_tool("gates/geometry.py", page, "--render")
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                if name != "frame navigates":  # frames are refused by --system-fonts itself
                    result = self.run_tool("gates/fontload.py", page, "--system-fonts")
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                page = self.write("page 图.html", head, OVERFLOWING)
                result = self.run_tool("gates/geometry.py", page, "--render")
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn("leaves the canvas", result.stdout)


if __name__ == "__main__":
    unittest.main()

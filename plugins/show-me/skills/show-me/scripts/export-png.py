#!/usr/bin/env python3
"""Export the diagram <svg> of a page to PNG via chrome-headless-shell.

Own script for the unified show-me skill (the static SVG->PNG export kept after
retiring archify/am). No playwright needed: it drives the headless shell binary
from the Playwright cache directly, with the keychain-safe flags.

    python3 scripts/export-png.py page.html out.png [--svg-id ID] [--scale 2]

Only the <svg> block is exported (page header / cards / footer are dropped by
design — see references/tooling.md D). The script injects a cleanup script that
keeps only the target svg's ancestor chain, sizes the window to the viewBox, and
lets fonts load via --virtual-time-budget. Exit 0 = PNG written, 1 = failure,
2 = environment missing (says which ring of the dependency chain is broken).
"""
from __future__ import annotations

import argparse
import glob
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

TIMEOUT_S = 90


def find_shell() -> str | None:
    patterns = [
        "~/Library/Caches/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-mac-arm64/chrome-headless-shell",
        "~/.cache/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell",
    ]
    hits: list[str] = []
    for pat in patterns:
        hits.extend(glob.glob(os.path.expanduser(pat)))
    if not hits:
        return None

    def ver(p: str) -> tuple:
        m = re.search(r"chromium_headless_shell-(\d+)", p)
        return tuple(int(x) for x in m.group(1).split(".")) if m else (0,)

    return sorted(hits, key=ver)[-1]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("page")
    ap.add_argument("out")
    ap.add_argument("--svg-id", help="id of the svg to export (default: first svg)")
    ap.add_argument("--scale", type=float, default=2.0)
    args = ap.parse_args()

    shell = find_shell()
    if not shell:
        print("ENV MISSING: no chrome-headless-shell in the Playwright cache "
              "(~/Library/Caches/ms-playwright or ~/.cache/ms-playwright). "
              "See references/tooling.md A/C — report which ring is broken; "
              "do not hand over HTML as PNG.", file=sys.stderr)
        return 2

    page = Path(args.page).resolve()
    html = page.read_text(encoding="utf-8")
    sel = f"document.getElementById({args.svg_id!r})" if args.svg_id else "document.querySelector('svg')"
    inject = """<script>
document.addEventListener('DOMContentLoaded', () => {
  const svg = SEL;
  if (!svg) { document.title = 'SVG-NOT-FOUND'; return; }
  let node = svg;
  while (node && node !== document.body) {
    const parent = node.parentElement;
    for (const sib of Array.from(parent.children)) if (sib !== node) sib.remove();
    node = parent;
  }
  document.body.style.margin = '0'; document.body.style.padding = '0';
  const vb = (svg.getAttribute('viewBox') || '').split(/[\\s,]+/).map(Number);
  if (vb.length === 4 && vb[2] > 0) {
    svg.style.width = vb[2] + 'px'; svg.style.height = vb[3] + 'px';
    svg.style.minWidth = '0'; svg.style.maxWidth = 'none';
    document.title = 'SIZE:' + vb[2] + 'x' + vb[3];
  }
});
</script>""".replace("SEL", sel)
    html = html.replace("</body>", inject + "</body>", 1) if "</body>" in html else html + inject

    with tempfile.TemporaryDirectory() as td:
        staged = Path(td) / "page.html"
        staged.write_text(html, encoding="utf-8")
        # First pass: read the viewBox size the cleanup script reports.
        probe = subprocess.run(
            [shell, "--use-mock-keychain", "--password-store=basic", "--no-sandbox",
             "--headless", "--disable-gpu", "--dump-dom", "--virtual-time-budget=8000",
             f"file://{staged}"],
            capture_output=True, text=True, timeout=TIMEOUT_S)
        m = re.search(r"<title>SIZE:(\d+)x(\d+)</title>", probe.stdout)
        if "SVG-NOT-FOUND" in probe.stdout:
            print(f"FAIL: svg not found ({args.svg_id or 'first svg'})", file=sys.stderr)
            return 1
        w, h = (int(m.group(1)), int(m.group(2))) if m else (1200, 800)
        out = Path(args.out).resolve()
        cmd = [shell, "--use-mock-keychain", "--password-store=basic", "--no-sandbox",
               "--headless", "--disable-gpu", "--hide-scrollbars",
               f"--screenshot={out}", f"--window-size={w},{h}",
               f"--force-device-scale-factor={args.scale:g}",
               "--virtual-time-budget=8000", f"file://{staged}"]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=TIMEOUT_S)
        except subprocess.TimeoutExpired:
            print(f"FAIL: headless shell timed out after {TIMEOUT_S}s — "
                  "switch to the fallback ring, do not retry the same command "
                  "(references/tooling.md A).", file=sys.stderr)
            return 1
        if not out.exists() or out.stat().st_size == 0:
            print(f"FAIL: no PNG written (exit {r.returncode}). stderr tail:\n"
                  + "\n".join(r.stderr.splitlines()[-5:]), file=sys.stderr)
            return 1
        print(f"✓ {out} ({w}x{h} viewBox, scale {args.scale:g}, {out.stat().st_size} bytes)")
        print("Reminder: check document.fonts loaded entries (gates/fontload.py) "
              "and look at the PNG before handing it over.")
        return 0


if __name__ == "__main__":
    sys.exit(main())
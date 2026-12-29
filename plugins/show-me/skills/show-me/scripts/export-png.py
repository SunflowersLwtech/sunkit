#!/usr/bin/env python3
"""Export the diagram <svg> of a page to PNG via chrome-headless-shell.

Own script for the unified show-me skill (the static SVG->PNG export kept after
retiring archify/am). No playwright needed: gates/_browser.py drives the headless
shell binary from the Playwright cache directly.

    python3 scripts/export-png.py page.html out.png [--svg-id ID] [--scale 2] [--allow-network]

Only the <svg> block is exported (page header / cards / footer are dropped by
design — see references/tooling.md D). The page is opened as is; then everything
but the target svg's ancestor chain is removed and the svg is pinned to the
corner of a window the size of its viewBox.

The PNG is written to a temporary file next to the target and moved into place
only when it is complete, so an old file is never mistaken for a new export.

The page's scripts run, so do not use it on untrusted HTML. External requests
are blocked unless --allow-network is given; a page that links Google Fonts
needs the flag, otherwise the PNG shows fallback fonts (a warning says so).

Exit 0 = PNG written, 1 = failure (nothing written, an existing file is left
alone), 2 = environment missing.
"""
from __future__ import annotations

import argparse
import math
import os
import struct
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "gates"))
import _browser  # noqa: E402

ISOLATE = """(id) => {
  const svg = id ? document.getElementById(id) : document.querySelector('svg');
  if (!svg || svg.localName !== 'svg') return {error: 'svg not found (' + (id || 'first svg') + ')'};
  const set = (el, css) => {
    for (const [k, v] of Object.entries(css)) el.style.setProperty(k, v, 'important');
  };
  // Ancestors stay (they carry inherited styles) but must not move, scale or clip
  // the svg: a default <figure> margin alone shifts it 40px right and 16px down.
  let node = svg;
  while (node && node !== document.body && node.parentElement) {
    const parent = node.parentElement;
    for (const sib of Array.from(parent.children)) if (sib !== node) sib.remove();
    node = parent;
    set(node, {position: 'static', overflow: 'visible', transform: 'none', translate: 'none',
               rotate: 'none', scale: 'none', zoom: '1', filter: 'none', 'backdrop-filter': 'none',
               perspective: 'none', contain: 'none', 'container-type': 'normal',
               'will-change': 'auto', 'clip-path': 'none', margin: '0', padding: '0'});
  }
  set(document.documentElement, {zoom: '1', transform: 'none', margin: '0', padding: '0'});
  const vb = (svg.getAttribute('viewBox') || '').trim().split(/[\\s,]+/).map(Number);
  const box = svg.getBoundingClientRect();
  const [w, h] = vb.length === 4 && vb[2] > 0 && vb[3] > 0 ? [vb[2], vb[3]] : [box.width, box.height];
  set(svg, {position: 'absolute', left: '0', top: '0', right: 'auto', bottom: 'auto', zoom: '1',
            margin: '0', padding: '0', border: '0', transform: 'none',
            width: w + 'px', height: h + 'px', 'min-width': '0', 'min-height': '0',
            'max-width': 'none', 'max-height': 'none'});
  window.scrollTo(0, 0);
  const r = svg.getBoundingClientRect();
  if (!(Math.abs(r.width - w) < 1 && Math.abs(r.height - h) < 1 && Math.abs(r.x) < 1 && Math.abs(r.y) < 1 && w > 0))
    return {error: 'the svg is not displayed (hidden parent, closed <details>?) or cannot be laid out at '
                   + w + 'x' + h + ' (got ' + r.width + 'x' + r.height + ' at ' + r.x + ',' + r.y + ')'};
  return {w, h};
}"""


def png_size(data: bytes) -> tuple[int, int] | None:
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[-8:-4] != b"IEND":
        return None
    return struct.unpack(">II", data[16:24])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("page")
    ap.add_argument("out")
    ap.add_argument("--svg-id", help="id of the svg to export (default: first svg)")
    ap.add_argument("--scale", type=float, default=2.0)
    ap.add_argument("--allow-network", action="store_true",
                    help="let the page make external requests (webfonts, images)")
    args = ap.parse_args()

    def fail(text: str) -> int:
        print(f"FAIL: {text}", file=sys.stderr)
        return 1

    page = Path(args.page)
    if not page.is_file():
        return fail(f"page not found: {page}")
    out = Path(args.out).resolve()
    if out.is_dir():
        return fail(f"{out} is a directory")
    if out.exists() and not os.access(out, os.W_OK):
        return fail(f"{out} is read-only; it was left as it is")
    try:
        with _browser.Page(page, allow_network=args.allow_network) as tab:
            size = tab.evaluate(ISOLATE, args.svg_id)
            if "error" in size:
                return fail(size["error"])
            w, h = math.ceil(size["w"]), math.ceil(size["h"])
            data = tab.screenshot(w, h, args.scale)
            notice = tab.network_notice()
    except _browser.BrowserMissing as exc:
        print(f"ENV MISSING: {exc} See references/tooling.md A/C — report which ring is broken;"
              " do not hand over HTML as PNG.", file=sys.stderr)
        return 2
    except (_browser.BrowserError, OSError) as exc:
        return fail(f"{exc} No PNG written; do not just retry the same command (references/tooling.md A).")
    got, want = png_size(data), (w * args.scale, h * args.scale)
    if got is None or abs(got[0] - want[0]) > 1 or abs(got[1] - want[1]) > 1:
        return fail(f"the browser returned {got or 'no valid PNG'}, expected {want[0]:g}x{want[1]:g};"
                    " the svg may be too large, try a smaller --scale")
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(prefix=f".{out.name}.", suffix=".tmp", dir=out.parent)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        umask = os.umask(0)
        os.umask(umask)
        os.chmod(tmp, out.stat().st_mode & 0o777 if out.exists() else 0o666 & ~umask)
        os.replace(tmp, out)
    except OSError as exc:
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)
        return fail(f"cannot write {out}: {exc}")
    if notice:
        print(f"WARNING: {notice}", file=sys.stderr)
    print(f"✓ {out} ({w}x{h} viewBox, scale {args.scale:g}, {len(data)} bytes)")
    print("Reminder: check document.fonts loaded entries (gates/fontload.py) "
          "and look at the PNG before handing it over.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

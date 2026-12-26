#!/usr/bin/env python3
"""Font-load gate for show-me pages: verify webfonts ACTUALLY loaded.

Adapted from diagram-design (MIT, Cathryn Lavery) gate discipline; the font
probe itself implements show-me tooling.md section C. Key decisions:

* Drives the Playwright-cached chrome-headless-shell directly (newest build;
  mac-arm64 path first, linux64 fallback), ALWAYS with --use-mock-keychain
  --password-store=basic so no keychain prompt pops up.
* Injects a probe into a page copy that iterates document.fonts and writes
  every entry's family+weight+status into <pre id="__gate_fontload__">,
  retrieved via --dump-dom --virtual-time-budget=8000 under a 90s timeout.
  It NEVER uses document.fonts.check(): check() returns true for families
  that do not exist (fallback renders) and false for weights that did load -
  it lies in both directions (tooling.md C).
* A Google Fonts link declares families/weights; any declared family with no
  status==='loaded' entry => FAIL. --expect "Family:400,600" weights missing
  from the loaded set => FAIL.
* Any external font link => WARNING for readers in mainland China (the
  Google Fonts host can hang; use the system CJK font stack instead).
  Warnings are printed but do not by themselves fail the gate.
* No webfont declarations and no --expect => RULE NOT APPLICABLE, stated
  explicitly (a system-font page is a legitimate construction, but the gate
  verified nothing about font loading).
* Missing headless binary => exit 2 with what is missing.

Exit codes: 0 = pass (or explicit N/A), 1 = findings, 2 = usage/env error.

Usage: python3 fontload.py page.html [--expect "Noto Sans SC:400,600"]
"""

from __future__ import annotations

import argparse
import glob
import html as html_mod
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import unquote_plus, urlparse, parse_qs

PROBE = """
<script>
(function(){
  function collect(){
    var entries = [];
    document.fonts.forEach(function(f){
      entries.push({family: f.family, weight: String(f.weight), status: f.status});
    });
    var pre = document.createElement('pre');
    pre.id = '__gate_fontload__';
    pre.textContent = JSON.stringify(entries);
    document.body.appendChild(pre);
  }
  function run(){
    if (document.fonts && document.fonts.ready && document.fonts.ready.then){
      document.fonts.ready.then(collect, collect);
    } else { collect(); }
  }
  if (document.readyState === 'complete') run();
  else window.addEventListener('load', run);
})();
</script>
"""


def find_headless_shell() -> Path | None:
    patterns = [
        os.path.expanduser(
            "~/Library/Caches/ms-playwright/chromium_headless_shell-*/"
            "chrome-headless-shell-mac-arm64/chrome-headless-shell"
        ),
        os.path.expanduser(
            "~/.cache/ms-playwright/chromium_headless_shell-*/"
            "chrome-headless-shell-linux64/chrome-headless-shell"
        ),
    ]
    for pattern in patterns:
        candidates = []
        for p in glob.glob(pattern):
            m = re.search(r"chromium_headless_shell-(\d+)", p)
            if m and os.access(p, os.X_OK):
                candidates.append((int(m.group(1)), p))
        if candidates:
            return Path(max(candidates)[1])
    return None


def run_probe(page: Path, binary: Path) -> list[dict]:
    source = page.read_text(encoding="utf-8")
    if re.search(r"</body>", source, re.IGNORECASE):
        injected = re.sub(r"</body>", PROBE + "</body>", source, count=1, flags=re.IGNORECASE)
    else:
        injected = source + PROBE
    with tempfile.TemporaryDirectory(prefix="show-me-fontload-") as tmp:
        copy = Path(tmp) / "probe.html"
        copy.write_text(injected, encoding="utf-8")
        cmd = [
            str(binary),
            "--use-mock-keychain", "--password-store=basic",
            "--disable-gpu", "--no-first-run", "--no-default-browser-check",
            # --user-data-dir must use the =form (two-argument form makes the
            # headless shell treat the path as a second URL -> "Multiple targets").
            f"--user-data-dir={Path(tmp) / 'profile'}",
            "--dump-dom", "--virtual-time-budget=8000",
            copy.as_uri(),
        ]
        if sys.platform.startswith("linux"):
            cmd.insert(1, "--no-sandbox")
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
        except subprocess.TimeoutExpired:
            raise RuntimeError("headless shell timed out after 90s (hung external font link?)")
        match = re.search(r'<pre id="__gate_fontload__">(.*?)</pre>', proc.stdout, re.DOTALL)
        if not match:
            raise RuntimeError(
                "font probe returned no <pre id=__gate_fontload__> "
                f"(exit {proc.returncode}; stderr tail: {proc.stderr[-300:].strip()!r})"
            )
        return json.loads(html_mod.unescape(match.group(1)))


def norm_family(name: str) -> str:
    return name.strip().strip("'\"").casefold()


def declared_google_fonts(source: str):
    """Return (list of (family, [weights], line), has_external_font_link)."""
    declarations = []
    external = False
    for m in re.finditer(r"<link\b[^>]*>", source, re.IGNORECASE):
        tag = m.group(0)
        href_m = re.search(r'href\s*=\s*"([^"]*)"', tag)
        if not href_m:
            continue
        href = html_mod.unescape(href_m.group(1))
        parsed = urlparse(href)
        if parsed.hostname and parsed.hostname.casefold() == "fonts.googleapis.com":
            external = True
            line = source.count("\n", 0, m.start()) + 1
            query = parse_qs(parsed.query)
            for fam in query.get("family", []):
                # css2: Family+Name:wght@400;600 ; css: Family+Name:400,600
                name, _, spec = fam.partition(":")
                name = unquote_plus(name)
                weights = []
                spec = spec.replace("wght@", "")
                for token in re.split(r"[;,]", spec):
                    token = token.strip()
                    if re.fullmatch(r"\d{3}", token):
                        weights.append(token)
                declarations.append((name, weights, line))
        elif parsed.scheme in ("http", "https"):
            rel_m = re.search(r'rel\s*=\s*"([^"]*)"', tag)
            rel = (rel_m.group(1) if rel_m else "").casefold()
            if "stylesheet" in rel or "preload" in rel:
                external = True  # remote stylesheet/preload may carry fonts
    if re.search(r"@font-face[^}]*src\s*:[^}]*url\(\s*['\"]?https?://", source, re.IGNORECASE | re.DOTALL):
        external = True
    return declarations, external


def parse_expect(specs: list[str]):
    out = []
    for spec in specs:
        for part in spec.split(";"):
            part = part.strip()
            if not part:
                continue
            name, _, weights = part.partition(":")
            ws = [w.strip() for w in weights.split(",") if w.strip()]
            if not ws:
                ws = ["400"]
            out.append((name.strip(), ws))
    return out


def weight_loaded(loaded: list[dict], family: str, weight: str) -> bool:
    want = norm_family(family)
    for entry in loaded:
        if norm_family(entry["family"]) != want:
            continue
        w = entry["weight"].strip()
        m = re.fullmatch(r"(\d{3})\s+(\d{3})", w)  # variable font range
        if m:
            if int(m.group(1)) <= int(weight) <= int(m.group(2)):
                return True
        elif w == weight:
            return True
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description="show-me font-load gate")
    parser.add_argument("file")
    parser.add_argument("--expect", action="append", default=[],
                        help='e.g. "Noto Sans SC:400,600"; repeatable, ";" separates families')
    args = parser.parse_args()
    page = Path(args.file)
    if not page.is_file():
        print(f"ERROR: file not found: {page}")
        return 2
    source = page.read_text(encoding="utf-8")
    where = page.name
    declarations, external = declared_google_fonts(source)
    expectations = parse_expect(args.expect)
    has_fontface = bool(re.search(r"@font-face", source, re.IGNORECASE))

    if not declarations and not expectations and not has_fontface:
        print(f"{where}: RULE NOT APPLICABLE - no webfont declarations (Google Fonts link /"
              f" @font-face) and no --expect; font loading was not verified."
              f" System-font pages are legitimate, but this gate checked 0 fonts.")
        print(f"Summary: {where}: 0 declaration(s), 0 expectation(s), 0 loaded entries checked.")
        return 0

    binary = find_headless_shell()
    if binary is None:
        print("ERROR: font-load gate needs chrome-headless-shell; none found under"
              " ~/Library/Caches/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-mac-arm64/"
              " or ~/.cache/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-linux64/."
              " Install it with: python -m playwright install chromium-headless-shell")
        return 2
    try:
        entries = run_probe(page, binary)
    except (RuntimeError, json.JSONDecodeError, OSError) as exc:
        print(f"ERROR: font probe failed: {exc}")
        return 2
    loaded = [e for e in entries if e.get("status") == "loaded"]
    print(f"document.fonts: {len(entries)} entry(s), {len(loaded)} with status=loaded:")
    for e in loaded:
        print(f"  - {e['family']} weight={e['weight']} status=loaded")
    rest: dict[tuple, int] = {}
    for e in entries:
        if e.get("status") != "loaded":
            key = (e["family"], e["weight"], e.get("status", "?"))
            rest[key] = rest.get(key, 0) + 1
    for (family, weight, status), count in sorted(rest.items()):
        print(f"  - {family} weight={weight} status={status} x{count} (not loaded)")

    findings: list[str] = []
    warnings: list[str] = []
    checks = 0
    for family, weights, line in declarations:
        checks += 1
        if not any(norm_family(e["family"]) == norm_family(family) for e in loaded):
            findings.append(
                f"{where}:{line}: Google Fonts declares {family!r} but no document.fonts entry"
                f" for it has status=loaded - the font did NOT load (network blocked? wrong URL?)"
            )
        else:
            for w in weights:
                checks += 1
                if not weight_loaded(loaded, family, w):
                    findings.append(
                        f"{where}:{line}: Google Fonts declares {family!r} weight {w} but that"
                        f" weight is not in the loaded set"
                    )
    for family, weights in expectations:
        for w in weights:
            checks += 1
            if not weight_loaded(loaded, family, w):
                findings.append(
                    f"{where}: --expect {family!r} weight {w} is missing from the loaded set"
                )
    if external:
        warnings.append(
            f"{where}: WARNING page links external fonts - readers in mainland China may hang"
            f" on fonts.googleapis.com; delete the link and use the system CJK font stack"
            f" (PingFang SC / Microsoft YaHei / Source Han) for that audience"
        )
    for item in findings + warnings:
        print(item)
    print(
        f"Summary: {where}: {len(declarations)} declaration(s), {len(expectations)} expectation(s),"
        f" {checks} check(s) against {len(loaded)} loaded entr(ies);"
        f" {len(findings)} finding(s), {len(warnings)} warning(s)."
    )
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
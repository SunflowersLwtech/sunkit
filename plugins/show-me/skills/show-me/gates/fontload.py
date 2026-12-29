#!/usr/bin/env python3
"""Font-load gate for show-me pages: verify webfonts ACTUALLY loaded.

Adapted from diagram-design (MIT, Cathryn Lavery) gate discipline; the font
probe itself implements show-me tooling.md section C. Key decisions:

* The verdict comes from the browser, not from matching the source: the page is
  opened in the headless shell and the gate reads which fonts and stylesheets
  it requested, which failed, and what document.fonts registered.
  It NEVER uses document.fonts.check(): check() returns true for families
  that do not exist (fallback renders) and false for weights that did load -
  it lies in both directions.
* A browser only fetches the families, weights and subsets the page uses, so a
  declared face it never asked for is fine. A face it asked for and did not get
  (status 'error', or a font / stylesheet request that failed) => FAIL.
  Webfonts declared but none used at all => FAIL, nothing was verified.
* --expect "Family:400,600": those weights must be loaded.
* External requests are blocked by default. A page that links Google Fonts then
  FAILS with a hint; --allow-network lets the page fetch them.
* Zero checks is not a pass by default. No webfonts and no --expect =>
  RULE NOT APPLICABLE, exit 1. A page that uses system fonts on purpose says so
  with --system-fonts. The flag never skips a check, and it is refused when the
  page has any stylesheet link, @import or frame: fonts may come from there.
* Any external font or stylesheet => WARNING for readers in mainland China (the
  Google Fonts host can hang; use the system CJK font stack instead).
* The page's own scripts run in the browser: do not point this at untrusted HTML.

Exit codes: 0 = pass, 1 = findings or RULE NOT APPLICABLE, 2 = usage/env error.

Usage: python3 fontload.py page.html [--expect "Noto Sans SC:400,600"] [--system-fonts] [--allow-network]
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _browser  # noqa: E402

PROBE = """() => {
  const faces = [];
  document.fonts.forEach(f => faces.push({family: f.family, weight: String(f.weight), status: f.status}));
  const sources = [];
  for (const el of document.querySelectorAll('link')) {
    const rel = (el.getAttribute('rel') || '').toLowerCase().split(/\\s+/);
    const href = el.getAttribute('href') || '';
    if (rel.includes('stylesheet') && !/^\\s*data:/i.test(href)) sources.push('stylesheet link ' + href);
  }
  const walk = sheet => {
    let rules = [];
    try { rules = sheet.cssRules; } catch (e) { return; }
    for (const r of rules) if (r instanceof CSSImportRule) {
      if (!/^\\s*data:/i.test(r.href || '')) sources.push('@import ' + r.href);
      if (r.styleSheet) walk(r.styleSheet);
    }
  };
  for (const s of document.styleSheets) walk(s);
  for (const el of document.querySelectorAll('iframe,frame,object,embed')) sources.push('<' + el.localName + '>');
  return {faces, sources};
}"""


def norm_family(name: str) -> str:
    return name.strip().strip("'\"").casefold()


def norm_weight(weight: str) -> str:
    return {"normal": "400", "bold": "700"}.get(weight.strip().lower(), weight.strip())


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
        m = re.fullmatch(r"(\d+)\s+(\d+)", entry["weight"].strip())  # variable font range
        if m:
            if int(m.group(1)) <= int(weight) <= int(m.group(2)):
                return True
        elif norm_weight(entry["weight"]) == norm_weight(weight):
            return True
    return False


def short(url: str) -> str:
    return url if len(url) <= 100 else url[:97] + "..."


def main() -> int:
    parser = argparse.ArgumentParser(description="show-me font-load gate")
    parser.add_argument("file")
    parser.add_argument("--expect", action="append", default=[],
                        help='e.g. "Noto Sans SC:400,600"; repeatable, ";" separates families')
    parser.add_argument("--system-fonts", action="store_true",
                        help="the page uses system fonts only, on purpose; declared webfonts are still checked")
    parser.add_argument("--allow-network", action="store_true",
                        help="let the page make external requests (needed for Google Fonts links)")
    args = parser.parse_args()
    page = Path(args.file)
    if not page.is_file():
        print(f"ERROR: file not found: {page}")
        return 2
    where = page.name
    expectations = parse_expect(args.expect)
    try:
        with _browser.Page(page, allow_network=args.allow_network) as tab:
            seen = tab.evaluate(PROBE)
            requests = [r for r in tab.requests.values() if r["type"] in ("Font", "Stylesheet")]
    except (_browser.BrowserError, OSError) as exc:
        print(f"ERROR: font probe failed: {exc}")
        return 2

    entries = seen["faces"]
    loaded = [e for e in entries if e["status"] == "loaded"]
    print(f"document.fonts: {len(entries)} entry(s), {len(loaded)} with status=loaded:")
    for e in loaded:
        print(f"  - {e['family']} weight={e['weight']} status=loaded")
    rest: dict[tuple, int] = {}
    for e in entries:
        if e["status"] != "loaded":
            key = (e["family"], e["weight"], e["status"])
            rest[key] = rest.get(key, 0) + 1
    for (family, weight, status), count in sorted(rest.items()):
        note = "not used by the page" if status == "unloaded" else "not loaded"
        print(f"  - {family} weight={weight} status={status} x{count} ({note})")

    findings: list[str] = []
    checks = len(loaded)
    for family, weight, status in sorted(rest):
        if status != "unloaded":
            checks += 1
            findings.append(f"{where}: font {family!r} weight {weight} has status={status}"
                            f" - the page uses it and it did NOT load")
    for r in requests:
        checks += 1
        if not r["failed"]:
            continue
        external = urlsplit(r["url"]).scheme in _browser.EXTERNAL_SCHEMES
        if external and not args.allow_network:
            why = "blocked, external requests are off by default; add --allow-network to check it"
        else:
            why = f"did NOT load ({r['failed']})"
        findings.append(f"{where}: {r['type'].lower()} {short(r['url'])}: {why}")
    for family, weights in expectations:
        for w in weights:
            checks += 1
            if not weight_loaded(loaded, family, w):
                findings.append(f"{where}: --expect {family!r} weight {w} is missing from the loaded set")
    if entries and not loaded and not findings:
        findings.append(f"{where}: the page declares webfonts but uses none of them"
                        f" - nothing was verified (misspelled font-family?)")
    if args.system_fonts:
        sources = list(dict.fromkeys(seen["sources"] + [
            "stylesheet " + r["url"] for r in requests
            if r["type"] == "Stylesheet" and not r["url"].lower().startswith("data:")]))
        for source in sources:
            findings.append(f"{where}: --system-fonts does not apply: the page has {short(source)},"
                            f" which can bring in fonts - inline it or drop the flag")

    not_applicable = False
    if not entries and not expectations and not findings:
        if args.system_fonts:
            print(f"{where}: system fonts only (--system-fonts): the browser requested no font or"
                  f" stylesheet and registered no webfont")
        else:
            not_applicable = True
            print(f"{where}: RULE NOT APPLICABLE - no fonts to check: the browser registered no webfont"
                  f" and there is no --expect."
                  f" If the page uses system fonts only, on purpose, add --system-fonts."
                  f" (没有可检查的字体；确实只用系统字体就加 --system-fonts)")
    warnings = []
    if any(urlsplit(r["url"]).scheme in _browser.EXTERNAL_SCHEMES for r in requests):
        warnings.append(
            f"{where}: WARNING page links external fonts - readers in mainland China may hang"
            f" on fonts.googleapis.com; delete the link and use the system CJK font stack"
            f" (PingFang SC / Microsoft YaHei / Source Han) for that audience"
        )
    for item in findings + warnings:
        print(item)
    print(
        f"Summary: {where}: {len(entries)} registered face(s), {len(loaded)} loaded,"
        f" {len(requests)} font/stylesheet request(s), {len(expectations)} expectation(s),"
        f" {checks} check(s); {len(findings)} finding(s), {len(warnings)} warning(s)."
    )
    return 1 if findings or not_applicable else 0


if __name__ == "__main__":
    sys.exit(main())

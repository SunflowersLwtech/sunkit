#!/usr/bin/env python3
"""Single-file safety + a11y gate for show-me pages.

Adapted from diagram-design (MIT, Cathryn Lavery),
skills/diagram-design/scripts/self_check.py. Changes from the original:

* Local references are now FORBIDDEN: src/href/xlink:href (and the original
  poster/srcset/action/formaction set) pointing at a relative path or file://
  is a finding; page-internal #anchors stay allowed. The original allowed
  local paths.
* The approved Google Fonts /css2 stylesheet is downgraded from silent pass
  to WARNING (documented intentional construction; readers in mainland China
  should delete it and use the system CJK font stack). preconnect /
  dns-prefetch to fonts.googleapis.com / fonts.gstatic.com get the same
  WARNING instead of the original FAIL (tooling.md A-5: non-blocking font
  loading markup is intentional, not a defect).
* Inline <script> is allowed (the original required the one canonical motion
  controller from template-motion.html; show-me has no such template, so the
  motion contract and controller-identity checks are removed). External
  script src remains forbidden; on* executable attributes and srcdoc remain
  forbidden; base/embed/object/iframe remain forbidden.
* CSS url(): data: URIs and #fragments allowed, everything else (remote or
  local) is a finding. @import and image-set() remain forbidden.
* a11y contract kept from the original check_svgs: role=img, <title> first
  child, non-empty title+desc with diagram-prefixed IDs, aria-labelledby
  naming title then desc, no duplicate naming IDs, at least one accessible
  (non-aria-hidden) SVG. Addition: a non-empty aria-label satisfies the
  naming requirement in place of title/desc/aria-labelledby.
* Findings carry line numbers. Summary reports how many references, SVGs,
  styles and scripts were checked. Warnings are printed but do not fail.

Exit codes: 0 = pass, 1 = findings, 2 = usage/env error.

Usage: python3 selfcontained.py page.html
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse

CSS_ESCAPE_RE = re.compile(r"\\(?:([0-9a-fA-F]{1,6})[ \t\r\n\f]?|(.))", re.DOTALL)
CSS_IMPORT_RE = re.compile(r"@import\b", re.IGNORECASE)
CSS_URL_RE = re.compile(r"url\(\s*([^)]+?)\s*\)", re.IGNORECASE)
CSS_IMAGE_SET_RE = re.compile(r"(?:-webkit-)?image-set\s*\(", re.IGNORECASE)
CSS_REMOTE_RE = re.compile(r"(?:https?:)?//", re.IGNORECASE)
CSS_REFERENCE_ATTRS = {
    "style", "fill", "stroke", "filter", "clip-path", "mask", "marker",
    "marker-start", "marker-mid", "marker-end", "cursor",
}
REFERENCE_ATTRS = {"src", "href", "xlink:href", "poster", "srcset", "action", "formaction"}
FONT_HOSTS = {"fonts.googleapis.com", "fonts.gstatic.com"}


class PageParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.svgs = []
        self.ids = Counter()
        self.unsafe = []          # (line, message)
        self.references = []      # (line, tag, rel, value)
        self.styles = []
        self.css_attributes = []
        self.scripts = []         # (line, attrs)
        self._svg_depth = 0
        self._current_svg = None
        self._capture = None
        self._in_style = False

    def handle_starttag(self, tag, attrs):
        tag = tag.casefold()
        line = self.getpos()[0]
        normalized = [(k.casefold(), v or "") for k, v in attrs]
        data = {}
        for k, v in normalized:
            data.setdefault(k, v)
        if data.get("id"):
            self.ids[data["id"]] += 1
        if tag in {"base", "embed", "object", "iframe"}:
            self.unsafe.append((line, f"<{tag}> is not allowed in a single-file page"))
        for k, v in normalized:
            if k.startswith("on"):
                self.unsafe.append((line, f"executable attribute {k} on <{tag}>"))
            if k == "srcdoc":
                self.unsafe.append((line, f"srcdoc attribute on <{tag}>"))
            if k in REFERENCE_ATTRS:
                self.references.append((line, tag, data.get("rel", ""), v))
            if k in CSS_REFERENCE_ATTRS:
                self.css_attributes.append(v)
        if tag == "script":
            self.scripts.append((line, data))
        if tag == "style":
            self._in_style = True
        if tag == "svg" and self._svg_depth == 0:
            self._svg_depth = 1
            self._current_svg = {"line": line, "attrs": data, "first": None,
                               "title": {}, "desc": {}}
            self.svgs.append(self._current_svg)
            return
        if self._svg_depth:
            self._svg_depth += 1
            if self._svg_depth == 2 and self._current_svg["first"] is None:
                self._current_svg["first"] = tag
            if self._svg_depth == 2 and tag in {"title", "desc"}:
                self._current_svg[tag] = {"attrs": data, "text": ""}
                self._capture = tag

    def handle_endtag(self, tag):
        tag = tag.casefold()
        if tag == "style":
            self._in_style = False
        if self._svg_depth:
            if tag in {"title", "desc"}:
                self._capture = None
            self._svg_depth -= 1
            if self._svg_depth == 0:
                self._current_svg = None

    def handle_data(self, data):
        if self._in_style:
            self.styles.append(data)
        if self._capture and self._current_svg:
            node = self._current_svg[self._capture]
            node["text"] = str(node.get("text", "")) + data


def is_google_fonts_stylesheet(value: str) -> bool:
    try:
        parsed = urlparse(value)
    except ValueError:
        return False
    return (
        parsed.scheme == "https"
        and parsed.hostname is not None
        and parsed.hostname.casefold() == "fonts.googleapis.com"
        and parsed.port is None
        and parsed.path == "/css2"
        and not parsed.fragment
    )


def reference_check(line, tag, rel, value):
    """Return (severity, message) or None. severity: 'finding' | 'warning'."""
    stripped = value.strip()
    lowered = stripped.casefold()
    if not stripped or stripped.startswith("#"):
        return None
    if lowered.startswith("javascript:") or lowered.startswith("data:text/html"):
        return "finding", f"executable URL on <{tag}>: {stripped[:80]}"
    if lowered.startswith("file://"):
        return "finding", f"file:// reference on <{tag}>: {stripped[:80]}"
    if lowered.startswith("data:"):
        if lowered.startswith("data:image/"):
            return None
        return "finding", f"non-image data URL on <{tag}>: {stripped[:80]}"
    remote = lowered.startswith(("http://", "https://", "//")) or (
        ":" in stripped.split("/", 1)[0]
    )
    if not remote:
        return "finding", (
            f"local reference on <{tag}>: {stripped[:80]} - a single-file page must not"
            f" depend on sibling files; inline it (data: URI) or remove it"
        )
    rel_tokens = rel.casefold().split()
    if tag == "link" and "stylesheet" in rel_tokens:
        if is_google_fonts_stylesheet(stripped):
            return "warning", (
                f"Google Fonts stylesheet (documented intentional construction):"
                f" {stripped[:80]} - readers in mainland China should delete this link"
                f" and use the system CJK font stack"
            )
        return "finding", f"remote stylesheet is not the approved Google Fonts /css2 URL: {stripped[:80]}"
    if tag == "link" and ({"preconnect", "dns-prefetch"} & set(rel_tokens)):
        try:
            host = (urlparse(stripped).hostname or "").casefold()
        except ValueError:
            host = ""
        if host in FONT_HOSTS:
            return "warning", (
                f"non-blocking font hint <link rel={rel}> to {host} (intentional font-loading"
                f" markup) - delete it together with the Google Fonts link for mainland readers"
            )
        return "finding", f"remote preconnect/prefetch on <{tag}>: {stripped[:80]}"
    return "finding", f"remote reference on <{tag}>: {stripped[:80]}"


def normalize_css_escapes(source: str) -> str:
    source = source.replace("\r\n", "\n").replace("\r", "\n").replace("\f", "\n")

    def replace(match):
        if match.group(1) is None:
            escaped = match.group(2)
            return "" if escaped == "\n" else escaped
        codepoint = int(match.group(1), 16)
        if codepoint == 0 or codepoint > 0x10FFFF:
            return "\N{REPLACEMENT CHARACTER}"
        return chr(codepoint)

    return CSS_ESCAPE_RE.sub(replace, source)


def check_css(parser, findings):
    source = normalize_css_escapes("\n".join(parser.styles + parser.css_attributes))
    found_loader = False
    if CSS_IMPORT_RE.search(source):
        findings.append("CSS @import is not allowed")
        found_loader = True
    for match in CSS_URL_RE.finditer(source):
        value = match.group(1).strip().strip("'\"").strip()
        if value.startswith("#") or value.casefold().startswith("data:"):
            continue
        findings.append(f"CSS url() must be a #fragment or data: URI; got: {value[:80]}")
        found_loader = True
    if CSS_IMAGE_SET_RE.search(source):
        findings.append("CSS image-set() is not allowed")
        found_loader = True
    # Strip validated data: URIs before the remote scan: base64 payloads can
    # contain "//" and would otherwise false-positive (found on the embedded
    # font sample, 2026-12-25).
    scrubbed = re.sub(r"data:[^)\s'\"]+", "", source, flags=re.IGNORECASE)
    if CSS_REMOTE_RE.search(scrubbed) and not found_loader:
        findings.append("remote reference in CSS is not allowed")


def check_svgs(parser, findings):
    checkable = [
        svg for svg in parser.svgs
        if str(svg["attrs"].get("aria-hidden", "")).casefold() != "true"
    ]
    if not checkable:
        findings.append("page needs at least one accessible (non-aria-hidden) SVG")
    for number, svg in enumerate(checkable, 1):
        line = svg["line"]
        attrs = svg["attrs"]
        if attrs.get("role") != "img":
            findings.append(f"line {line}: svg {number} needs role=img")
        if attrs.get("aria-label", "").strip():
            continue  # aria-label satisfies naming (show-me addition)
        labelled = attrs.get("aria-labelledby", "").split()
        title, desc = svg["title"], svg["desc"]
        title_attrs = title.get("attrs", {})
        desc_attrs = desc.get("attrs", {})
        if svg["first"] != "title":
            findings.append(f"line {line}: svg {number} title must be its first child")
        if not str(title.get("text", "")).strip() or not str(desc.get("text", "")).strip():
            findings.append(f"line {line}: svg {number} needs non-empty title and desc")
        title_id = title_attrs.get("id", "")
        desc_id = desc_attrs.get("id", "")
        if title_id in {"", "title"} or desc_id in {"", "desc"}:
            findings.append(
                f"line {line}: svg {number} title/desc IDs must be diagram-prefixed, never bare"
            )
        for naming_id in dict.fromkeys((title_id, desc_id)):
            if parser.ids[naming_id] > 1:
                findings.append(f"line {line}: duplicate accessible SVG naming ID {naming_id!r}")
        if labelled != [title_id, desc_id]:
            findings.append(f"line {line}: svg {number} aria-labelledby must name title then desc")


def main() -> int:
    ap = argparse.ArgumentParser(description="show-me single-file safety gate")
    ap.add_argument("file")
    args = ap.parse_args()
    page = Path(args.file)
    if not page.is_file():
        print(f"ERROR: file not found: {page}")
        return 2
    source = page.read_text(encoding="utf-8")
    where = page.name
    parser = PageParser()
    parser.feed(source)
    parser.close()

    findings: list[str] = []
    warnings: list[str] = []
    for line, message in parser.unsafe:
        findings.append(f"{where}:{line}: {message}")
    for line, tag, rel, value in parser.references:
        result = reference_check(line, tag, rel, value)
        if result is None:
            continue
        severity, message = result
        if severity == "finding":
            findings.append(f"{where}:{line}: {message}")
        else:
            warnings.append(f"{where}:{line}: WARNING {message}")
    css_findings: list[str] = []
    check_css(parser, css_findings)
    findings.extend(f"{where}: {message}" for message in css_findings)
    svg_findings: list[str] = []
    check_svgs(parser, svg_findings)
    findings.extend(f"{where}: {message}" for message in svg_findings)
    for line, attrs in parser.scripts:
        if attrs.get("src"):
            findings.append(f"{where}:{line}: external script src is not allowed (inline scripts are)")

    for item in findings + warnings:
        print(item)
    print(
        f"Summary: {where}: {len(parser.references)} reference(s), {len(parser.svgs)} svg(s),"
        f" {len(parser.styles)} style block(s), {len(parser.scripts)} script(s),"
        f" {len(parser.css_attributes)} CSS-bearing attribute(s) checked;"
        f" {len(findings)} finding(s), {len(warnings)} warning(s)."
    )
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
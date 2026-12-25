#!/usr/bin/env python3
"""WCAG contrast gate for show-me pages.

Adapted from diagram-design (MIT, Cathryn Lavery) in spirit (same fail-closed
gate discipline as scripts/self_check.py); the contrast logic itself is new
for show-me. Changes/decisions worth knowing:

* Parses each top-level <svg> separately; never compares across figures.
* Text fill resolution: presentation attribute > inline style > simple CSS
  class/tag rules > inheritance from enclosing <g>/<svg> > default black.
  Only SIMPLE CSS is handled (single .class / tag selectors, no cascade
  specificity, no media queries) - documented limitation.
* Background: the nearest rect declared BEFORE the text that contains the
  text's anchor point and has a resolvable fill; otherwise the page
  background (body CSS background/background-color, default white).
* Thresholds per task: 4.5 below 18px regular; 3.0 at >=18px, or >=14px bold
  (weight >= 700 / 'bold'). (Note: WCAG itself uses pt; this gate uses px as
  specified.)
* Colors: #rgb/#rrggbb/#rrggbbaa, rgb()/rgba(), common named colors.
  Anything unresolvable (var(), url(), currentColor without a color, ...) is
  reported as UNKNOWN, never silently skipped.
* Summary reports how many text/background pairs were checked. Zero pairs =>
  RULE NOT APPLICABLE (exit 1, not a bare green).

Exit codes: 0 = pass, 1 = findings (incl. UNKNOWN), 2 = usage/env error.

Usage: python3 contrast.py page.html
"""

from __future__ import annotations

import argparse
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

NAMED_COLORS = {
    "aliceblue": "f0f8ff", "antiquewhite": "faebd7", "aqua": "00ffff",
    "aquamarine": "7fffd4", "azure": "f0ffff", "beige": "f5f5dc",
    "bisque": "ffe4c4", "black": "000000", "blanchedalmond": "ffebcd",
    "blue": "0000ff", "blueviolet": "8a2be2", "brown": "a52a2a",
    "burlywood": "deb887", "cadetblue": "5f9ea0", "chartreuse": "7fff00",
    "chocolate": "d2691e", "coral": "ff7f50", "cornflowerblue": "6495ed",
    "cornsilk": "fff8dc", "crimson": "dc143c", "cyan": "00ffff",
    "darkblue": "00008b", "darkcyan": "008b8b", "darkgoldenrod": "b8860b",
    "darkgray": "a9a9a9", "darkgreen": "006400", "darkgrey": "a9a9a9",
    "darkkhaki": "bdb76b", "darkmagenta": "8b008b", "darkolivegreen": "556b2f",
    "darkorange": "ff8c00", "darkorchid": "9932cc", "darkred": "8b0000",
    "darksalmon": "e9967a", "darkseagreen": "8fbc8f", "darkslateblue": "483d8b",
    "darkslategray": "2f4f4f", "darkslategrey": "2f4f4f", "darkturquoise": "00ced1",
    "darkviolet": "9400d3", "deeppink": "ff1493", "deepskyblue": "00bfff",
    "dimgray": "696969", "dimgrey": "696969", "dodgerblue": "1e90ff",
    "firebrick": "b22222", "floralwhite": "fffaf0", "forestgreen": "228b22",
    "fuchsia": "ff00ff", "gainsboro": "dcdcdc", "ghostwhite": "f8f8ff",
    "gold": "ffd700", "goldenrod": "daa520", "gray": "808080",
    "green": "008000", "greenyellow": "adff2f", "grey": "808080",
    "honeydew": "f0fff0", "hotpink": "ff69b4", "indianred": "cd5c5c",
    "indigo": "4b0082", "ivory": "fffff0", "khaki": "f0e68c",
    "lavender": "e6e6fa", "lavenderblush": "fff0f5", "lawngreen": "7cfc00",
    "lemonchiffon": "fffacd", "lightblue": "add8e6", "lightcoral": "f08080",
    "lightcyan": "e0ffff", "lightgoldenrodyellow": "fafad2", "lightgray": "d3d3d3",
    "lightgreen": "90ee90", "lightgrey": "d3d3d3", "lightpink": "ffb6c1",
    "lightsalmon": "ffa07a", "lightseagreen": "20b2aa", "lightskyblue": "87cefa",
    "lightslategray": "778899", "lightslategrey": "778899",
    "lightsteelblue": "b0c4de", "lightyellow": "ffffe0", "lime": "00ff00",
    "limegreen": "32cd32", "linen": "faf0e6", "magenta": "ff00ff",
    "maroon": "800000", "mediumaquamarine": "66cdaa", "mediumblue": "0000cd",
    "mediumorchid": "ba55d3", "mediumpurple": "9370db", "mediumseagreen": "3cb371",
    "mediumslateblue": "7b68ee", "mediumspringgreen": "00fa9a",
    "mediumturquoise": "48d1cc", "mediumvioletred": "c71585",
    "midnightblue": "191970", "mintcream": "f5fffa", "mistyrose": "ffe4e1",
    "moccasin": "ffe4b5", "navajowhite": "ffdead", "navy": "000080",
    "oldlace": "fdf5e6", "olive": "808000", "olivedrab": "6b8e23",
    "orange": "ffa500", "orangered": "ff4500", "orchid": "da70d6",
    "palegoldenrod": "eee8aa", "palegreen": "98fb98", "paleturquoise": "afeeee",
    "palevioletred": "db7093", "papayawhip": "ffefd5", "peachpuff": "ffdab9",
    "peru": "cd853f", "pink": "ffc0cb", "plum": "dda0dd",
    "powderblue": "b0e0e6", "purple": "800080", "rebeccapurple": "663399",
    "red": "ff0000", "rosybrown": "bc8f8f", "royalblue": "4169e1",
    "saddlebrown": "8b4513", "salmon": "fa8072", "sandybrown": "f4a460",
    "seagreen": "2e8b57", "seashell": "fff5ee", "sienna": "a0522d",
    "silver": "c0c0c0", "skyblue": "87ceeb", "slateblue": "6a5acd",
    "slategray": "708090", "slategrey": "708090", "snow": "fffafa",
    "springgreen": "00ff7f", "steelblue": "4682b4", "tan": "d2b48c",
    "teal": "008080", "thistle": "d8bfd8", "tomato": "ff6347",
    "turquoise": "40e0d0", "violet": "ee82ee", "wheat": "f5deb3",
    "white": "ffffff", "whitesmoke": "f5f5f5", "yellow": "ffff00",
    "yellowgreen": "9acd32",
}


def parse_color(value: str):
    """Return (r, g, b) 0-255 or None when unresolvable. Alpha is ignored (limitation)."""
    if not value:
        return None
    v = value.strip().lower()
    if v in ("none", "transparent"):
        return None
    if v in NAMED_COLORS:
        v = "#" + NAMED_COLORS[v]
    m = re.fullmatch(r"#([0-9a-f]{3,8})", v)
    if m:
        h = m.group(1)
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        if len(h) == 4:
            h = "".join(c * 2 for c in h[:3])
        if len(h) in (6, 8):
            return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
        return None
    m = re.fullmatch(r"rgba?\(\s*([\d.]+%?)\s*[, ]\s*([\d.]+%?)\s*[, ]\s*([\d.]+%?)\s*(?:[,/]\s*[\d.]+%?\s*)?\)", v)
    if m:
        comps = []
        for g in m.groups():
            if g.endswith("%"):
                comps.append(round(float(g[:-1]) * 255 / 100))
            else:
                comps.append(round(float(g)))
        if all(0 <= c <= 255 for c in comps):
            return tuple(comps)
    return None


def luminance(rgb) -> float:
    def lin(c):
        c = c / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(a, b) -> float:
    la, lb = luminance(a), luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def css_decls(block: str) -> dict[str, str]:
    out = {}
    for decl in block.split(";"):
        if ":" in decl:
            prop, _, val = decl.partition(":")
            out[prop.strip().lower()] = val.strip()
    return out


def parse_simple_css(source: str):
    """Return (rules, body_bg). rules maps a single .class or tag selector to decls."""
    rules: dict[str, dict[str, str]] = {}
    body_bg = None
    for style in re.findall(r"<style\b[^>]*>(.*?)</style>", source, re.IGNORECASE | re.DOTALL):
        style = re.sub(r"/\*.*?\*/", "", style, flags=re.DOTALL)
        for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", style):
            selector, block = m.group(1).strip(), m.group(2)
            decls = css_decls(block)
            for sel in selector.split(","):
                sel = sel.strip().lower()
                if re.fullmatch(r"\.[\w-]+|[a-z][\w-]*", sel):
                    rules.setdefault(sel, {}).update(decls)
            if selector.strip().lower() in ("body", "html"):
                for prop in ("background-color", "background"):
                    if prop in decls:
                        token = decls[prop].split()[0]
                        color = parse_color(token)
                        if color:
                            body_bg = color
    return rules, body_bg


class SvgTextParser(HTMLParser):
    """Collect rects and texts per top-level svg with inherited fill/font props."""

    def __init__(self, rules):
        super().__init__(convert_charrefs=True)
        self.rules = rules
        self.figures = []  # per figure: {"line": int, "rects": [...], "texts": [...]}
        self._svg_depth = 0
        self._stack = []  # inherited props per open element inside svg
        self._figure = None
        self._text = None
        self._rect_count = 0

    def _effective(self, tag, attrs):
        parent = self._stack[-1] if self._stack else {
            "fill": None, "font-size": 16.0, "font-weight": "400", "color": None,
        }
        props = dict(parent)
        cls = (attrs.get("class") or "").split()
        sources = []
        for c in cls:
            if "." + c in self.rules:
                sources.append(self.rules["." + c])
        if tag in self.rules:
            sources.append(self.rules[tag])
        for decls in sources:
            for key in ("fill", "font-size", "font-weight", "color"):
                if key in decls:
                    props[key] = decls[key]
        if "style" in attrs:
            for key, val in css_decls(attrs["style"]).items():
                if key in ("fill", "font-size", "font-weight", "color"):
                    props[key] = val
        for key in ("fill", "font-size", "font-weight", "color"):
            if key in attrs:
                props[key] = attrs[key]
        return props

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        attrs = {k.lower(): (v or "") for k, v in attrs}
        line = self.getpos()[0]
        if tag == "svg":
            if self._svg_depth == 0:
                self._figure = {"line": line, "rects": [], "texts": []}
                self.figures.append(self._figure)
                self._stack = []
            self._svg_depth += 1
            if self._svg_depth >= 1:
                self._stack.append(self._effective(tag, attrs))
            return
        if self._svg_depth == 0:
            return
        props = self._effective(tag, attrs)
        if tag == "rect":
            try:
                x = float(attrs.get("x", "0"))
                y = float(attrs.get("y", "0"))
                w = float(attrs.get("width", "0"))
                h = float(attrs.get("height", "0"))
            except ValueError:
                x = y = w = h = 0.0
            self._figure["rects"].append({
                "x": x, "y": y, "w": w, "h": h,
                "fill": props.get("fill"), "line": line,
            })
            self._rect_count += 1
        if tag == "text":
            self._text = {
                "x": float(attrs.get("x", "0") or 0),
                "y": float(attrs.get("y", "0") or 0),
                "anchor": attrs.get("text-anchor", ""),
                "props": props, "line": line, "content": "",
            }
            self._figure["texts"].append(self._text)
        if tag not in ("rect", "line", "path", "circle", "ellipse", "polyline",
                      "polygon", "use", "image", "br", "hr", "meta", "link", "input"):
            self._stack.append(props)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag.lower() not in ("rect", "line", "path", "circle", "ellipse",
                               "polyline", "polygon", "use", "image", "br",
                               "hr", "meta", "link", "input"):
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag == "svg":
            if self._svg_depth > 0:
                self._svg_depth -= 1
                if self._stack:
                    self._stack.pop()
                if self._svg_depth == 0:
                    self._figure = None
                    self._stack = []
            return
        if self._svg_depth == 0:
            return
        if tag == "text":
            self._text = None
        if tag not in ("rect", "line", "path", "circle", "ellipse", "polyline",
                       "polygon", "use", "image", "br", "hr", "meta", "link", "input"):
            if self._stack:
                self._stack.pop()

    def handle_data(self, data):
        if self._text is not None:
            self._text["content"] += data


def resolve_font_size(value, parent_px: float):
    if value is None:
        return parent_px
    v = str(value).strip().lower()
    m = re.fullmatch(r"([\d.]+)(px|pt|em|rem|%)?", v)
    if not m:
        return None
    n, unit = float(m.group(1)), m.group(2) or "px"
    if unit == "px":
        return n
    if unit == "pt":
        return n * 96 / 72
    if unit == "em":
        return n * parent_px
    if unit == "rem":
        return n * 16
    if unit == "%":
        return n * parent_px / 100
    return None


def is_bold(weight) -> bool:
    w = str(weight).strip().lower()
    if w in ("bold", "bolder"):
        return True
    try:
        return float(w) >= 700
    except ValueError:
        return False


def resolve_fill(value, props):
    if value is None:
        return None, "inherit/default"
    v = str(value).strip()
    if v.lower() == "currentcolor":
        color = props.get("color")
        if color:
            return parse_color(str(color)), f"currentColor->{color}"
        return None, "currentColor without resolvable color"
    return parse_color(v), v


def main() -> int:
    parser = argparse.ArgumentParser(description="show-me contrast gate")
    parser.add_argument("file")
    args = parser.parse_args()
    page = Path(args.file)
    if not page.is_file():
        print(f"ERROR: file not found: {page}")
        return 2
    source = page.read_text(encoding="utf-8")
    rules, body_bg = parse_simple_css(source)
    page_bg = body_bg or (255, 255, 255)
    tp = SvgTextParser(rules)
    tp.feed(source)
    tp.close()

    findings: list[str] = []
    pairs = 0
    unknowns = 0
    where = page.name
    for fi, fig in enumerate(tp.figures, 1):
        for text in fig["texts"]:
            content = text["content"].strip()
            if not content:
                continue
            pairs += 1
            at = f"{where}:{text['line']}: figure {fi} text {content[:24]!r}"
            props = text["props"]
            fg, fg_raw = resolve_fill(props.get("fill") or "black", props)
            # background: nearest earlier rect containing the anchor point
            bg = None
            bg_raw = "page background"
            px, py = text["x"], text["y"]
            for rect in fig["rects"]:
                if rect["line"] >= text["line"]:
                    continue
                if (rect["x"] <= px <= rect["x"] + rect["w"]
                        and rect["y"] <= py <= rect["y"] + rect["h"]):
                    fill = rect["fill"]
                    if fill is not None and str(fill).strip().lower() in ("none", "transparent"):
                        continue
                    color, raw = resolve_fill(fill if fill is not None else "black", props)
                    if color is not None:
                        bg, bg_raw = color, f"rect at line {rect['line']} fill={raw}"
                    else:
                        bg, bg_raw = None, f"rect at line {rect['line']} fill={raw!r} UNRESOLVED"
            if fg is None:
                unknowns += 1
                findings.append(f"{at}: UNKNOWN text fill {fg_raw!r} - cannot compute contrast")
                continue
            if bg is None and "UNRESOLVED" in bg_raw:
                unknowns += 1
                findings.append(f"{at}: UNKNOWN background ({bg_raw}) - cannot compute contrast")
                continue
            if bg is None:
                bg = page_bg
            size = resolve_font_size(props.get("font-size"), 16.0)
            if size is None:
                unknowns += 1
                findings.append(
                    f"{at}: UNKNOWN font-size {props.get('font-size')!r} - cannot pick a threshold"
                )
                continue
            bold = is_bold(props.get("font-weight", "400"))
            threshold = 3.0 if (size >= 18 or (size >= 14 and bold)) else 4.5
            ratio = contrast_ratio(fg, bg)
            if ratio < threshold:
                findings.append(
                    f"{at}: contrast {ratio:.2f}:1 < {threshold:.1f}:1"
                    f" (fill={fg_raw}, background={bg_raw}, {size:g}px"
                    f"{', bold' if bold else ''}) - darken the text or lighten the background"
                )
    for item in findings:
        print(item)
    if pairs == 0:
        print(f"{where}: RULE NOT APPLICABLE - 0 text/background pairs found; nothing was verified.")
        print(f"Summary: {where}: {len(tp.figures)} figure(s), 0 pairs checked, 0 finding(s).")
        return 1
    print(
        f"Summary: {where}: {len(tp.figures)} figure(s), {pairs} text/background pair(s) checked,"
        f" {len(findings)} finding(s) ({unknowns} UNKNOWN)."
    )
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
#!/usr/bin/env python3
"""WCAG contrast gate for show-me pages.

Adapted from diagram-design (MIT, Cathryn Lavery) in spirit (same fail-closed
gate discipline as scripts/self_check.py); the contrast logic itself is new
for show-me. Changes/decisions worth knowing:

* Parses each top-level <svg> separately; never compares across figures.
* Text fill resolution follows the browser: inline style > stylesheet rules >
  presentation attribute > inheritance > default black, with !important,
  specificity and source order. Selectors made of tags, .classes, #ids and *,
  alone or joined by a space or '>', are understood; others (:hover, [attr],
  +, ~) are ignored, as are @media blocks for dark mode or print - documented
  limitation.
* Every <tspan> is checked with its own fill and position.
* Background: the nearest rect, circle or ellipse painted BEFORE the text that
  contains the text's anchor point and has a resolvable fill; otherwise the
  page background (body CSS background/background-color, default white).
  Percentage geometry is resolved against the viewBox. A translucent plate is
  blended over what lies below. A plate filled with a sparse <pattern> (dots,
  lines) is texture: the fill below it counts. Not read, a documented
  limitation: paths, polygons and clipped circles as background, transform,
  and the opacity of the text or of a <g>.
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
    """Return (r, g, b) 0-255 or None when unresolvable. See color_alpha() for the alpha."""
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


def fraction(value) -> float:
    m = re.fullmatch(r"\s*([\d.]+)(%?)\s*", str(value or "1"))
    return min(1.0, float(m.group(1)) / (100 if m.group(2) else 1)) if m else 1.0


def color_alpha(value: str) -> float:
    v = value.strip().lower()
    m = re.fullmatch(r"rgba?\(.*[,/]\s*([\d.]+%?)\s*\)", v)
    if m and (len(re.findall(r"[\d.]+", v)) == 4):
        return fraction(m.group(1))
    m = re.fullmatch(r"#(?:[0-9a-f]{6}([0-9a-f]{2})|[0-9a-f]{3}([0-9a-f]))", v)
    if m:
        return int(m.group(1) or m.group(2) * 2, 16) / 255
    return 1.0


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


PROPS = ("fill", "font-size", "font-weight", "color", "fill-opacity", "opacity")
COMPOUND_RE = re.compile(r"(\*|[a-z][\w-]*)?((?:[.#][\w-]+)*)", re.IGNORECASE)
SKIPPED_AT_RE = re.compile(r"@(?:-\w+-)?keyframes\b|@media[^{]*\b(?:dark|print|forced-colors)\b", re.IGNORECASE)


def drop_blocks(css: str) -> str:
    """Remove @keyframes and dark/print @media blocks together with their contents."""
    out, pos = "", 0
    while True:
        m = SKIPPED_AT_RE.search(css, pos)
        start = css.find("{", m.end()) if m else -1
        if start < 0:
            return out + css[pos:]
        out += css[pos:m.start()]
        depth, k = 1, start + 1
        while k < len(css) and depth:
            depth += {"{": 1, "}": -1}.get(css[k], 0)
            k += 1
        pos = k


def parse_selector(text: str):
    """[(tag, ids, classes, must_be_parent)] outermost first, or None when unsupported."""
    parts, child = [], False
    for token in re.sub(r"\s*>\s*", " > ", text.strip()).split():
        if token == ">":
            child = True
            continue
        m = COMPOUND_RE.fullmatch(token)
        if not m or not token:
            return None
        marks = re.findall(r"([.#])([\w-]+)", m.group(2))
        tag = (m.group(1) or "*").lower()
        parts.append((tag, {n for c, n in marks if c == "#"}, {n for c, n in marks if c == "."}, child))
        child = False
    return parts or None


def matches(parts, chain) -> bool:
    """Does the selector match the last element of chain [(tag, id, classes), ...]?"""
    def one(part, el):
        return (part[0] in ("*", el[0])) and part[1] <= {el[1]} and part[2] <= el[2]

    def walk(pi, ei):
        if not one(parts[pi], chain[ei]):
            return False
        if pi == 0:
            return True
        if parts[pi][3]:
            return ei > 0 and walk(pi - 1, ei - 1)
        return any(walk(pi - 1, k) for k in range(ei - 1, -1, -1))

    return walk(len(parts) - 1, len(chain) - 1)


def split_important(value: str) -> tuple[str, bool]:
    m = re.fullmatch(r"(.*?)\s*!\s*important\s*", value, re.IGNORECASE | re.DOTALL)
    return (m.group(1), True) if m else (value, False)


def parse_simple_css(source: str):
    """Return (rules, body_bg); rules is [(selector parts, specificity, order, decls)]."""
    rules = []
    body_bg = None
    for style in re.findall(r"<style\b[^>]*>(.*?)</style>", source, re.IGNORECASE | re.DOTALL):
        style = drop_blocks(re.sub(r"/\*.*?\*/", "", style, flags=re.DOTALL))
        for m in re.finditer(r"([^{};]+)\{([^{}]*)\}", style):
            selector, block = m.group(1).strip(), m.group(2)
            decls = css_decls(block)
            for sel in selector.split(","):
                parts = parse_selector(sel)
                if parts:
                    spec = (sum(len(p[1]) for p in parts), sum(len(p[2]) for p in parts),
                            sum(p[0] != "*" for p in parts))
                    rules.append((parts, spec, len(rules), decls))
            if any(sel.strip().lower() in ("body", "html") for sel in selector.split(",")):
                for prop in ("background-color", "background"):
                    if decls.get(prop):
                        color = parse_color(split_important(decls[prop])[0].split()[0])
                        if color:
                            body_bg = color
    return rules, body_bg


def sparse_patterns(source: str) -> set[str]:
    """Ids of <pattern>s that draw only small marks, no rect covering the tile."""
    out = set()
    for m in re.finditer(r"<pattern\b([^>]*)>(.*?)</pattern>", source, re.IGNORECASE | re.DOTALL):
        pid = re.search(r"\bid\s*=\s*[\"']([^\"']+)", m.group(1))
        if pid and not re.search(r"<(?:rect|image|use)\b", m.group(2), re.IGNORECASE):
            out.add(pid.group(1))
    return out


VOID_TAGS = ("rect", "line", "path", "circle", "ellipse", "polyline", "polygon",
             "use", "image", "br", "hr", "meta", "link", "input")


class SvgTextParser(HTMLParser):
    """Collect rects and text runs per top-level svg with their computed fill/font props."""

    def __init__(self, rules):
        super().__init__(convert_charrefs=True)
        self.rules = rules
        self.figures = []  # per figure: {"line": int, "rects": [...], "texts": [...]}
        self._svg_depth = 0
        self._open = []   # every open element: (tag, id, classes)
        self._stack = []  # computed props per open element inside svg
        self._figure = None
        self._runs = []   # open text/tspan positions, innermost last
        self._run = None
        self._order = 0

    def _computed(self, el, attrs):
        """Cascade for one element whose ancestors are self._open."""
        props = dict(self._stack[-1]) if self._stack else {
            "fill": None, "font-size": 16.0, "font-weight": "400", "color": None,
            "fill-opacity": "1", "opacity": "1", "clipped": False,
        }
        parent = dict(props)
        props["opacity"] = "1"  # not inherited
        props["clipped"] = props["clipped"] or bool(attrs.get("clip-path") or attrs.get("mask"))
        chain = self._open + [el]
        best = {}
        for key in PROPS:
            if attrs.get(key):
                best[key] = ((0, 0, (0, 0, 0), -1), attrs[key])
        for parts, spec, order, decls in self.rules:
            if any(k in decls for k in PROPS) and matches(parts, chain):
                for key in PROPS:
                    if key in decls:
                        value, imp = split_important(decls[key])
                        best[key] = max(best.get(key, ((-1,), "")), ((imp, 0, spec, order + 1), value),
                                        key=lambda c: c[0])
        for key, val in css_decls(attrs.get("style", "")).items():
            if key in PROPS:
                value, imp = split_important(val)
                best[key] = max(best.get(key, ((-1,), "")), ((imp, 1, (0, 0, 0), 0), value), key=lambda c: c[0])
        for key, (_rank, value) in best.items():
            if value.strip().lower() not in ("inherit", "unset"):
                props[key] = value
        if "font-size" in best and props["font-size"] != parent["font-size"]:
            base = resolve_font_size(parent["font-size"], 16.0)
            size = resolve_font_size(props["font-size"], base if base is not None else 16.0)
            props["font-size"] = size if size is not None else props["font-size"]
        return props

    def _length(self, value, axis):
        """User units; percentages resolve against the viewBox. None when unreadable."""
        m = re.fullmatch(r"\s*(-?[\d.]+(?:e-?\d+)?)\s*(px|%)?\s*", value or "0", re.IGNORECASE)
        if not m:
            return None
        n = float(m.group(1))
        if m.group(2) == "%":
            size = self._figure["size"][axis]
            return None if size is None else n * size / 100
        return n

    def handle_starttag(self, tag, attrs):
        self._start(tag.lower(), {k.lower(): (v or "") for k, v in attrs}, closed=False)

    def handle_startendtag(self, tag, attrs):
        tag = tag.lower()
        self._start(tag, {k.lower(): (v or "") for k, v in attrs}, closed=True)
        if tag not in VOID_TAGS:
            self.handle_endtag(tag)

    def _start(self, tag, attrs, closed):
        line = self.getpos()[0]
        el = (tag, attrs.get("id", ""), set(attrs.get("class", "").split()))
        if tag == "svg" and self._svg_depth == 0:
            box = [float(n) for n in re.findall(r"-?[\d.]+(?:e-?\d+)?", attrs.get("viewbox", ""))]
            size = (box[2], box[3]) if len(box) == 4 else tuple(
                float(m.group(1)) if (m := re.fullmatch(r"\s*([\d.]+)(?:px)?\s*", attrs.get(k, ""))) else None
                for k in ("width", "height"))
            self._figure = {"line": line, "rects": [], "texts": [], "size": size}
            self.figures.append(self._figure)
            self._stack = []
        if self._svg_depth == 0 and tag != "svg":
            if tag not in VOID_TAGS:
                self._open.append(el)
            return
        props = self._computed(el, attrs)
        self._order += 1
        if tag == "svg":
            self._svg_depth += 1
        elif tag in ("rect", "circle", "ellipse") and not any(e[0] in ("defs", "pattern", "clippath", "mask", "marker", "symbol")
                                       for e in self._open):
            if tag == "rect":
                x, y = self._length(attrs.get("x"), 0), self._length(attrs.get("y"), 1)
                w, h = self._length(attrs.get("width"), 0), self._length(attrs.get("height"), 1)
            else:
                cx, cy = self._length(attrs.get("cx"), 0), self._length(attrs.get("cy"), 1)
                if props["clipped"]:
                    cx = None  # only part of it is visible; which part is not worked out here
                rx = self._length(attrs.get("r" if tag == "circle" else "rx"), 0)
                ry = self._length(attrs.get("r" if tag == "circle" else "ry"), 0 if tag == "circle" else 1)
                x = y = w = h = None
                if None not in (cx, cy, rx, ry):
                    x, y, w, h = cx - rx, cy - ry, 2 * rx, 2 * ry
            if None not in (x, y, w, h):
                self._figure["rects"].append({"x": x, "y": y, "w": w, "h": h, "props": props, "tag": tag,
                                              "fill": props.get("fill"), "line": line, "order": self._order})
        elif tag in ("text", "tspan"):
            px, py = self._runs[-1] if self._runs else (0.0, 0.0)
            first = {k: (attrs[k].replace(",", " ").split() or [""])[0] for k in ("x", "y") if attrs.get(k)}
            x = self._length(first.get("x"), 0) if "x" in first else px
            y = self._length(first.get("y"), 1) if "y" in first else py
            self._runs.append((px if x is None else x, py if y is None else y))
            self._run = None
        if tag not in VOID_TAGS:
            self._open.append(el)
            self._stack.append(props)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in VOID_TAGS or not any(e[0] == tag for e in self._open):
            return
        while self._open:  # close what was left open inside, as a browser does
            name = self._open.pop()[0]
            if self._svg_depth:
                self._stack.pop()
                if name in ("text", "tspan") and self._runs:
                    self._runs.pop()
                    self._run = None
                if name == "svg":
                    self._svg_depth -= 1
                    if self._svg_depth == 0:
                        self._figure = None
            if name == tag:
                return

    def handle_data(self, data):
        if not self._runs or self._open[-1][0] in ("title", "desc", "style", "script"):
            return
        if self._run is None:
            x, y = self._runs[-1]
            self._run = {"x": x, "y": y, "props": self._stack[-1], "line": self.getpos()[0],
                         "order": self._order, "content": ""}
            self._figure["texts"].append(self._run)
        self._run["content"] += data


def covers(shape, px: float, py: float) -> bool:
    if not (shape["w"] > 0 and shape["h"] > 0 and shape["x"] <= px <= shape["x"] + shape["w"]
            and shape["y"] <= py <= shape["y"] + shape["h"]):
        return False
    if shape["tag"] == "rect":
        return True
    dx = (px - shape["x"]) / shape["w"] * 2 - 1
    dy = (py - shape["y"]) / shape["h"] * 2 - 1
    return dx * dx + dy * dy <= 1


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
    sparse = sparse_patterns(source)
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
                if rect["order"] >= text["order"]:
                    continue
                if covers(rect, px, py):
                    fill = rect["fill"]
                    if fill is not None and str(fill).strip().lower() in ("none", "transparent"):
                        continue
                    pattern = re.match(r"url\(\s*[\"']?#([^)\"']+)", str(fill or ""))
                    if pattern and pattern.group(1) in sparse:
                        continue
                    color, raw = resolve_fill(fill if fill is not None else "black", rect["props"])
                    if color is not None:
                        alpha = (color_alpha(raw) * fraction(rect["props"]["fill-opacity"])
                                 * fraction(rect["props"]["opacity"]))
                        if alpha < 1:  # a tint: blend it over what is already there
                            if bg is None and "UNRESOLVED" in bg_raw:
                                continue
                            under = bg or page_bg
                            color = tuple(c * alpha + u * (1 - alpha) for c, u in zip(color, under))
                        bg, bg_raw = color, f"{rect['tag']} at line {rect['line']} fill={raw}"
                    else:
                        bg, bg_raw = None, f"{rect['tag']} at line {rect['line']} fill={raw!r} UNRESOLVED"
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
#!/usr/bin/env python3
"""Geometry gate for show-me pages (static checks + optional headless render probe).

Adapted from diagram-design (MIT, Cathryn Lavery), scripts/verify-geometry.py.
Changes from the original:

* Per-figure splitting: the page is split into top-level <svg>...</svg> chunks
  and every check runs inside one chunk. Coordinates are never compared across
  figures (fixes the multi-figure false findings / false greens, tooling.md A-5).
* CJK mask window: MASK_MAX_H raised from 14 to 24 (a 12px CJK label needs a
  16px masking plate, invisible to the original 8-14 window). --mask-max-h
  overrides. Width window unchanged (20-200).
* z-order rule kept (mask vs nodes declared later; a mask fully inside a node
  is a legal badge chip and is skipped), but the number of comparisons is
  reported. Zero comparisons => "RULE NOT APPLICABLE" notice, exit 1 - never a
  bare green (tooling.md A-2).
* NEW mask-vs-connector checks (tooling.md A-3):
  - one mask intersected by >= 2 distinct connectors => finding (the plate
    covers several arrows);
  - a horizontal connector grazing a mask's top/bottom edge within 6px =>
    finding (multi-line label pitch must be > mask height + 6px).
  Heuristic: "grazing" means the segment lies ON or OUTSIDE the plate
  (y <= top+0.5 or y >= bottom-0.5) and within 6px of that edge, with >4px of
  horizontal run across the plate. A connector passing through the plate's
  interior is the plate's documented purpose and is not flagged.
* Chart-type figures: when no rect >= 60x40 exists, static geometry has no
  applicable objects => "NO APPLICABLE OBJECTS" notice, exit 1, unless
  --render actually measured that figure (tooling.md A-4).
* --render: drives the Playwright-cached chrome-headless-shell directly (no
  playwright module needed), always with --use-mock-keychain
  --password-store=basic (otherwise a keychain prompt pops on every launch).
  A probe script is injected into a page copy; it maps getBoundingClientRect
  (NOT getBBox, which ignores the element's own transform) back into viewBox
  coordinates via getScreenCTM().inverse() and reports text leaving the
  canvas, including text-anchor=end edge overflow. Retrieved with --dump-dom
  --virtual-time-budget=8000 under a 90s timeout. Missing binary => exit 2.
* NEW warning: <text> whose content has consecutive spaces or +/- prefixed
  code lines without xml:space="preserve" (SVG collapses whitespace by
  default, destroying code/diff semantics).
* Connector routing checks kept from the original: diagonal segments, riding
  node borders, endpoints within 8px of corners, same-edge port spacing
  12px/8px, stacked trunks; class="spoke" radial exception kept.

Exit codes: 0 = pass, 1 = findings or NOT-VERIFIED notices, 2 = usage/env error.
WARNINGs are printed and counted but do not by themselves fail the gate.

Usage: python3 geometry.py page.html [--render] [--mask-max-h N]
"""

from __future__ import annotations

import argparse
import glob
import html as html_mod
import json
import math
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

NODE_MIN_W = 60.0
NODE_MIN_H = 40.0
MASK_MIN_W = 20.0
MASK_MAX_W = 200.0
MASK_MIN_H = 8.0
MASK_MAX_H_DEFAULT = 24.0  # raised from the original 14.0 for CJK 16px plates
EPSILON = 0.5
GRAZE_PX = 6.0  # connector this close to a mask top/bottom edge grazes it
GRAZE_MIN_RUN = 4.0  # shorter horizontal overlap is a crossing, not a graze

RECT_RE = re.compile(
    r"<rect\b[^>]*?"
    r'\bx="(?P<x>-?[\d.]+)"\s+'
    r'y="(?P<y>-?[\d.]+)"\s+'
    r'width="(?P<w>[\d.]+)"\s+'
    r'height="(?P<h>[\d.]+)"',
    re.IGNORECASE,
)


class Rect:
    __slots__ = ("x", "y", "w", "h", "line", "offset")

    def __init__(self, x, y, w, h, line, offset) -> None:
        self.x, self.y, self.w, self.h = x, y, w, h
        self.line, self.offset = line, offset

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def bottom(self) -> float:
        return self.y + self.h

    def __repr__(self) -> str:
        return f"({self.x:g},{self.y:g} {self.w:g}x{self.h:g})"


def parse_rects(source: str) -> list[Rect]:
    rects: list[Rect] = []
    for match in RECT_RE.finditer(source):
        rects.append(
            Rect(
                float(match.group("x")),
                float(match.group("y")),
                float(match.group("w")),
                float(match.group("h")),
                source.count("\n", 0, match.start()) + 1,
                match.start(),
            )
        )
    return rects


def overlap(a: Rect, b: Rect) -> tuple[float, float]:
    return (
        min(a.right, b.right) - max(a.x, b.x),
        min(a.bottom, b.bottom) - max(a.y, b.y),
    )


def contained(inner: Rect, outer: Rect) -> bool:
    return (
        inner.x >= outer.x - EPSILON
        and inner.y >= outer.y - EPSILON
        and inner.right <= outer.right + EPSILON
        and inner.bottom <= outer.bottom + EPSILON
    )


TAG_RE = re.compile(
    r"<(?P<close>/?)(?P<tag>g|svg|rect|path|line)\b(?P<attrs>[^>]*?)(?P<empty>/?)>",
    re.IGNORECASE,
)
TRANSLATE_RE = re.compile(
    r"^\s*translate\(\s*([-+]?[\d.]+)(?:[\s,]+([-+]?[\d.]+))?\s*\)\s*$"
)
PATH_COMMAND_RE = re.compile(r"[\s,]*([MmLlHhVvQqCcSsTtAaZz])")
PATH_NUMBER_RE = re.compile(r"[\s,]*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)")
PATH_FLAG_RE = re.compile(r"[\s,]*([01])")
PATH_END_RE = re.compile(r"[\s,]*$")
PATH_ARITY = {"M": 2, "L": 2, "H": 1, "V": 1, "Q": 4, "T": 2, "C": 6, "S": 4, "A": 7, "Z": 0}

AXIS_TOLERANCE = 0.5
BORDER_TOLERANCE = 1.0
BORDER_MIN_RUN = 4.0
PORT_TOLERANCE = 4.0
CORNER_CLEARANCE = 8.0
SHARED_PORT_MIN = 12.0
SMALL_PORT_MIN = 8.0
SMALL_EDGE = 48.0


def attribute(attrs: str, name: str) -> str | None:
    match = re.search(rf'(?<![\w-]){re.escape(name)}\s*=\s*"([^"]*)"', attrs)
    return match.group(1) if match else None


def number(attrs: str, name: str) -> float | None:
    value = attribute(attrs, name)
    try:
        return float(value) if value is not None else None
    except ValueError:
        return None


Segment = tuple[str, float, float, float, float]  # (kind, x1, y1, x2, y2)
CHORD_LENGTH = 2.0


def chord_count(points: list[tuple[float, float]]) -> int:
    length = sum(math.dist(a, b) for a, b in zip(points, points[1:]))
    return max(4, min(256, math.ceil(length / CHORD_LENGTH)))


def bezier(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    steps = chord_count(points)
    out = []
    for i in range(1, steps + 1):
        t = i / steps
        level = points
        while len(level) > 1:  # de Casteljau
            level = [
                (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
                for a, b in zip(level, level[1:])
            ]
        out.append(level[0])
    return out


def arc(
    start: tuple[float, float], rx: float, ry: float, rotation: float,
    large: float, sweep: float, end: tuple[float, float],
) -> list[tuple[float, float]]:
    """Points along an SVG elliptical arc (SVG 2 appendix B.2.4), excluding start."""
    (x1, y1), (x2, y2) = start, end
    rx, ry = abs(rx), abs(ry)
    if rx == 0 or ry == 0 or start == end:
        return [end]
    phi = math.radians(rotation)
    cos_p, sin_p = math.cos(phi), math.sin(phi)
    hx, hy = (x1 - x2) / 2, (y1 - y2) / 2
    x1p, y1p = cos_p * hx + sin_p * hy, -sin_p * hx + cos_p * hy
    scale = (x1p / rx) ** 2 + (y1p / ry) ** 2
    if scale > 1:
        rx, ry = rx * math.sqrt(scale), ry * math.sqrt(scale)
    denominator = (rx * y1p) ** 2 + (ry * x1p) ** 2
    numerator = (rx * ry) ** 2 - denominator
    root = math.sqrt(max(0.0, numerator / denominator)) if denominator else 0.0
    if large == sweep:
        root = -root
    cxp, cyp = root * rx * y1p / ry, -root * ry * x1p / rx
    cx = cos_p * cxp - sin_p * cyp + (x1 + x2) / 2
    cy = sin_p * cxp + cos_p * cyp + (y1 + y2) / 2
    ux, uy = (x1p - cxp) / rx, (y1p - cyp) / ry
    vx, vy = (-x1p - cxp) / rx, (-y1p - cyp) / ry
    theta = math.atan2(uy, ux)
    delta = math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)
    if not sweep and delta > 0:
        delta -= 2 * math.pi
    elif sweep and delta < 0:
        delta += 2 * math.pi
    steps = max(4, min(256, math.ceil(abs(delta) * max(rx, ry) / CHORD_LENGTH)))
    out = []
    for i in range(1, steps + 1):
        angle = theta + delta * i / steps
        ex, ey = rx * math.cos(angle), ry * math.sin(angle)
        out.append((cos_p * ex - sin_p * ey + cx, sin_p * ex + cos_p * ey + cy))
    out[-1] = end
    return out


def path_segments(d: str) -> list[Segment] | None:
    """Flatten a path into straight segments and curve chords, None if unparseable."""
    segments: list[Segment] = []
    x = y = start_x = start_y = 0.0
    previous_control: tuple[str, float, float] | None = None
    command = ""
    pos = 0
    while not PATH_END_RE.match(d, pos):
        match = PATH_COMMAND_RE.match(d, pos)
        if match:
            command, pos = match.group(1), match.end()
            if command in "Zz":
                if (x, y) != (start_x, start_y):
                    segments.append(("line", x, y, start_x, start_y))
                x, y = start_x, start_y
                continue
        elif not command or command in "Zz":
            return None
        upper = command.upper()
        args: list[float] = []
        for slot in range(PATH_ARITY[upper]):
            pattern = PATH_FLAG_RE if upper == "A" and slot in (3, 4) else PATH_NUMBER_RE
            match = pattern.match(d, pos)
            if not match:
                return None
            args.append(float(match.group(1)))
            pos = match.end()
        relative = command.islower()
        ox, oy = (x, y) if relative else (0.0, 0.0)
        if upper == "H":
            nx, ny = args[0] + ox, y
        elif upper == "V":
            nx, ny = x, args[0] + oy
        else:
            nx, ny = args[-2] + ox, args[-1] + oy
        if upper == "M":
            x, y = start_x, start_y = nx, ny
            command = "l" if relative else "L"
            previous_control = None
            continue
        if upper in "LHV":
            segments.append(("line", x, y, nx, ny))
            previous_control = None
        else:
            pairs = [(args[i] + ox, args[i + 1] + oy) for i in range(0, len(args) - 1, 2)]
            if upper in "ST":
                family = "C" if upper == "S" else "Q"
                if previous_control and previous_control[0] == family:
                    reflected = (2 * x - previous_control[1], 2 * y - previous_control[2])
                else:
                    reflected = (x, y)
                pairs = [reflected] + pairs
            if upper == "A":
                points = arc((x, y), args[0], args[1], args[2], args[3], args[4], (nx, ny))
                previous_control = None
            else:
                points = bezier([(x, y)] + pairs)
                family = "C" if upper in "CS" else "Q"
                previous_control = (family, pairs[-2][0], pairs[-2][1])
            px, py = x, y
            for qx, qy in points:
                segments.append(("curve", px, py, qx, qy))
                px, py = qx, qy
        x, y = nx, ny
    return segments


Offset = tuple[float, float]


def translation(attrs: str) -> Offset | None:
    transform = attribute(attrs, "transform")
    if transform is None:
        return 0.0, 0.0
    match = TRANSLATE_RE.match(transform)
    if not match:
        return None
    return float(match.group(1)), float(match.group(2) or 0.0)


def shapes(source: str):
    """Yield (tag, attrs, start, offset) for rect/path/line; translate() only."""
    stack: list[Offset | None] = []
    for match in TAG_RE.finditer(source):
        tag, attrs = match.group("tag").lower(), match.group("attrs")
        if tag in {"g", "svg"}:
            if match.group("close"):
                if stack:
                    stack.pop()
            elif not match.group("empty"):
                nested_svg = tag == "svg" and bool(stack)
                stack.append(None if nested_svg else translation(attrs))
            continue
        frame: Offset | None = (0.0, 0.0)
        for step in stack + [translation(attrs)]:
            if step is None or frame is None:
                frame = None
                break
            frame = (frame[0] + step[0], frame[1] + step[1])
        yield tag, attrs, match.start(), frame


def shifted(segments: list[Segment], frame: Offset) -> list[Segment]:
    dx, dy = frame
    return [(kind, x1 + dx, y1 + dy, x2 + dx, y2 + dy) for kind, x1, y1, x2, y2 in segments]


def connectors(source: str) -> list[tuple[int, str, list[Segment] | None]]:
    found: list[tuple[int, str, list[Segment] | None]] = []
    for tag, attrs, start, frame in shapes(source):
        if tag == "rect" or frame is None:
            continue
        if attribute(attrs, "marker-end") is None and attribute(attrs, "marker-start") is None:
            continue
        if "spoke" in (attribute(attrs, "class") or "").split():
            continue
        line = source.count("\n", 0, start) + 1
        if tag == "line":
            coords = [number(attrs, key) for key in ("x1", "y1", "x2", "y2")]
            if None in coords:
                continue
            x1, y1, x2, y2 = coords  # type: ignore[misc]
            segments: list[Segment] | None = [("line", x1, y1, x2, y2)]
            label = f"<line {x1:g},{y1:g} -> {x2:g},{y2:g}>"
        else:
            d = attribute(attrs, "d") or ""
            segments = path_segments(d)
            label = f'<path d="{d if len(d) <= 48 else d[:45] + "..."}">'
        if segments is None:
            found.append((line, label, None))
        elif segments:
            found.append((line, label, shifted(segments, frame)))
    return found


def stroked_nodes(source: str) -> list[Rect]:
    nodes: list[Rect] = []
    for tag, attrs, start, frame in shapes(source):
        if tag != "rect" or frame is None:
            continue
        x, y, w, h = (number(attrs, key) for key in ("x", "y", "width", "height"))
        if None in (x, y, w, h) or w < NODE_MIN_W or h < NODE_MIN_H:  # type: ignore[operator]
            continue
        stroke = (attribute(attrs, "stroke") or "none").strip().lower()
        if stroke in {"none", "transparent"} or number(attrs, "stroke-width") == 0:
            continue
        line = source.count("\n", 0, start) + 1
        nodes.append(Rect(x + frame[0], y + frame[1], w, h, line, start))
    return nodes


def rides_border(segment: Segment, node: Rect) -> str | None:
    _, x1, y1, x2, y2 = segment
    if abs(y1 - y2) <= AXIS_TOLERANCE:
        low, high = sorted((x1, x2))
        shared = min(high, node.right) - max(low, node.x)
        for edge, name in ((node.y, "top"), (node.bottom, "bottom")):
            if abs(y1 - edge) <= BORDER_TOLERANCE and shared > BORDER_MIN_RUN:
                return name
    if abs(x1 - x2) <= AXIS_TOLERANCE:
        low, high = sorted((y1, y2))
        shared = min(high, node.bottom) - max(low, node.y)
        for edge, name in ((node.x, "left"), (node.right, "right")):
            if abs(x1 - edge) <= BORDER_TOLERANCE and shared > BORDER_MIN_RUN:
                return name
    return None


def attached(px: float, py: float, node: Rect) -> bool:
    outside_x = max(node.x - px, 0.0, px - node.right)
    outside_y = max(node.y - py, 0.0, py - node.bottom)
    inside = min(px - node.x, node.right - px, py - node.y, node.bottom - py)
    return max(outside_x, outside_y) <= PORT_TOLERANCE and inside <= PORT_TOLERANCE


def port_edge(px: float, py: float, node: Rect) -> tuple[str, float, float]:
    distances = {
        "top": abs(py - node.y),
        "bottom": abs(py - node.bottom),
        "left": abs(px - node.x),
        "right": abs(px - node.right),
    }
    side = min(distances, key=distances.__getitem__)
    if side in {"top", "bottom"}:
        return side, node.w, px
    return side, node.h, py


def near_corner(px: float, py: float, node: Rect) -> tuple[float, float] | None:
    if not attached(px, py, node):
        return None
    for cx in (node.x, node.right):
        for cy in (node.y, node.bottom):
            if max(abs(px - cx), abs(py - cy)) < CORNER_CLEARANCE:
                return cx, cy
    return None


STACK_TOLERANCE = 1.0
SAMPLE_STEP = 1.0


def bounds(segments: list[Segment], pad: float) -> tuple[float, float, float, float]:
    xs = [v for _, x1, _, x2, _ in segments for v in (x1, x2)]
    ys = [v for _, _, y1, _, y2 in segments for v in (y1, y2)]
    return min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad


def distance_to_segment(px: float, py: float, segment: Segment) -> float:
    _, x1, y1, x2, y2 = segment
    dx, dy = x2 - x1, y2 - y1
    length_sq = dx * dx + dy * dy
    t = 0.0 if not length_sq else max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / length_sq))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def shared_run(a: list[Segment], b: list[Segment]) -> float:
    """Longest continuous stretch of connector a drawn within 1px of connector b."""
    left, top, right, bottom = bounds(b, STACK_TOLERANCE)
    a_left, a_top, a_right, a_bottom = bounds(a, 0.0)
    if a_right < left or a_left > right or a_bottom < top or a_top > bottom:
        return 0.0
    a_start, a_end = (a[0][1], a[0][2]), (a[-1][3], a[-1][4])
    b_start, b_end = (b[0][1], b[0][2]), (b[-1][3], b[-1][4])
    joints = [
        joint
        for joint, other in ((a_end, b_start), (a_start, b_end))
        if math.dist(joint, other) <= STACK_TOLERANCE
    ]
    boxes = [bounds([segment], STACK_TOLERANCE) for segment in b]

    def near(px: float, py: float) -> bool:
        if not (left <= px <= right and top <= py <= bottom):
            return False
        if any(math.dist((px, py), joint) < CORNER_CLEARANCE for joint in joints):
            return False
        return any(
            bx0 <= px <= bx1 and by0 <= py <= by1
            and distance_to_segment(px, py, segment) <= STACK_TOLERANCE
            for segment, (bx0, by0, bx1, by1) in zip(b, boxes)
        )

    longest = run = 0
    for _, x1, y1, x2, y2 in a:
        steps = max(1, math.ceil(math.hypot(x2 - x1, y2 - y1) / SAMPLE_STEP))
        for i in range(steps):
            if near(x1 + (x2 - x1) * i / steps, y1 + (y2 - y1) * i / steps):
                run += 1
                longest = max(longest, run)
            else:
                run = 0
    return longest * SAMPLE_STEP


def stacked_connectors(where: str, parsed: list[tuple[int, str, list[Segment]]]) -> list[str]:
    findings: list[str] = []
    for i, (line_a, label_a, segments_a) in enumerate(parsed):
        for line_b, label_b, segments_b in parsed[i + 1:]:
            shared = max(shared_run(segments_a, segments_b), shared_run(segments_b, segments_a))
            if shared > BORDER_MIN_RUN:
                findings.append(
                    f"{where}:{line_b}: connector {label_b} runs on top of {label_a}"
                    f" (line {line_a}) for about {shared:g}px - offset one route by at least"
                    f" {SHARED_PORT_MIN:g}px so each arrow stays traceable"
                )
    return findings


def shared_ports(where: str, nodes: list[Rect], ports: list[tuple]) -> list[str]:
    findings: list[str] = []
    for i, (node_a, ax, ay, line_a, label_a, role_a, id_a) in enumerate(ports):
        for node_b, bx, by, line_b, label_b, role_b, id_b in ports[i + 1:]:
            if node_a != node_b or id_a == id_b or role_a != role_b:
                continue
            node = nodes[node_a]
            side_a, length, along_a = port_edge(ax, ay, node)
            side_b, _, along_b = port_edge(bx, by, node)
            if side_a != side_b:
                continue
            minimum = SMALL_PORT_MIN if length < SMALL_EDGE else SHARED_PORT_MIN
            gap = abs(along_a - along_b)
            if gap < minimum:
                findings.append(
                    f"{where}:{line_b}: connector {label_b} attaches {gap:g}px from"
                    f" {label_a} (line {line_a}) on the {side_a} edge of node {node}"
                    f" (line {node.line}) - fan the ports at least {minimum:g}px apart"
                )
    return findings


def check_connectors(chunk: str, where: str, line_base: int) -> tuple[list[str], int]:
    """Original routing checks; returns (findings, connector count)."""
    nodes = stroked_nodes(chunk)
    for node in nodes:
        node.line += line_base
    findings: list[str] = []
    ports: list[tuple] = []
    parsed: list[tuple[int, str, list[Segment]]] = []
    conns = connectors(chunk)
    for ident, (line0, label, segments) in enumerate(conns):
        line = line0 + line_base
        at = f"{where}:{line}: connector {label}"
        if segments is None:
            findings.append(
                f"{at} has path data the checker cannot parse"
                f" - write it with absolute M/L/H/V/Q/C/A commands"
            )
            continue
        parsed.append((line, label, segments))
        for kind, x1, y1, x2, y2 in segments:
            if kind == "line" and abs(x1 - x2) > AXIS_TOLERANCE and abs(y1 - y2) > AXIS_TOLERANCE:
                findings.append(
                    f"{at} has a diagonal segment {x1:g},{y1:g} -> {x2:g},{y2:g}"
                    f" - route it as a rounded right-angle elbow"
                )
                break
        for segment in segments:
            if segment[0] != "line":
                continue
            hit = next(((node, side) for node in nodes if (side := rides_border(segment, node))), None)
            if hit:
                node, side = hit
                findings.append(
                    f"{at} runs along the {side} border of node {node} (line {node.line})"
                    f" - leave the node perpendicular to the edge the port sits on"
                )
                break
        ends = ((segments[0][1], segments[0][2]), (segments[-1][3], segments[-1][4]))
        for px, py in ends:
            corner = next(((node, c) for node in nodes if (c := near_corner(px, py, node))), None)
            if corner:
                node, (cx, cy) = corner
                findings.append(
                    f"{at} attaches at {px:g},{py:g}, within {CORNER_CLEARANCE:g}px of the"
                    f" {cx:g},{cy:g} corner of node {node} (line {node.line})"
                    f" - move the port onto the straight part of the edge"
                )
                break
        for (px, py), role in zip(ends, ("start", "end")):
            for index, node in enumerate(nodes):
                if attached(px, py, node):
                    ports.append((index, px, py, line, label, role, ident))
    findings.extend(shared_ports(where, nodes, ports))
    findings.extend(stacked_connectors(where, parsed))
    return findings, len(conns)


def segment_hits_rect(segment: Segment, r: Rect) -> bool:
    """Liang-Barsky clip: True when the segment touches/crosses the rect."""
    _, x1, y1, x2, y2 = segment
    dx, dy = x2 - x1, y2 - y1
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, x1 - r.x), (dx, r.right - x1), (-dy, y1 - r.y), (dy, r.bottom - y1)):
        if abs(p) < 1e-9:
            if q < 0:
                return False
        else:
            t = q / p
            if p < 0:
                if t > t1:
                    return False
                if t > t0:
                    t0 = t
            else:
                if t < t0:
                    return False
                if t < t1:
                    t1 = t
    return t1 - t0 > 1e-6


def check_mask_connectors(
    chunk: str, where: str, line_base: int, masks: list[Rect],
    conns: list[tuple[int, str, list[Segment] | None]],
) -> tuple[list[str], int]:
    """NEW: mask vs connectors. Returns (findings, pairs compared).

    Heuristics (documented per task):
    * A plate intersected by >= 2 distinct connectors covers several arrows.
      One connector through the plate is its documented purpose (masking the
      line under the label) and is legal.
    * A horizontal connector ON or OUTSIDE the plate (y <= top+0.5 or
      y >= bottom-0.5) within GRAZE_PX of the top/bottom edge, with more than
      GRAZE_MIN_RUN of horizontal run across the plate, grazes it: multi-line
      label pitch must exceed mask height + 6px. Interior passes are exempt.
    """
    findings: list[str] = []
    pairs = 0
    parsed = [(line + line_base, label, segs) for line, label, segs in conns if segs]
    for mask in masks:
        hits: list[tuple[int, str]] = []
        for line, label, segs in parsed:
            pairs += 1
            if any(segment_hits_rect(s, mask) for s in segs):
                hits.append((line, label))
            for kind, x1, y1, x2, y2 in segs:
                if abs(y1 - y2) > AXIS_TOLERANCE:
                    continue  # only horizontal runs graze top/bottom edges
                y = y1
                run = min(max(x1, x2), mask.right) - max(min(x1, x2), mask.x)
                if run <= GRAZE_MIN_RUN:
                    continue
                on_or_outside = y <= mask.y + EPSILON or y >= mask.bottom - EPSILON
                d = min(abs(y - mask.y), abs(y - mask.bottom))
                if on_or_outside and d <= GRAZE_PX:
                    edge = "top" if abs(y - mask.y) <= abs(y - mask.bottom) else "bottom"
                    findings.append(
                        f"{where}:{mask.line + line_base}: label mask {mask} is grazed on its"
                        f" {edge} edge by connector {label} (line {line}, {d:g}px away)"
                        f" - multi-line label pitch must be > mask height + {GRAZE_PX:g}px"
                    )
                    break
        if len(hits) >= 2:
            names = "; ".join(f"{label} (line {line})" for line, label in hits)
            findings.append(
                f"{where}:{mask.line + line_base}: label mask {mask} is crossed by"
                f" {len(hits)} different connectors: {names}"
                f" - one plate may mask only its own arrow; move it to a free segment"
            )
    return findings, pairs


TEXT_RE = re.compile(r"<text\b([^>]*)>(.*?)</text>", re.IGNORECASE | re.DOTALL)


def check_whitespace(chunk: str, where: str, line_base: int) -> list[str]:
    """NEW warning: SVG collapses whitespace unless xml:space='preserve'."""
    warnings: list[str] = []
    root = re.match(r"\s*<svg\b([^>]*)>", chunk, re.IGNORECASE)
    root_preserve = bool(root and re.search(r'xml:space\s*=\s*"preserve"', root.group(1)))
    for match in TEXT_RE.finditer(chunk):
        attrs, inner = match.group(1), match.group(2)
        if root_preserve or re.search(r'xml:space\s*=\s*"preserve"', attrs):
            continue
        content = html_mod.unescape(re.sub(r"<[^>]*>", "", inner))
        line = chunk.count("\n", 0, match.start()) + 1 + line_base
        reasons = []
        if re.search(r" {2,}", content):
            reasons.append("consecutive spaces")
        if any(ln.strip().startswith(("+", "-")) for ln in content.splitlines() if ln.strip()):
            reasons.append("+/- prefixed code lines")
        if reasons:
            warnings.append(
                f"{where}:{line}: WARNING <text> has {' and '.join(reasons)} but no"
                f' xml:space="preserve" - SVG collapses whitespace and the code/diff'
                f" semantics collapse with it"
            )
    return warnings


SVG_TOKEN_RE = re.compile(r"<svg\b|</svg\s*>", re.IGNORECASE)


def split_figures(source: str) -> list[tuple[int, str]]:
    """Top-level <svg>...</svg> chunks as (start offset, chunk). Nested svg kept inside."""
    figures: list[tuple[int, str]] = []
    depth = 0
    start = 0
    for match in SVG_TOKEN_RE.finditer(source):
        token = match.group(0).lower()
        if token.startswith("<svg"):
            if depth == 0:
                start = match.start()
            depth += 1
        else:
            if depth > 0:
                depth -= 1
                if depth == 0:
                    figures.append((start, source[start:match.end()]))
    return figures


def check_figure(chunk: str, where: str, line_base: int, mask_max_h: float):
    """All static checks inside ONE figure. Returns (findings, warnings, notices, stats)."""
    rects = parse_rects(chunk)
    for r in rects:
        r.line += line_base
    nodes = [r for r in rects if r.w >= NODE_MIN_W and r.h >= NODE_MIN_H]
    masks = [r for r in rects if MASK_MIN_W <= r.w <= MASK_MAX_W and MASK_MIN_H <= r.h <= mask_max_h]

    findings: list[str] = []
    notices: list[str] = []
    comparisons = 0
    for mask in masks:
        for node in nodes:
            if node.offset <= mask.offset:
                continue  # painted before the label; the label stays on top
            comparisons += 1
            dx, dy = overlap(mask, node)
            if dx <= 1.0 or dy <= 1.0 or contained(mask, node):
                continue  # fully contained = legal badge chip (original semantics)
            findings.append(
                f"{where}:{mask.line}: label mask {mask} is clipped by node "
                f"{node} declared later at line {node.line} (overlap {dx:g}x{dy:g}px)"
                f" - move the label onto a free segment of its connector"
            )
            break

    conns = connectors(chunk)
    mc_findings, mc_pairs = check_mask_connectors(chunk, where, line_base, masks, conns)
    findings.extend(mc_findings)
    routing_findings, n_conns = check_connectors(chunk, where, line_base)
    findings.extend(routing_findings)
    warnings = check_whitespace(chunk, where, line_base)

    if not nodes:
        notices.append(
            f"{where}: NO APPLICABLE OBJECTS - no rect >= {NODE_MIN_W:g}x{NODE_MIN_H:g} exists,"
            f" static geometry verified nothing (chart-type figure?)."
            f" Use --render or measure a rendered image; this is NOT 'geometry verified'."
        )
    elif comparisons == 0:
        notices.append(
            f"{where}: RULE NOT APPLICABLE (z-order) - {len(masks)} mask(s), {len(nodes)} node(s),"
            f" but 0 mask-vs-later-node comparisons (no mask inside the height window,"
            f" or every mask declared after every node)."
            f" 0 findings here does NOT mean the geometry is verified."
        )
    stats = {
        "masks": len(masks), "nodes": len(nodes), "comparisons": comparisons,
        "connectors": n_conns, "mask_connector_pairs": mc_pairs,
    }
    return findings, warnings, notices, stats


RENDER_PROBE = """
<script>
(function(){
  function run(){
    var out = [];
    var all = document.querySelectorAll('svg');
    var tops = [];
    for (var k=0;k<all.length;k++){
      if (!(all[k].parentElement && all[k].parentElement.closest('svg'))) tops.push(all[k]);
    }
    for (var i=0;i<tops.length;i++){
      var svg = tops[i];
      var vb = svg.viewBox && svg.viewBox.baseVal;
      if (!vb || !vb.width || !vb.height){ out.push({svg:i, error:'no viewBox'}); continue; }
      var ctm = svg.getScreenCTM();
      if (!ctm){ out.push({svg:i, error:'no screen CTM'}); continue; }
      var inv = ctm.inverse();
      var texts = svg.querySelectorAll('text');
      var recs = [];
      for (var j=0;j<texts.length;j++){
        var t = texts[j];
        var r = t.getBoundingClientRect();
        if (r.width===0 && r.height===0) continue;
        var p1 = new DOMPoint(r.left, r.top).matrixTransform(inv);
        var p2 = new DOMPoint(r.right, r.bottom).matrixTransform(inv);
        recs.push({x1:p1.x, y1:p1.y, x2:p2.x, y2:p2.y,
                   anchor: t.getAttribute('text-anchor')||'',
                   content: (t.textContent||'').trim().slice(0,40)});
      }
      out.push({svg:i, vb:{x:vb.x,y:vb.y,w:vb.width,h:vb.height}, texts:recs});
    }
    var pre = document.createElement('pre');
    pre.id = '__gate_render__';
    pre.textContent = JSON.stringify(out);
    document.body.appendChild(pre);
  }
  if (document.readyState === 'complete') run();
  else window.addEventListener('load', run);
})();
</script>
"""


def find_headless_shell() -> Path | None:
    """Newest Playwright-cached chrome-headless-shell; mac-arm64 first, linux64 fallback."""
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


def render_probe(page: Path, binary: Path) -> list[dict]:
    """Inject the probe into a page copy, run headless shell, parse the <pre>."""
    source = page.read_text(encoding="utf-8")
    if re.search(r"</body>", source, re.IGNORECASE):
        injected = re.sub(r"</body>", RENDER_PROBE + "</body>", source, count=1, flags=re.IGNORECASE)
    else:
        injected = source + RENDER_PROBE
    with tempfile.TemporaryDirectory(prefix="show-me-gate-") as tmp:
        copy = Path(tmp) / "probe.html"
        copy.write_text(injected, encoding="utf-8")
        cmd = [
            str(binary),
            "--use-mock-keychain", "--password-store=basic",  # mandatory: no keychain prompt
            "--disable-gpu", "--no-first-run", "--no-default-browser-check",
            # NOTE: --user-data-dir MUST use the =form; as two arguments the
            # headless shell counts the path as a second URL and dies with
            # "Multiple targets are not supported" (verified 2026-12-25).
            f"--user-data-dir={Path(tmp) / 'profile'}",
            "--dump-dom", "--virtual-time-budget=8000",
            copy.as_uri(),
        ]
        if sys.platform.startswith("linux"):
            cmd.insert(1, "--no-sandbox")
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
        except subprocess.TimeoutExpired:
            raise RuntimeError("headless shell timed out after 90s (hung page or external asset?)")
        dom = proc.stdout
        match = re.search(
            r'<pre id="__gate_render__">(.*?)</pre>', dom, re.DOTALL
        )
        if not match:
            raise RuntimeError(
                "render probe returned no <pre id=__gate_render__> "
                f"(exit {proc.returncode}; stderr tail: {proc.stderr[-300:].strip()!r})"
            )
        return json.loads(html_mod.unescape(match.group(1)))


def render_findings(records: list[dict], where: str, tol: float = 0.5):
    """Text outside the canvas in viewBox coordinates. Returns (findings, measured counts)."""
    findings: list[str] = []
    measured: dict[int, int] = {}
    for rec in records:
        idx = rec["svg"]
        if "error" in rec:
            findings.append(f"{where}: figure {idx + 1}: render probe error: {rec['error']}")
            measured[idx] = 0
            continue
        vb = rec["vb"]
        left, top = vb["x"], vb["y"]
        right, bottom = vb["x"] + vb["w"], vb["y"] + vb["h"]
        texts = rec["texts"]
        measured[idx] = len(texts)
        for t in texts:
            overs = []
            if left - t["x1"] > tol:
                overs.append(f"left by {left - t['x1']:.1f}px")
            if t["x2"] - right > tol:
                overs.append(f"right by {t['x2'] - right:.1f}px")
            if top - t["y1"] > tol:
                overs.append(f"top by {top - t['y1']:.1f}px")
            if t["y2"] - bottom > tol:
                overs.append(f"bottom by {t['y2'] - bottom:.1f}px")
            if overs:
                anchor_note = " (text-anchor=end edge overflow)" if t["anchor"] == "end" else ""
                findings.append(
                    f"{where}: figure {idx + 1}: rendered text {t['content']!r} leaves the"
                    f" canvas {', '.join(overs)}{anchor_note} - move it inside the viewBox"
                )
    return findings, measured


def main() -> int:
    parser = argparse.ArgumentParser(description="show-me geometry gate")
    parser.add_argument("file", help="HTML page to check")
    parser.add_argument("--render", action="store_true", help="also run the headless render probe")
    parser.add_argument("--mask-max-h", type=float, default=MASK_MAX_H_DEFAULT,
                        help=f"mask plate height window upper bound (default {MASK_MAX_H_DEFAULT:g})")
    args = parser.parse_args()

    page = Path(args.file)
    if not page.is_file():
        print(f"ERROR: file not found: {page}")
        return 2
    if args.mask_max_h < MASK_MIN_H:
        print(f"ERROR: --mask-max-h must be >= {MASK_MIN_H:g}")
        return 2
    source = page.read_text(encoding="utf-8")
    figures = split_figures(source)
    where = page.name

    findings: list[str] = []
    warnings: list[str] = []
    notices: list[tuple[int, str]] = []  # (figure index, text); -1 = page-level
    totals = {"masks": 0, "nodes": 0, "comparisons": 0, "connectors": 0, "mask_connector_pairs": 0}
    measured: dict[int, int] = {}

    if not figures:
        notices.append((-1, f"{where}: NO APPLICABLE OBJECTS - no <svg> found in the page"))

    for idx, (start, chunk) in enumerate(figures):
        line_base = source.count("\n", 0, start)
        f, w, n, stats = check_figure(chunk, where, line_base, args.mask_max_h)
        findings.extend(f)
        warnings.extend(w)
        notices.extend((idx, text) for text in n)
        for key in totals:
            totals[key] += stats[key]
        print(
            f"Figure {idx + 1} ({where}:{line_base + 1}): {stats['masks']} mask(s),"
            f" {stats['nodes']} node rect(s), {stats['comparisons']} z-order comparison(s),"
            f" {stats['connectors']} connector(s), {stats['mask_connector_pairs']} mask-connector pair(s)"
        )

    if args.render:
        binary = find_headless_shell()
        if binary is None:
            print("ERROR: --render needs chrome-headless-shell; none found under"
                  " ~/Library/Caches/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-mac-arm64/"
                  " or ~/.cache/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-linux64/."
                  " Install it with: python -m playwright install chromium-headless-shell")
            return 2
        try:
            records = render_probe(page, binary)
        except (RuntimeError, json.JSONDecodeError, OSError) as exc:
            print(f"ERROR: render probe failed: {exc}")
            return 2
        rf, measured = render_findings(records, where)
        findings.extend(rf)
        # A figure the probe actually measured is no longer "no applicable objects".
        notices = [
            (idx, text) for idx, text in notices
            if not ("NO APPLICABLE OBJECTS" in text and measured.get(idx, 0) > 0)
        ]
        for idx, count in sorted(measured.items()):
            print(f"Figure {idx + 1}: render probe measured {count} text element(s) against the viewBox")

    notice_texts = [text for _, text in notices]
    for item in findings + notice_texts + warnings:
        print(item)
    print(
        f"Summary: {where}: {len(figures)} figure(s); masks={totals['masks']},"
        f" nodes={totals['nodes']}, z-order comparisons={totals['comparisons']},"
        f" connectors={totals['connectors']}, mask-connector pairs={totals['mask_connector_pairs']},"
        f" rendered texts={sum(measured.values())};"
        f" {len(findings)} finding(s), {len(notices)} not-verified notice(s), {len(warnings)} warning(s)."
    )
    return 1 if (findings or notices) else 0


if __name__ == "__main__":
    sys.exit(main())
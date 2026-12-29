#!/usr/bin/env python3
"""Prose-budget gate for show-me pages (show-me discipline, new for show-me).

Adapted from diagram-design (MIT, Cathryn Lavery) in gate discipline only
(fail-closed, located findings, honest summary counts); the budget rules are
show-me's own:

* Lead (page-opening conclusion): paragraphs before the first <svg>/<figure>,
  plus any block whose class contains 'lead' or 'summary' - together <= 3
  sentences.
* Per figure: figcaption + the p immediately following the figure/svg may
  carry 1 caption sentence + <= 3 sentences of off-figure information,
  i.e. <= 4 sentences total; more is a finding.
* Table cells: one phrase per cell - <= 10 characters for CJK-containing
  cells (whitespace excluded), <= 6 words for Latin cells; a full sentence
  (terminal punctuation AND > 10 characters) is a finding regardless.

Sentence splitting: Chinese 。！？； ; English .!? with simple abbreviation
exemptions (Mr. e.g. i.e. etc. ...), ellipses and decimals kept intact.
This is a heuristic - documented limitation.

Exit codes: 0 = pass, 1 = findings (or nothing applicable to check),
2 = usage/env error. Summary reports how many blocks/cells were checked;
zero checkable objects => RULE NOT APPLICABLE, never a bare green.

Usage: python3 prose-budget.py page.html
"""

from __future__ import annotations

import argparse
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

ABBREV = {
    "mr.", "mrs.", "ms.", "dr.", "prof.", "e.g.", "i.e.", "etc.", "vs.",
    "fig.", "no.", "approx.", "sr.", "jr.", "st.", "dept.", "est.",
    "min.", "max.", "inc.", "ltd.", "co.", "corp.", "u.s.", "u.k.",
}
CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
VOID = {"br", "hr", "img", "input", "meta", "link", "use", "path", "rect",
        "line", "circle", "ellipse", "polyline", "polygon", "source", "wbr"}


def split_sentences(text: str) -> list[str]:
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return []
    parts: list[str] = []
    buf = ""
    i = 0
    while i < len(text):
        ch = text[i]
        buf += ch
        if ch in "。！？；":
            parts.append(buf)
            buf = ""
        elif ch in ".!?":
            if ch == "." and i + 1 < len(text) and text[i + 1] == ".":
                while i + 1 < len(text) and text[i + 1] == ".":
                    i += 1
                    buf += "."
                parts.append(buf)
                buf = ""
            else:
                word = re.search(r"([A-Za-z][A-Za-z.]*)$", buf)
                abbrev = bool(word and (
                    word.group(1).lower() in ABBREV
                    or (len(word.group(1)) == 2 and word.group(1)[0].isupper()
                        and word.group(1).endswith("."))
                ))
                decimal = (ch == "." and i > 0 and text[i - 1].isdigit()
                           and i + 1 < len(text) and text[i + 1].isdigit())
                nxt = text[i + 1:i + 2]
                if not abbrev and not decimal and (nxt in ("", " ") or ch in "!?"):
                    parts.append(buf)
                    buf = ""
        i += 1
    if buf.strip():
        parts.append(buf)
    return [p.strip() for p in parts if p.strip()]


def has_terminal_punct(text: str) -> bool:
    return bool(re.search(r"[。！？；]|[.!?][\"')\]]?(\s|$)", text.strip()))


class ProseParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks = []       # {kind, line, text}
        self.figures = []      # {line, kind, figcaption, following_p}
        self.first_visual_line = None
        self._in_head = False
        self._skip = 0         # script/style depth
        self._svg_depth = 0
        self._figure_depth = 0
        self._figure_stack = []
        self._pending_figure = None
        self._capture = None   # current block being captured
        self._lead_div = None  # (depth marker, block)
        self._tag_stack = []

    def _start_capture(self, kind, line, extra=None):
        block = {"kind": kind, "line": line, "text": ""}
        if extra:
            block.update(extra)
        self._capture = block
        return block

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        attrs = {k.lower(): (v or "") for k, v in attrs}
        line = self.getpos()[0]
        if tag == "head":
            self._in_head = True
        if self._in_head:
            return
        if tag in ("script", "style"):
            self._skip += 1
            return
        if self._skip:
            return
        if tag == "svg":
            self._svg_depth += 1
            if self._svg_depth == 1 and self._figure_depth == 0:
                if self.first_visual_line is None:
                    self.first_visual_line = line
                rec = {"line": line, "kind": "svg", "figcaption": "", "following_p": None}
                self.figures.append(rec)
                self._figure_stack.append(rec)
                self._pending_figure = None
            return
        if tag == "figure":
            self._figure_depth += 1
            if self._figure_depth == 1:
                if self.first_visual_line is None:
                    self.first_visual_line = line
                rec = {"line": line, "kind": "figure", "figcaption": "", "following_p": None}
                self.figures.append(rec)
                self._figure_stack.append(rec)
                self._pending_figure = None
            return
        if tag == "figcaption":
            block = self._start_capture("figcaption", line)
            if self._figure_stack:
                block["figure"] = self._figure_stack[-1]
            return
        if tag == "p":
            if self._lead_div is not None:
                return  # text belongs to the lead/summary div capture
            block = self._start_capture("p", line)
            if self._pending_figure is not None:
                block["caption_for"] = self._pending_figure
                self._pending_figure["following_p"] = block
                self._pending_figure = None
            return
        if tag in ("td", "th"):
            self._start_capture("cell", line)
            return
        if tag == "div":
            cls = attrs.get("class", "").lower()
            if ("lead" in cls or "summary" in cls) and self._lead_div is None:
                self._lead_div = len(self._tag_stack)
                self._start_capture("lead", line)
            self._pending_figure = None
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6", "table", "ul", "ol"):
            self._pending_figure = None
        if tag not in VOID:
            self._tag_stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag.lower() not in VOID and tag.lower() not in ("svg",):
            # svg handled via depth; self-closing svg rare
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag == "head":
            self._in_head = False
            return
        if tag in ("script", "style"):
            if self._skip:
                self._skip -= 1
            return
        if self._skip or self._in_head:
            return
        if tag == "svg":
            if self._svg_depth > 0:
                self._svg_depth -= 1
                if self._svg_depth == 0 and self._figure_depth == 0 and self._figure_stack:
                    self._pending_figure = self._figure_stack.pop()
            return
        if tag == "figure":
            if self._figure_depth > 0:
                self._figure_depth -= 1
                if self._figure_depth == 0 and self._figure_stack:
                    self._pending_figure = self._figure_stack.pop()
            return
        if tag in ("p", "figcaption", "td", "th") and self._capture is not None \
                and self._capture["kind"] in ("p", "figcaption", "cell"):
            block = self._capture
            self._capture = None
            self.blocks.append(block)
            if block["kind"] == "figcaption" and "figure" in block:
                block["figure"]["figcaption"] = block["text"]
            return
        if tag == "div" and self._lead_div is not None \
                and len(self._tag_stack) == self._lead_div + 1:
            block = self._capture
            self._capture = None
            self._lead_div = None
            if block:
                self.blocks.append(block)
        for idx in range(len(self._tag_stack) - 1, -1, -1):
            if self._tag_stack[idx] == tag:
                del self._tag_stack[idx:]
                break

    def handle_data(self, data):
        if self._in_head or self._skip:
            return
        if self._capture is not None:
            self._capture["text"] += data


def main() -> int:
    parser = argparse.ArgumentParser(description="show-me prose-budget gate")
    parser.add_argument("file")
    args = parser.parse_args()
    page = Path(args.file)
    if not page.is_file():
        print(f"ERROR: file not found: {page}")
        return 2
    source = page.read_text(encoding="utf-8")
    where = page.name
    pp = ProseParser()
    pp.feed(source)
    pp.close()

    findings: list[str] = []

    # --- lead budget -----------------------------------------------------
    lead_blocks = []
    for block in pp.blocks:
        if block["kind"] == "lead":
            lead_blocks.append(block)
        elif block["kind"] == "p" and "caption_for" not in block \
                and (pp.first_visual_line is None or block["line"] < pp.first_visual_line):
            lead_blocks.append(block)
    lead_sentences = 0
    for block in lead_blocks:
        n = len(split_sentences(block["text"]))
        lead_sentences += n
        print(f"lead block at {where}:{block['line']}: {n} sentence(s)")
    if lead_blocks and lead_sentences > 3:
        findings.append(
            f"{where}:{lead_blocks[0]['line']}: lead budget exceeded -"
            f" {lead_sentences} sentences across {len(lead_blocks)} lead block(s) (limit 3)"
            f" - cut the opening conclusion to <= 3 sentences"
        )

    # --- figure captions --------------------------------------------------
    captions_checked = 0
    for fig in pp.figures:
        cap = split_sentences(fig["figcaption"])
        following = fig["following_p"]
        extra = split_sentences(following["text"]) if following else []
        if not cap and not extra:
            continue
        captions_checked += 1
        total = len(cap) + len(extra)
        print(f"figure at {where}:{fig['line']}: figcaption {len(cap)} sentence(s)"
              f" + following p {len(extra)} sentence(s) = {total}")
        if total > 4:
            findings.append(
                f"{where}:{fig['line']}: figure caption budget exceeded - {total} sentences"
                f" (figcaption {len(cap)} + following p {len(extra)}; limit 4 = 1 caption + 3 info)"
                f" - move the extra information into the diagram or drop it"
            )

    # --- table cells ------------------------------------------------------
    cells_checked = 0
    for block in pp.blocks:
        if block["kind"] != "cell":
            continue
        text = block["text"].strip()
        if not text:
            continue
        cells_checked += 1
        compact = re.sub(r"\s", "", text)
        cjk = bool(CJK_RE.search(text))
        if has_terminal_punct(text) and len(compact) > 10:
            findings.append(
                f"{where}:{block['line']}: table cell holds a full sentence"
                f" ({len(compact)} chars, terminal punctuation): {text[:40]!r}"
                f" - one phrase per cell"
            )
            continue
        if cjk:
            if len(compact) > 10:
                findings.append(
                    f"{where}:{block['line']}: CJK table cell over budget -"
                    f" {len(compact)} chars (limit 10): {text[:40]!r}"
                )
        else:
            words = len(text.split())
            if words > 6:
                findings.append(
                    f"{where}:{block['line']}: Latin table cell over budget -"
                    f" {words} words (limit 6): {text[:40]!r}"
                )

    for item in findings:
        print(item)
    if not lead_blocks and captions_checked == 0 and cells_checked == 0:
        print(f"{where}: RULE NOT APPLICABLE - no lead paragraphs, no figure captions,"
              f" no table cells; nothing was checked.")
        print(f"Summary: {where}: 0 lead block(s), 0 caption(s), 0 cell(s) checked.")
        return 1
    print(
        f"Summary: {where}: {len(lead_blocks)} lead block(s) ({lead_sentences} sentence(s)),"
        f" {captions_checked} figure caption(s), {cells_checked} table cell(s) checked;"
        f" {len(findings)} finding(s)."
    )
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
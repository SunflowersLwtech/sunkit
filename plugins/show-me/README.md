# show-me

Delivery discipline for anything you show another person — diagrams, illustrated pages,
write-ups, reports. The information lives on the canvas; prose only carries what the
diagram cannot. Part of [sunkit](../../README.md).

The skill is written in Chinese (its trigger words included); it fires on asks like
「画个图」「画一下这个系统的架构」「把这个整理成材料给团队看」 as well as "show me".

## What it enforces

- **The test**: cover the prose — can the reader answer the page's question from the
  diagrams alone? If not, fix the diagram, not the prose.
- **Decide the one question first**, then the shape (structure / sequence / state machine
  / layered / comparison matrix / data chart). More than 9 nodes is usually two diagrams.
- **Numbers, states and constraints live on the canvas** — on edges and nodes, encoded
  through visual channels, not described in paragraphs.
- **Hard prose budgets**: a ≤3-sentence lead, a 1-sentence caption plus at most 3
  sentences of what the diagram cannot show per figure, table cells hold phrases not
  sentences.
- **Multi-diagram pages stay self-contained**: one set of identifiers across overview and
  detail diagrams, every required number somewhere on a canvas, everything inlined in
  one file.
- **Before delivery**: run the skill's own gates, render the page and look at it (a green
  validation script is not a geometry check), hunt down dangling references, keep
  implementation identifiers away from non-engineering readers, and ship no agent
  fingerprints.
- **Every page is published**: the self-contained HTML goes to FoldRender with
  `foldrender publish`, and the returned link ships together with the local file path.
  Private by default; widening access is an explicit choice. The host app's own artifact
  or canvas is never the delivery.

## One skill, three layers — no renderer plugins

Static delivery needs no renderer runtime: the agent writes HTML/SVG directly from the
vendored knowledge, and the browser renders it.

| Layer | What it holds |
|---|---|
| `SKILL.md` | Routing + the "express it well" discipline (information on the canvas, prose budgets, self-containment, reader-appropriate vocabulary, render-and-look) |
| `references/` | The full diagram-design knowledge set (62 files, 44 diagram types, MIT; verbatim except five files listed in NOTICE), the am STE writing rules (verbatim, MIT), a type index, mobile geometry, tooling notes |
| `gates/` | Own acceptance scripts, run for real: geometry (CJK-aware, per-figure, optional headless measurement), contrast, font loading, prose budget, self-containment |

Retired, with no adapters kept: the archify interactive runtime (desktop exploration is
covered by FoldRender canvases — `foldrender canvas`), the answer-me-with-html compiler
(its STE writing rules live in `references/am-ste/`), and draw.io as a drawing entry
point (`.drawio` stays a format-interchange path).

Routing in one line: a picture for chat/docs/mobile → write HTML/SVG from the type
references, export PNG; an explainer or report → a multi-figure page, `foldrender
publish`; click-through exploration on a desktop → publish, then `foldrender canvas`;
structured collaborative deliverables (sheet / doc / deck / data / motion / meeting /
design) → `foldrender new <kind>`; `.drawio` interchange → drawio-skill.

## Install

```
/plugin marketplace add SunflowersLwtech/sunkit
/plugin install show-me@sunkit
```

No companion plugins are required. The `foldrender` CLI publishes every page
([foldrender-kit](https://github.com/SunflowersLwtech/foldrender-kit)): install with
`curl -fsSL https://foldrender.dev/install.sh | sh`, then `foldrender login`. The
`foldrender-artifacts` skill and `foldrender help <command>` are the single source for
command semantics; this skill does not restate them.

## Scripts

| File | What it does |
|---|---|
| `scripts/export-png.py` | Exports the page's `<svg>` to PNG through the cached `chrome-headless-shell`; replaces the target only when the new PNG is complete; no playwright needed |
| `scripts/export_svg.py` | Standalone inline-safe SVG export; refuses to overwrite its source (vendored from diagram-design, MIT, one change listed in NOTICE) |
| `scripts/drawio_extract.py`, `scripts/mermaid_extract.py`, `scripts/excalidraw_extract.py` | Extract — never render — an existing diagram into a digest for redrawing (vendored from diagram-design, MIT) |

## Gates

`gates/geometry.py` (static + `--render`), `gates/contrast.py`, `gates/fontload.py`,
`gates/prose-budget.py`, `gates/selfcontained.py`. Python 3 standard library only.
`geometry.py --render`, `fontload.py` and `scripts/export-png.py` open the page in a
headless browser and **run its scripts**, so do not point them at untrusted HTML. They
block the page's external requests unless you pass `--allow-network` (a page that links
Google Fonts needs it). The other checks only read the file.

Exit 0 = pass, 1 = findings (including explicit RULE NOT APPLICABLE / NO APPLICABLE
OBJECTS notices — never a bare green), 2 = usage/environment error. A page that uses
system fonts on purpose passes `fontload.py` with `--system-fonts`; declared webfonts are
still checked. The three browser-based tools need a `chrome-headless-shell` in the
Playwright cache; the tooling notes walk the dependency chain and its fallbacks.

## Licenses

The discipline, routing and gates are own work. Vendored knowledge and scripts are MIT:
diagram-design (Cathryn Lavery) and answer-me-with-html's STE section — see
`skills/show-me/references/NOTICE` and `THIRD_PARTY_LICENSES.md`. Bundled brand icons carry
their own terms, listed there one by one.

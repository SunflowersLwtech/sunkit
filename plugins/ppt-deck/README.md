# ppt-deck

Build a short designed deck (a pitch, a roadshow, a review) that ships as an **editable PPTX** and a
**PDF with the same layout**.

Each slide is one list of elements in 1920x1080 px, drawn twice: as absolutely positioned HTML that
headless Chrome prints to the PDF, and as native PowerPoint objects through python-pptx. Every piece
of text is a text box, rules and leader lines are connectors, icons are SVG pictures with a PNG
fallback, and the only raster on a slide is its illustration. No slide is a picture of itself.

What the scripts prove before you hand it over:

- `check_fit` measures every line with the real font files, plus the extra space LibreOffice puts at
  each CJK/Latin boundary, and stops the build when anything would overflow its box.
- `lo_check.sh` opens the delivered PPTX in LibreOffice inside a container with no network and
  renders it next to the Chrome PDF, page by page, after checking by hash that it opened the
  delivered file.
- `inspect_pptx.py` reads the PPTX back: text boxes, SVG icons, connectors, how much of a slide the
  largest picture covers (fails a baked page), the file metadata, and a forbidden-word scan that
  must hit a control file before its zeros count.

The skill also covers text-free AI line-art illustrations: a SCENE/STYLE prompt template, cleanup
(white paper, stray marks, crop, upscale), and measuring points on the raw image so labels stay on
the drawing.

## Install

```
/plugin marketplace add SunflowersLwtech/sunkit
/plugin install ppt-deck@sunkit
```

## Needs

- Python 3.10+ with `python-pptx playwright pillow fonttools lxml`
- Chrome or Chromium (`CHROME_BIN`, or `google-chrome` / `chromium` on PATH, or
  `python -m playwright install chromium`)
- `poppler-utils` and `fontconfig`
- Docker, for the LibreOffice check (the image is built once from `scripts/libreoffice/Dockerfile`)

## Use

```bash
python -I skills/ppt-deck/scripts/build_deck.py out/            # the two-slide demo, offline
python -I skills/ppt-deck/scripts/inspect_pptx.py out/deck.pptx
bash skills/ppt-deck/scripts/lo_check.sh out/deck.pptx out/deck.pdf out/check <font dir> ...
```

Then replace the CONTENT section of `build_deck.py` with your slides. See
`skills/ppt-deck/SKILL.md` for the workflow and the traps.

## Licenses

The skill is Apache-2.0 like the rest of this repository. The icons in
`skills/ppt-deck/assets/icons/` are Material Symbols from
[google/material-design-icons](https://github.com/google/material-design-icons), Apache-2.0. No font
files are included; the skill tells you where to get them.

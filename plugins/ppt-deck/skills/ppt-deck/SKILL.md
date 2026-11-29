---
name: ppt-deck
description: Build a short designed deck (pitch, roadshow, review; about 1-10 slides) that ships as an editable PPTX plus a PDF with the same layout, optionally with AI-generated line-art illustrations. Fires on 「做几页 PPT」「路演 PPT」「汇报 PPT」「要能改的 PPTX」「PDF 和 PPTX 各一份」「PPT 配图」「AIGC 插图」「PPT 别是整页图片」, "make a pitch deck", "editable pptx", "slides as PPTX and PDF", "illustrate these slides", "the exported pptx can't be edited". Not for filling an existing corporate template, long content-heavy decks, A4 documents and one-pagers, reading or extracting a PPTX, or Google Slides / Keynote native files.
---

# ppt-deck: one layout table, two formats

A deck that is projected and sent as a PDF and also handed over as a PPTX someone will edit. The
usual routes each fail on one side. Slide exporters that print to PPTX put each page in as a picture
(Marp CLI's own README: a converted PPTX "usually consists of pre-rendered background images", and
its editable mode is experimental and needs LibreOffice). A PPTX built by hand drifts from the PDF.
Here every slide is one list of elements in 1920x1080 px, drawn twice: as absolutely positioned HTML
that headless Chrome prints to the PDF, and as native PowerPoint objects through python-pptx. Same
coordinates, so the two files cannot disagree about the layout.

**Use it** when the deck is short, designed rather than template-filled, and the PPTX has to stay
editable. **Don't**: a long or text-heavy deck that others will keep rewriting starts from an
existing template in PowerPoint / Keynote / Google Slides; if PowerPoint is on hand and the deck is
plain, make it there.

## What's here

| Thing | Path |
|---|---|
| Layout table -> PDF + PPTX, fit check, illustration prep. Edit its CONTENT section | `scripts/build_deck.py` |
| Coordinates off a raw illustration: crop box, station centres, edges | `scripts/measure_art.py` |
| PPTX opened by LibreOffice with no network, rendered next to the Chrome PDF | `scripts/lo_check.sh` (+ `scripts/libreoffice/Dockerfile`) |
| Editability readback and forbidden-word scan with a positive control | `scripts/inspect_pptx.py` |
| Four Material Symbols icons the demo uses (Apache-2.0) | `assets/icons/` |
| SCENE/STYLE prompt template, post-processing, placing labels on a drawing | `references/illustrations.md`: read before generating any illustration |
| Fonts for the PDF vs names in the PPTX, cutting static weights, icon sources | `references/fonts-icons.md`: read when choosing fonts or icons |
| Delivery checklist and the "not tested" wording | `references/acceptance.md`: read before calling it done |

Needs: Python with `python-pptx playwright pillow fonttools lxml` (tested 1.0.2 / 1.65.2 / 12.3 /
4.65 / 6.2), a Chrome or Chromium (`CHROME_BIN`, `google-chrome`/`chromium` on PATH, else
`python -m playwright install chromium`), `poppler-utils`, `fontconfig`, and Docker for the
LibreOffice check. `python -I scripts/build_deck.py out/` builds the two-slide demo offline from a
drawn placeholder illustration; start from that and replace the CONTENT section.

## Workflow

1. **Write content into the table, and break every line yourself.** Text boxes have word wrap off
   (`'\n'` in the string is the only line break), so Chrome, PowerPoint and LibreOffice break at the
   same places. A renderer that wraps on its own wraps differently in each program.
2. **Pick fonts twice.** The PDF embeds font files; the PPTX only names fonts, which the viewer's
   machine must have. `build_deck.py` prints which files and names it resolved; measuring, the PDF
   and the PPTX's Latin name must refer to the same family. Details: `references/fonts-icons.md`.
3. **Let `check_fit` stop the build.** Before anything is written, every line is measured with the
   real font files (falling back per character from the Latin font to the CJK font, as the browser
   does), plus 0.2 em for each CJK/Latin boundary, where LibreOffice inserts extra space that Chrome
   does not. A line wider or a box shorter than its content exits with the offending text. Shorten
   the text or widen the box; never lower the slack. Looking at the PDF does not catch this: in the
   deck this skill comes from, a status label that fit in the PDF lost its last character in
   LibreOffice, and the demo's first draft stopped on a heading that needed 275 px in a 230 px box.
   The same pass fails a character no deck font covers (an emoji: Chrome would quietly borrow some
   system font, and the PPTX would show a box) and a hand-broken line that starts with closing or
   ends with opening CJK punctuation.
4. **Illustrations carry no text.** One or two large line drawings per deck; every label is a text
   box placed from points measured on the raw image (`ANCHORS` in the script, filled in with
   `measure_art.py`). For real art without anchors the build refuses instead of guessing. Prompt
   template and cleanup: `references/illustrations.md`.
5. **Look at every page.** `pdftoppm -scale-to 960 -png out/deck.pdf out/p`, then read each PNG.
6. **Open the PPTX somewhere else.** `scripts/lo_check.sh out/deck.pptx out/deck.pdf out/check
   <latin font dir> <cjk font dir>` converts the delivered PPTX in LibreOffice inside a container
   started with `--network none`, renders both PDFs to the same width, and checks by sha256 that
   the file it opened is the file being delivered. Compare each `chrome-p-N` / `lo-p-N` pair.
7. **Read the PPTX back.** `python -I scripts/inspect_pptx.py out/deck.pptx --deny '<words>'
   --control <file that contains one of them> --also out/deck.pdf`: per-slide text boxes, pictures
   (and how many carry SVG), connectors, the largest picture's share of the slide, file metadata;
   FAIL on a baked page or a forbidden word, exit 2 when the control is not hit.
8. **Deliver with a "not tested" line** for every viewer you did not open it in (`references/acceptance.md`).

## Traps

- **The baked page.** The PPTX opens and looks perfect, which is why nobody checks; but each slide
  is one picture and not a word can be edited. `inspect_pptx.py` fails a slide whose largest picture
  covers 90% or more of it, or that has no text box.
- **Stale print.** Chrome caches `file://` URLs, so printing the same path after an edit can print
  the previous draft: exit 0, a fresh file, old words. `build_deck.py` renders from a new temp
  directory every run; keep that if you restructure it.
- **The file metadata ships too.** An untouched python-pptx file says `last_modified_by='Steve
  Canny'` and `comments='generated using python-pptx'`; that template is the default for every new
  file. The script clears author, last-modified-by and comments. Shape names, file names and the
  PDF title ship as well.
- **A word search with zero hits proves nothing on its own.** A wrong pattern or an unread format
  also returns zero. Search every part of the PPTX (slide XML, rels, `docProps`) and both the text
  layer and the raw bytes of the PDF, and require a hit on a control file first; `inspect_pptx.py`
  does all three.
- **LibreOffice in Docker hangs silently.** Under rootless Docker, `--user $(id -u)` maps soffice
  to a uid that cannot write the mount, and it sits at 0% CPU indefinitely (observed). Container
  root is already you there; keep the profile inside the container
  (`-env:UserInstallation=file:///tmp/lo-profile`) and put a timeout around the run. `lo_check.sh`
  does this.
- **Same dpi, different pictures.** Chrome prints 1920 px as 1440 pt; the PPTX page is 960 pt
  wide. Rendering both PDFs at one dpi gives images of different sizes; scale both to one width.
- **Labels measured on one image, art regenerated.** Anchors belong to one raw image; a new
  generation moves every station. Re-measure whenever the art changes.
- **Faint decorative marks from the image model.** Light grey ground lines float around the drawing
  and end up crossing labels and stretching the auto crop. `prep_art` drops light marks more than
  4 px from any dark stroke and prints how many pixels it dropped.
- **Type 3 CJK in the PDF.** Chrome embeds Noto CJK (a `.ttc` collection) as Type 3 fonts (observed
  with `pdffonts`). It displays and searches normally; poppler may warn "Bad bounding box". Not a
  defect.

## Stop conditions

- Deck content is the owner's. If a slide states something as done that is planned, say so once
  before delivery and let them decide; do not soften or inflate it on your own.
- Image generation that costs money (paid API calls, credits, free trial credit included) needs the
  owner's yes. A drawn placeholder (`placeholder_art` in the script) or a line drawing made with PIL
  or ImageMagick keeps the build moving.
- Never overwrite a delivered file. New versions get new names (`-v2`, `-final-<date>`); take
  checksums of earlier deliverables before a rebuild and compare after.

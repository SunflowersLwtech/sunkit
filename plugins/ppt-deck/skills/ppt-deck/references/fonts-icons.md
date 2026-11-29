# Fonts and icons

Read when choosing the deck's fonts or adding icons.

## Two decisions, not one

- **The PDF embeds font files.** Whatever `build_deck.py` resolves (it prints the paths) is what the
  PDF shows on every machine, and what `check_fit` measures with.
- **The PPTX only names fonts.** Each run carries a Latin name and an East Asian name (`a:ea`);
  PowerPoint looks them up on the machine that opens the file. Missing fonts are substituted, glyph
  widths change, and a line that fit can overflow its box. Nothing on a build machine can show what a
  particular viewer's PowerPoint substitutes (not tested here; see `acceptance.md`).

So: measure and embed with files you have, and write PPTX names the audience's machines have.
`DECK_PPTX_LATIN` / `DECK_PPTX_EA` override the names; by default they are the family names of the
resolved files. For a CJK deck opened on Macs, `DECK_PPTX_EA='PingFang SC'` names the system font;
for Windows audiences use a font Windows ships. Its widths differ a little from the font
`check_fit` measured, so leave visible slack in tight boxes. If the license allows, send the Latin
font files along with the PPTX.

Choosing files: `DECK_LATIN_REGULAR` / `DECK_LATIN_BOLD` / `DECK_CJK_REGULAR` / `DECK_CJK_BOLD`
take a path, with `#N` for a face inside a `.ttc`. Without them fontconfig picks (`fc-match`), and
when the family is missing it silently picks something else (DejaVu Sans on a stock Linux box). Read
the `font:` lines the build prints before trusting a layout. A Latin `.ttf`/`.otf` is loaded into
the page from its file; CJK fonts (and a Latin `.ttc`) are named by family, so they must be
installed, and the build stops when fontconfig serves a different file under that name than the one
it measured.

## Latin: Google Sans, or any font whose license allows embedding

Google Sans has been open source under the SIL OFL since 2025 (`ofl/googlesans` in
github.com/google/fonts). Its `TRADEMARKS.md` reserves the names "Google" and "Google Sans": using
the font in a deck is fine, but don't put those names into your product or company name.

The download is a variable font (`GoogleSans[GRAD,opsz,wght].ttf`, axes GRAD, opsz, wght). Cut
static weights before using it:

```bash
fonttools varLib.instancer 'GoogleSans[GRAD,opsz,wght].ttf' wght=400 opsz=24 GRAD=0 --static --update-name-table -o GoogleSans-400.ttf
fonttools varLib.instancer 'GoogleSans[GRAD,opsz,wght].ttf' wght=700 opsz=24 GRAD=0 --static --update-name-table -o GoogleSans-700.ttf
```

Each takes a minute or two. The results report themselves as "Google Sans Regular" / "Google Sans
Bold", with no `fvar` table. Why static: PIL measures a variable font at its default instance, so
the bold `check_fit` would measure would not be the bold Chrome draws. And Chrome embedded a
variable Latin font as Type 3 in the source deck, while the static instances went in as CID
TrueType (`pdffonts`).

## CJK

For the PDF, Noto Sans CJK SC (the same glyphs as Source Han Sans), Regular and Bold; `fc-match
'Noto Sans CJK SC:bold'` finds the `.ttc` and the face index. Chrome embeds it as Type 3. It
displays and searches fine; poppler may warn "Bad bounding box".

## Units

1 px of the 1920x1080 table = 6350 EMU (1920 px = 13.333 in = the 16:9 PowerPoint page). Type: 1 px
= 0.5 pt, so a 62 px title is 31 pt in the PPTX. Letter spacing in DrawingML is hundredths of a
point: 1 px = 50.

## Icons: Material Symbols Outlined (Apache-2.0)

From Google's repository, one SVG per icon and weight:

```
https://raw.githubusercontent.com/google/material-design-icons/master/symbols/web/<name>/materialsymbolsoutlined/<name>_wght300_24px.svg
```

Weight 300 is a thin line that sits well beside line-art illustrations. The files have
`viewBox="0 -960 960 960"`, one `<path>`, no fill. Put them in `assets/icons/` (or `--icons-dir`)
and refer to them by file stem. Use one colour (the ink) and no background circles.

How they land in the PPTX: each icon is a picture whose PNG (rendered by Chrome at 6x) carries an
`asvg:svgBlip` extension (`uri="{96DAC541-7B7A-43D3-8B79-37D633B846F1}"`, the extension Office
writes for SVG pictures) pointing at the SVG. Office versions that read SVG draw the vector and can
recolour it or convert it to shapes; others draw the PNG. The standalone SVG is written with a
positive viewBox origin (the path translated by +960) and an explicit fill, to be safe with readers
that handle a negative origin poorly. Not checked in PowerPoint here: LibreOffice rendered the icons,
and the SVG parts open in Chrome.

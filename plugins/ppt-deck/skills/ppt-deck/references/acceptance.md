# Acceptance: what to check before handing the deck over

Read before saying the deck is done. Each item names the observable that would differ if it failed.

## Checklist

1. **Build passes as is.** `build_deck.py` exits 0 with `check_fit` untouched. A loosened slack or a
   commented-out check makes the result unverified.
2. **Every Chrome page looked at.** `pdftoppm -scale-to 960 -png deck.pdf p`, open each PNG. What the
   fit check cannot see: a label on the wrong station, a leader line through text, a picture edge, an
   orphan word.
3. **LibreOffice agrees.** `scripts/lo_check.sh` prints `OK`, the page counts match, and each
   `chrome-p-N` / `lo-p-N` pair shows the same layout. Expected differences: slightly wider spacing
   at CJK/Latin boundaries, and slightly different anti-aliasing. Anything else (a clipped last
   character, a moved line, a missing icon) is a finding.
4. **The checked file is the delivered file.** `lo_check.sh` compares sha256 of the PPTX it opened
   against the one you passed. If you rebuild after checking, check again; a rebuild writes a new
   file even when nothing changed.
5. **Editable.** `scripts/inspect_pptx.py deck.pptx` shows, per slide: text boxes for every piece of
   text; pictures = illustrations + icons, with "with SVG" equal to the icon count; connectors for
   rules and leader lines; the largest picture well under 90% of the slide; no FAIL lines.
   Counting shapes does not prove an edit stays local, so edit once: in a copy, change one label
   with python-pptx (find the shape by its text; shapes are named `Text <first words>`), run
   `lo_check.sh` on the copy into another directory, and diff each `lo-p-N` against the original's
   (`ImageChops.difference(a, b).getbbox()`). Only that label's area may change; on the demo, one
   two-character edit changed a 27x14 px patch of a 960 px preview and nothing on the other page.
6. **Nothing private in the files.** Make a list: client and partner names, internal product and
   project names, people, host and tool names you would not print on a slide, and `python-pptx`.
   Run `inspect_pptx.py deck.pptx --deny '<a|b|c>' --control <file containing one of them> --also
   deck.pdf`. Control: an earlier draft that still had the word, or the untouched template
   (`python -c "from pptx import Presentation; Presentation().save('t.pptx')"` contains
   `python-pptx`). Exit 2 means the search saw nothing in the control, so its zeros mean nothing.
7. **Metadata.** The `metadata:` line shows the title you want and empty author / last-modified-by /
   comments. Check the PDF too: `pdfinfo deck.pdf` (Title is the HTML `<title>`, `--name`; Creator
   and Producer name HeadlessChrome and Skia, which is what Chrome writes and says nothing private).
8. **Variants differ only where intended.** When shipping two variants (two dates, two languages for
   one slide), `diff <(pdftotext -layout a.pdf -) <(pdftotext -layout b.pdf -)` shows only the
   intended lines. Run it once on two files that differ in more places, and see more lines, so you
   know the comparison can fail.
9. **Earlier deliverables untouched.** `md5sum` the previous versions before a rebuild, compare after.

## The "not tested" line

PowerPoint and Keynote do their own layout and font substitution. If you did not open the PPTX in
them, say so in the hand-over, one line each, with what was checked instead:

> Not tested: PowerPoint and Keynote (not available here). Checked instead: LibreOffice 7.4 render,
> page by page, matches the PDF. On a machine without the deck's Latin font, PowerPoint substitutes
> it and tight labels may crowd; the font files are attached.

Ask whoever will edit the PPTX to open it once on their own machine well before it matters (the
night before, not the morning of), so substitution surprises surface while there is time to fix them.

If a Mac is available, Keynote can be scripted to open the PPTX and export a PDF to compare page by
page (`osascript`). That launches a visible app on that machine, so ask its owner first.

# Illustrations: generated line art, labels as text boxes

Read before generating an illustration for a slide.

Why a drawing at all: a deck made only of icon tiles, rounded cards and emoji reads as generated
boilerplate. One large technical drawing per slide carries the idea, and because the drawing has no
text in it, every label stays an editable text box on top of it.

## The prompt: SCENE + STYLE

Two paragraphs. SCENE changes per slide; STYLE is pasted verbatim into every prompt of the deck so
the drawings match each other and the slide's two colours.

**SCENE**, what to write:
- Concrete objects with counts and positions: "FIVE evenly spaced square work stations ... left to
  right", "TWO separate platforms ... with a clear empty gap between them".
- Which single element is the accent ("station 3 is filled flat bright blue"); the slide's live or
  delegated item should be that one, so a label can point at it.
- Abstract stand-ins for anything that would otherwise get text: documents are "a blank sheet with
  a few abstract horizontal bars (not letters)", agents are "a cube with a small abstract hub symbol
  on top", people are "a minimal standing person figure (no face details)".
- End with "Nothing else in the scene."

**STYLE (strict)**, fill in the four values and keep the rest word for word:

```text
STYLE (strict): isometric technical line illustration for a keynote slide. Pure white background (#FFFFFF), completely flat: no gradients, no drop shadows, no glow, no photorealism, no 3D render, no rounded app-icon tiles, no emoji, no cartoon robots with faces. Fine uniform line art in deep {INK NAME} ({INK_HEX}), consistent thin stroke weight, crisp vector look. Exactly ONE accent color: {ACCENT NAME} ({ACCENT_HEX}), used sparingly as flat fills on a few highlighted elements. Light gray ({GROUND_HEX}) allowed only for faint ground lines. ABSOLUTELY NO text, letters, numbers, words, labels, logos or UI writing anywhere in the image. Generous negative space; leave the top 15% and bottom 20% of the canvas empty white. Wide {ASPECT} landscape canvas, highest resolution.
```

Values that matched the demo palette: ink `#0B2545` (deep navy), accent `#1A73E8` (bright blue),
ground `#DADCE0`, aspect `21:9`. Use the slide's own two accent colours, so the drawing's lines and
the slide's titles and leader lines are the same ink.

Instructions around the prompt (to an agent or a chat image tool): one image only, as wide as the
model allows, regenerate if any text or letter-like mark appears, save it under a known name.

Example SCENE (the demo's pipeline):

```text
SCENE: one low, wide isometric platform (a thin slab, outline only) seen from the front-left, running horizontally across the middle of the canvas. On it, a straight conveyor track runs left to right carrying FIVE evenly spaced square work stations (small isometric cubes, outlined in navy). Stations 1, 3 and 4 are automated agents: each cube has a small abstract node symbol on top (a circle with three short radiating lines), no faces. Stations 2 and 5 are human checkpoints: a simple standing person figure (minimal line, no face details) beside a small gate. Station 3 is the active one: its cube is filled flat bright blue. Below the track, along the front edge of the platform, runs one thin continuous ledger strip divided into five segments, each segment with a tiny check mark, one segment under each station. A thin navy arrow line connects the stations left to right. Nothing else in the scene.
```

Other scene shapes that worked: two platforms with an arc carrying a small envelope from one
station to a building on the second platform (handing work to another organisation); an exploded
stack of three slabs on one axis joined by thin vertical lines (layers of a system).

## What comes back (measured on three generations with one model)

- Each image came out right on the first try, about 75-113 s each, with no text in any of them
  (checked by eye at full size; no OCR was available).
- 21:9 was asked for; 16:9 came back (1376x768 JPEG). Plan the crop, not the canvas.
- The paper is not pure white (JPEG noise), and faint grey dashes float around the drawing.

Any image model or agent that follows a long prompt will do. With none available or allowed, draw
it: `placeholder_art()` in `build_deck.py` shows the style with PIL (polygons and lines in the two
colours), and ImageMagick's `-draw` does the same from the shell.

## Cleanup (`prep_art` in build_deck.py)

In this order, each for a reason you can see on a white slide:
1. Pixels whose darkest channel is above 236 become pure white: otherwise the picture's rectangle
   shows as a faint box on the white page.
2. Light marks (darkest channel 150-236) more than 4 px from any dark stroke become white: the
   decorative ground lines. Anti-aliased edges of real strokes sit within 4 px and survive. The
   build prints how many pixels were dropped; a large number on a drawing that has grey fills on
   purpose means this step is eating them, so turn it off for that image.
3. Crop to the drawing: the bounding box of what is left plus 12 px, or a crop box you pass.
4. Upscale 2x with Lanczos, then snap again at 248, because Lanczos rings into near-white.

## Labels on the drawing

Measure on the raw image, place through the mapping, never by eye on the slide:

```bash
python -I scripts/measure_art.py art/pipeline.raw.jpg                     # size, crop box
python -I scripts/measure_art.py art/pipeline.raw.jpg --col 277 482 687   # top / bottom ink per column
python -I scripts/measure_art.py art/pipeline.raw.jpg --row 466           # ink runs along one row
```

A row through a ledger strip lists the segment borders (narrow runs, ~4 px) and the check marks
(wider runs, ~9 px); the check marks' centres are the station centres. A column through a station
gives the top of its figure and the slab's front edge. On the demo's real illustration, these came
within 2 px of centres measured by hand, and the auto crop within 3 px of a hand crop.

Write the points into `ANCHORS[<name>]` (`under`: slab edge below each station, `top`: top of each
station, or whatever names your slides use). `Placed(art, x, y, width).at(rx, ry)` maps a raw-image
point to slide px through the crop and the scale, so moving or resizing the picture keeps the labels
on their stations. Size pictures by width, not by a scale factor: a fixed factor that fits the
placeholder pushes a wider real drawing off the slide.

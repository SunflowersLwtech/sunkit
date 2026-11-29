#!/usr/bin/env python3
"""Read coordinates off a raw illustration, so labels and leader lines can be placed on the drawing.

usage: measure_art.py RAW [--row Y ...] [--col X ...] [--ink N]

Always prints the image size and the drawing's bounding box under build_deck.py's rules (JPEG
paper noise above 236 counts as white; light marks more than 4 px from any dark stroke are dropped
as decoration), padded by 12 px: the crop box build_deck.py picks when you give it none.
--row Y   ink runs along row Y as x ranges with their centres; run it across a row every station
          crosses (a ledger strip, a track) to get one centre per station
--col X   the top-most and bottom-most ink y in column X: the top of a station, a slab's front edge
--ink N   what counts as ink for --row/--col: min channel below N (default 200, which ignores faint
          grey ground lines like #DADCE0 and keeps navy linework and blue fills)
All coordinates are raw-image px, the ones build_deck.py's ANCHORS and crop boxes take.
"""
import argparse
from PIL import Image, ImageChops, ImageFilter


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('raw')
    ap.add_argument('--row', type=int, nargs='*', default=[])
    ap.add_argument('--col', type=int, nargs='*', default=[])
    ap.add_argument('--ink', type=int, default=200)
    a = ap.parse_args()
    im = Image.open(a.raw).convert('RGB')
    r, g, b = im.split()
    lo = ImageChops.darker(ImageChops.darker(r, g), b)   # darkest channel per pixel
    print(f'size {im.width}x{im.height}')
    near = lo.point(lambda v: 255 if v < 150 else 0).filter(ImageFilter.MaxFilter(9))
    drawn = lo.point(lambda v: 255 if v <= 236 else 0)
    stray = ImageChops.subtract(drawn, near)
    print(f'stray light pixels (dropped by build_deck.py): {sum(stray.histogram()[255:])}')
    box = ImageChops.subtract(drawn, stray).getbbox()
    if box is None:
        print('no drawing found (everything is near-white)')
        return
    x0, y0, x1, y1 = box
    pad = 12
    print(f'drawing bbox x {x0}-{x1}, y {y0}-{y1}; crop with pad {pad}: '
          f'({max(0, x0 - pad)}, {max(0, y0 - pad)}, {min(im.width, x1 + pad)}, {min(im.height, y1 + pad)})')
    px = lo.load()
    for y in a.row:
        runs, start = [], None
        for x in range(im.width + 1):
            ink = x < im.width and px[x, y] < a.ink
            if ink and start is None:
                start = x
            elif not ink and start is not None:
                runs.append((start, x - 1))
                start = None
        print(f'row {y}: {len(runs)} ink run(s)')
        for s, e in runs:
            print(f'  x {s}-{e}  centre {(s + e) / 2:g}  width {e - s + 1}')
    for x in a.col:
        ys = [y for y in range(im.height) if px[x, y] < a.ink]
        print(f'col {x}: ' + (f'ink from y {ys[0]} to y {ys[-1]}' if ys else 'no ink'))


if __name__ == '__main__':
    main()

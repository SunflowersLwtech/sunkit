#!/usr/bin/env python3
"""Read a PPTX back and say whether it is really editable, and whether it leaks words it must not.

usage: inspect_pptx.py DECK.pptx [--deny REGEX --control FILE] [--also FILE ...]

Per slide: text boxes, pictures (how many carry an SVG via asvg:svgBlip), connectors, other shapes,
and the share of the slide the largest picture covers. Then the file metadata (author, last
modified by, comments, title).
FAIL when a picture covers >= 90% of a slide or a slide has no text box: that is a page baked into
an image (what Marp-style exporters produce), not an editable slide.
--deny REGEX   case-insensitive search through every part of the PPTX (XML, rels, metadata) and of
               each --also file (.pdf: the pdftotext text layer and the raw bytes; others: bytes)
--control FILE the same search must hit this file at least once (an earlier draft, or a file you
               made that contains one of the words); a search that cannot see anything also
               reports zero hits, so a zero without a hit on the control proves nothing
exit 0 clean, 1 findings, 2 usage or control failure
"""
import argparse, re, subprocess, sys, zipfile
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

SVG_EXT = '{96DAC541-7B7A-43D3-8B79-37D633B846F1}'


def structure(path):
    prs = Presentation(path)
    area = prs.slide_width * prs.slide_height
    fails, rows = [], []
    for i, s in enumerate(prs.slides, 1):
        n = dict(text=0, picture=0, svg=0, connector=0, other=0)
        biggest = 0.0
        for sh in s.shapes:
            if sh.shape_type == MSO_SHAPE_TYPE.PICTURE:
                n['picture'] += 1
                n['svg'] += SVG_EXT in sh._element.xml
                biggest = max(biggest, sh.width * sh.height / area)
            elif sh.shape_type == MSO_SHAPE_TYPE.TEXT_BOX:
                n['text'] += 1
            elif sh.shape_type == MSO_SHAPE_TYPE.LINE or sh._element.tag.endswith('}cxnSp'):
                n['connector'] += 1
            else:
                n['other'] += 1
        rows.append(f'slide {i}: {n["text"]} text boxes, {n["picture"]} pictures ({n["svg"]} with SVG), '
                    f'{n["connector"]} connectors, {n["other"]} other; largest picture {biggest:.0%} of the slide')
        if biggest >= 0.9:
            fails.append(f'slide {i}: a picture covers {biggest:.0%} of the slide (baked page?)')
        if n['text'] == 0:
            fails.append(f'slide {i}: no text boxes')
    cp = prs.core_properties
    rows.append(f'metadata: title={cp.title!r} author={cp.author!r} last_modified_by={cp.last_modified_by!r} '
                f'comments={cp.comments!r}')
    return rows, fails


def texts(path):
    """(label, text) pairs to search in one file."""
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            for name in z.namelist():
                yield f'{path}:{name}', z.read(name).decode('utf-8', 'replace')
        return
    raw = open(path, 'rb').read()
    yield f'{path}:bytes', raw.decode('latin-1')
    if path.lower().endswith('.pdf'):
        out = subprocess.run(['pdftotext', '-q', path, '-'], capture_output=True, text=True)
        if out.returncode != 0:
            sys.exit(f'pdftotext failed on {path}')
        yield f'{path}:text', out.stdout


def scan(rx, path):
    hits = []
    for label, t in texts(path):
        for m in rx.finditer(t):
            hits.append(f'{label}: {m.group(0)!r}')
    return hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('deck')
    ap.add_argument('--deny')
    ap.add_argument('--control')
    ap.add_argument('--also', nargs='*', default=[])
    a = ap.parse_args()
    if bool(a.deny) != bool(a.control):
        sys.exit('--deny and --control go together')
    rows, fails = structure(a.deck)
    print('\n'.join(rows))
    if a.deny:
        rx = re.compile(a.deny, re.I)
        ctl = scan(rx, a.control)
        if not ctl:
            print(f'CONTROL FAILED: --deny found nothing in {a.control}; the search is blind, its zeros mean nothing')
            sys.exit(2)
        print(f'control: {len(ctl)} hit(s) in {a.control} (the search can see)')
        for f in [a.deck] + a.also:
            hits = scan(rx, f)
            print(f'deny: {len(hits)} hit(s) in {f}')
            fails += [f'deny hit {h}' for h in hits]
    for f in fails:
        print('FAIL', f)
    sys.exit(1 if fails else 0)


if __name__ == '__main__':
    main()

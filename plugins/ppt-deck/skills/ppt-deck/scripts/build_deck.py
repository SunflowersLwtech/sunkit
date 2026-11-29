#!/usr/bin/env python3
"""One layout table -> a PDF (HTML printed by headless Chrome) and an editable PPTX (python-pptx).

usage: build_deck.py <outdir> [--name NAME] [--art-dir DIR] [--icons-dir DIR]

Edit the CONTENT section, keep the rest. A slide is a list of elements in 1920x1080 px; the same
list is drawn twice:
  * as absolutely positioned HTML, which Chrome prints to <NAME>.pdf
  * as native PowerPoint objects in <NAME>.pptx: every piece of text is a text box, rules and
    leader lines are connectors, icons are SVG pictures with a 6x PNG fallback, and the only
    raster on a slide is its illustration. Nothing is flattened into a page image.
check_fit() measures every text line with the real font files before either renderer runs and
stops the build if a line or a box would overflow, a character has no glyph in the deck's fonts, or
a hand-broken line starts with closing (or ends with opening) CJK punctuation.

Fonts (fontconfig picks them unless an env var names a file; append #N for a face in a .ttc):
  DECK_LATIN_REGULAR / DECK_LATIN_BOLD   default fc-match 'Google Sans' / 'Google Sans:bold'
  DECK_CJK_REGULAR / DECK_CJK_BOLD       default fc-match 'Noto Sans CJK SC' / '...:bold'; must be
                                         installed, since Chrome picks CJK fonts by family name (the
                                         build checks fontconfig serves that very file)
  DECK_PPTX_LATIN / DECK_PPTX_EA         font names written into the PPTX (default: the family
                                         names of the fonts above; write the name the audience's
                                         machines have, e.g. 'PingFang SC' for Macs)
Chrome: CHROME_BIN, else google-chrome / chromium on PATH, else Playwright's own Chromium.
Illustrations: <art-dir>/<name>.raw.(jpg|png); a missing one is replaced by a line-art placeholder
so the skeleton builds offline.
Units: 1 px = 6350 EMU (1920 px = 13.333 in), 1 px of type = 0.5 pt.
"""
import argparse, html, math, os, pathlib, re, shutil, subprocess, sys, tempfile
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont
from fontTools.ttLib import TTFont
from lxml import etree
from playwright.sync_api import sync_playwright
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.opc.package import Part
from pptx.oxml.ns import qn
from pptx.util import Emu, Pt

HERE = pathlib.Path(__file__).resolve().parent
W, H, EMU = 1920, 1080, 6350

ap = argparse.ArgumentParser()
ap.add_argument('outdir')
ap.add_argument('--name', default='deck')
ap.add_argument('--art-dir', default=str(HERE.parent / 'assets' / 'art'))
ap.add_argument('--icons-dir', default=str(HERE.parent / 'assets' / 'icons'))
ARGS = ap.parse_args()
OUTDIR = pathlib.Path(ARGS.outdir).resolve()
OUTDIR.mkdir(parents=True, exist_ok=True)
# a fresh directory every run: Chrome caches file:// URLs, so re-printing the same path after an
# edit can print the previous draft
WORK = pathlib.Path(tempfile.mkdtemp(prefix='deck-build-'))


# ---------------------------------------------------------------- fonts
def resolve_font(env, pattern):
    """(path, face index, family name) for one face: the env var wins, else fontconfig."""
    v = os.environ.get(env)
    if v:
        path, _, idx = v.partition('#')
        path, idx = pathlib.Path(path), int(idx or 0)
    else:
        out = subprocess.run(['fc-match', '-f', '%{file}\t%{index}', pattern],
                             capture_output=True, text=True, check=True).stdout
        path, idx = out.split('\t')
        path, idx = pathlib.Path(path), int(idx)
    fam = TTFont(path, fontNumber=idx, lazy=True)['name'].getBestFamilyName()
    return path, idx, fam


LATIN = {False: resolve_font('DECK_LATIN_REGULAR', 'Google Sans'),
         True: resolve_font('DECK_LATIN_BOLD', 'Google Sans:bold')}
CJK = {False: resolve_font('DECK_CJK_REGULAR', 'Noto Sans CJK SC'),
       True: resolve_font('DECK_CJK_BOLD', 'Noto Sans CJK SC:bold')}
PPTX_LATIN = os.environ.get('DECK_PPTX_LATIN', LATIN[False][2])
PPTX_EA = os.environ.get('DECK_PPTX_EA', CJK[False][2])
_LATIN_CMAP = set(TTFont(LATIN[False][0], fontNumber=LATIN[False][1])['cmap'].getBestCmap())
_CJK_CMAP = set(TTFont(CJK[False][0], fontNumber=CJK[False][1])['cmap'].getBestCmap())
NO_LINE_START = set('，。、；：？！）」』】》〉’”…')   # closing punctuation never starts a line
NO_LINE_END = set('（「『【《〈‘“')                    # opening punctuation never ends one
_FONTS = {}


def _font(kind, bold, size):
    key = (kind, bold, size)
    if key not in _FONTS:
        path, idx, _ = (LATIN if kind == 'latin' else CJK)[bold]
        _FONTS[key] = ImageFont.truetype(str(path), size, index=idx)
    return _FONTS[key]


def _kinds(s):
    return ['latin' if ord(ch) in _LATIN_CMAP else 'cjk' for ch in s]


def tw(s, size, bold=False, spacing=0):
    """Rendered width in px, falling back per character the way the browser does."""
    w, run, kind = 0.0, '', None
    for ch, k in zip(s, _kinds(s)):
        if run and k != kind:
            w += _font(kind, bold, size).getlength(run)
            run = ''
        kind = k
        run += ch
    if run:
        w += _font(kind, bold, size).getlength(run)
    return w + spacing * len(s)


def lo_slack(s, size):
    """LibreOffice adds ~0.2em of autospace at every CJK/Latin boundary; reserve it."""
    ks = [k for ch, k in zip(s, _kinds(s)) if ch != ' ']
    return sum(1 for a, b in zip(ks, ks[1:]) if a != b) * size * 0.2


# ---------------------------------------------------------------- the layout table
class Slide:
    def __init__(self):
        self.els = []

    def rect(self, x, y, w, h, fill):
        self.els.append(dict(t='rect', x=x, y=y, w=w, h=h, fill=fill))

    def line(self, x1, y1, x2, y2, color='#DADCE0', sw=1):
        self.els.append(dict(t='line', x1=x1, y1=y1, x2=x2, y2=y2, color=color, sw=sw))

    def icon(self, name, x, y, size, color):
        self.els.append(dict(t='icon', name=name, x=x, y=y, size=size, color=color))

    def image(self, src, x, y, w, h):
        self.els.append(dict(t='image', src=src, x=x, y=y, w=w, h=h))

    def text(self, x, y, w, h, s, size, color, bold=False, align='l', valign='t', lh=1.3, spacing=0):
        """s: a str (one style; '\\n' breaks lines) or a list of lines, each a list of (text, color, bold)."""
        lines = [[(ln, color, bold)] for ln in s.split('\n')] if isinstance(s, str) else s
        self.els.append(dict(t='text', x=x, y=y, w=w, h=h, lines=lines, size=size, align=align,
                             valign=valign, lh=lh, spacing=spacing))


def check_fit(slides):
    """Every line must fit its box with the LibreOffice slack; every box must hold its lines; every
    character must have a glyph in the Latin or the CJK font (else Chrome silently picks some other
    system font and the PPTX shows a box); no line may start with closing or end with opening
    CJK punctuation (lines are broken by hand, so nothing else enforces it)."""
    bad = []
    for si, sl in enumerate(slides, 1):
        for e in sl.els:
            if e['t'] != 'text':
                continue
            for ln in e['lines']:
                s = ''.join(r[0] for r in ln)
                missing = sorted({ch for ch in s if ord(ch) not in _LATIN_CMAP and ord(ch) not in _CJK_CMAP})
                if missing:
                    bad.append(f'slide {si}: "{s}" has characters no deck font covers: {" ".join(missing)}')
                st = s.strip()
                if st and (st[0] in NO_LINE_START or st[-1] in NO_LINE_END):
                    bad.append(f'slide {si}: "{s}" starts with closing or ends with opening punctuation')
                need = sum(tw(r[0], e['size'], r[2], e['spacing']) for r in ln) + lo_slack(s, e['size'])
                if need > e['w'] + 0.5:
                    bad.append(f'slide {si}: "{s}" needs {need:.0f}px, box is {e["w"]:.0f}px wide')
            tall = len(e['lines']) * e['size'] * e['lh']
            if tall > e['h'] + 1:
                bad.append(f'slide {si}: "{e["lines"][0][0][0]}..." needs {tall:.0f}px, box is {e["h"]:.0f}px tall')
    if bad:
        sys.exit('check_fit failed:\n  ' + '\n  '.join(bad))


# ---------------------------------------------------------------- illustrations
def placeholder_art(path):
    """Isometric line-art stand-in (navy lines, one bright-blue fill): five stations on a slab
    with a ledger strip. Returns its anchors in raw-image coordinates: 'under' = the slab's front
    edge below each station, 'top' = the top corner of each station's cube."""
    im = Image.new('RGB', (1376, 768), 'white')
    d = ImageDraw.Draw(im)
    navy, blue = (14, 32, 54), (26, 115, 232)
    d.polygon([(150, 470), (1150, 470), (1230, 560), (230, 560)], outline=navy, width=3)
    under, top_pts = [], []
    for i in range(5):
        cx, cy, r = 300 + i * 190, 420, 46
        top = [(cx, cy - r), (cx + r, cy - r // 2), (cx, cy), (cx - r, cy - r // 2)]
        d.polygon(top, outline=navy, width=3, fill=blue if i == 2 else None)
        d.line([(cx - r, cy - r // 2), (cx - r, cy + r // 2), (cx, cy + r), (cx + r, cy + r // 2),
                (cx + r, cy - r // 2)], fill=navy, width=3)
        d.line([(cx, cy), (cx, cy + r)], fill=navy, width=3)
        if i < 4:
            d.line([(cx + r + 10, cy + 10), (cx + 190 - r - 10, cy + 10)], fill=navy, width=2)
        d.rectangle([cx - 70, 515, cx + 70, 540], outline=navy, width=2)
        d.line([(cx - 8, 528), (cx - 2, 534), (cx + 10, 521)], fill=navy, width=3)
        under.append((cx, 560))
        top_pts.append((cx, cy - r))
    im.save(path)
    return {'under': under, 'top': top_pts}


def min_channel(img):
    r, g, b = img.split()
    return ImageChops.darker(ImageChops.darker(r, g), b)


def snap_white(img, cut):
    """Pixels whose darkest channel is above cut become pure white (JPEG paper noise, ringing)."""
    img.paste((255, 255, 255), mask=min_channel(img).point(lambda v: 255 if v > cut else 0))


def drop_strays(img):
    """Light marks (darkest channel 150..236) more than 4 px from any dark stroke become white:
    the faint decorative ground lines image models scatter around a drawing. Anti-aliased edges
    of real strokes are within 4 px of them and stay. Returns how many pixels were dropped."""
    lo = min_channel(img)
    near = lo.point(lambda v: 255 if v < 150 else 0).filter(ImageFilter.MaxFilter(9))
    stray = ImageChops.subtract(lo.point(lambda v: 255 if v <= 236 else 0), near)
    img.paste((255, 255, 255), mask=stray)
    return sum(stray.histogram()[255:])


def prep_art(name, anchors=None, crop=None):
    """Load <art-dir>/<name>.raw.*, snap JPEG paper noise to pure white (darkest channel > 236) so
    the picture shows no edge on a white slide, drop stray light marks, crop to the drawing (auto
    bounding box unless given), upscale 2x with Lanczos and snap the ringing back (>= 248 -> 255).
    anchors: named points measured on the raw image (scripts/measure_art.py prints them); labels and
    leader lines are placed from these, so they must match the picture actually used.
    Returns (png, crop box, anchors); anchors stay in raw-image coordinates."""
    art = pathlib.Path(ARGS.art_dir)
    raw = next((p for p in (art / f'{name}.raw.jpg', art / f'{name}.raw.png') if p.exists()), None)
    if raw is None:
        raw = WORK / f'{name}.placeholder.png'
        anchors = placeholder_art(raw)
        print(f'art: {name}: no {art}/{name}.raw.(jpg|png), using a placeholder')
    elif anchors is None:
        sys.exit(f'art: {name}: {raw} has no anchors; measure it with scripts/measure_art.py and fill in '
                 f'ANCHORS[{name!r}] (labels placed from the placeholder\'s points would miss the drawing)')
    im = Image.open(raw).convert('RGB')
    snap_white(im, 236)
    print(f'art: {name}: dropped {drop_strays(im)} stray light pixels')
    if crop is None:
        box = ImageChops.difference(im, Image.new('RGB', im.size, 'white')).getbbox()
        if box is None:
            sys.exit(f'art: {name}: {raw} is blank after cleanup (nothing darker than 236)')
        x0, y0, x1, y1 = box
        pad = 12
        crop = (max(0, x0 - pad), max(0, y0 - pad), min(im.width, x1 + pad), min(im.height, y1 + pad))
    im = im.crop(crop)
    im = im.resize((im.width * 2, im.height * 2), Image.LANCZOS)
    snap_white(im, 247)
    out = WORK / f'{name}.png'
    im.save(out, optimize=True)
    return out, crop, anchors


class Placed:
    """An illustration on a slide. at() maps a raw-image coordinate to slide px, so labels measured
    on the raw image follow the picture when its crop, scale or position changes."""

    def __init__(self, art, x, y, width):
        self.src, self.crop, self.anchors = art
        self.x, self.y, self.s = x, y, width / (self.crop[2] - self.crop[0])   # sized by width: any art fits
        self.w = round((self.crop[2] - self.crop[0]) * self.s)
        self.h = round((self.crop[3] - self.crop[1]) * self.s)

    def at(self, rx, ry):
        return self.x + (rx - self.crop[0]) * self.s, self.y + (ry - self.crop[1]) * self.s

    def draw(self, sl):
        sl.image(self.src, self.x, self.y, self.w, self.h)


def icon_svg(name):
    svg = (pathlib.Path(ARGS.icons_dir) / f'{name}.svg').read_text()
    vb = [float(v) for v in re.search(r'viewBox="([^"]+)"', svg).group(1).split()]
    return vb, re.search(r'<path d="([^"]+)"', svg).group(1)


# ---------------------------------------------------------------- CONTENT (edit this part)
NAVY, BLUE = '#0B2545', '#1A73E8'          # two accents: ink + one highlight
BODY, MUTED, RULE = '#3C4043', '#5F6368', '#DADCE0'


def header(sl, kicker, title, subtitle, page):
    sl.text(80, 62, 900, 30, kicker, 20, BLUE, bold=True, valign='m', lh=1.2, spacing=2)
    sl.text(80, 98, 1760, 80, title, 62, NAVY, bold=True, valign='m', lh=1.2)
    sl.text(80, 184, 1760, 38, subtitle, 25, MUTED, valign='m', lh=1.2)
    sl.line(80, 1004, 1840, 1004, RULE)
    sl.text(1440, 1016, 400, 34, page, 16, '#80868B', align='r', valign='m', lh=1.2)


def band(sl, y, heading, items, x0=330, gutter=40):
    """Bottom band: a rule, a heading on the left, N columns of icon + title + body lines."""
    sl.line(80, y - 30, 1840, y - 30, RULE)
    sl.text(80, y - 4, x0 - 100, 84, heading, 28, NAVY, bold=True, lh=1.45)
    cw = (1840 - x0 - gutter * (len(items) - 1)) / len(items)
    for i, (ic, title, body) in enumerate(items):
        x = x0 + i * (cw + gutter)
        sl.icon(ic, x - 4, y - 4, 44, NAVY)
        sl.text(x + 52, y - 2, cw - 52, 40, title, 27, NAVY, bold=True, valign='m', lh=1.2)
        sl.text(x, y + 54, cw, round((body.count('\n') + 1) * 19 * 1.5), body, 19, BODY, lh=1.5)


STATIONS = [('Spec 需求', 'Agent', 'done', False), ('Review 评审', 'Human', 'approved', False),
            ('Build 开发', 'Agent', 'running 68%', True), ('Test 测试', 'Agent', 'queued', False),
            ('Ship 交付', 'Human', 'waiting', False)]


def slide1(art):
    sl = Slide()
    header(sl, '01   PIPELINE', 'Release pipeline：从原型走到生产',
           'Five stations, two human gates, one audit trail. Every label on this slide is a text box.', '1 / 2')
    pic = Placed(art, 0, 280, 1680)
    pic.x = round((W - pic.w) / 2)                  # centred
    pic.draw(sl)
    assert len(pic.anchors['under']) == len(STATIONS), 'one anchor per station'
    for (name, role, state, live), pt in zip(STATIONS, pic.anchors['under']):
        x, y = pic.at(*pt)                          # under each station, below the slab's front edge
        sl.text(x - 135, y + 20, 270, 36, name, 26, NAVY, bold=True, align='c', valign='m', lh=1.2)
        sl.text(x - 135, y + 60, 270, 28, [[(role + '  ·  ', MUTED, False), (state, BLUE if live else MUTED, live)]],
                18, BODY, align='c', valign='m', lh=1.2)
    band(sl, 820, 'Why it holds\nin production', [
        ('fact_check_wght300_24px', 'Audited 可审计', 'Who did each step, when and why,\nwritten down as it happens'),
        ('history_wght300_24px', 'Replayable 可回放', 'A snapshot after every step;\nreplay any node on its own'),
        ('verified_wght300_24px', 'Verified 可验收', 'Each output has checks;\nno pass, no ship'),
    ])
    return sl


CHAIN = [('01', 'Plan', 'The workflow is written down once\nand runs the same way every time.'),
         ('02', 'Hand off 外发', 'One step goes to another team\nwith its context and its checks.'),
         ('03', 'Accept 验收', 'Results come back with evidence\nand pass the same checks locally.')]


def slide2(art):
    sl = Slide()
    header(sl, '02   HANDOFF', 'Hand one step to another team 把一步交给另一个团队',
           'Same pipeline, one station delegated; audit, replay and checks still hold.', '2 / 2')
    pic = Placed(art, 70, 400, 1180)
    pic.draw(sl)
    for num, label, pt in [('01', 'Plan', pic.anchors['top'][0]), ('02', 'Delegated step', pic.anchors['top'][2])]:
        a, b = pic.at(*pt)                          # top corner of the station's cube
        sl.text(a - 20, b - 86, 300, 30, [[(num + '  ', BLUE, True), (label, NAVY, True)]], 20, NAVY, lh=1.5)
        sl.line(a, b - 52, a, b - 10, NAVY)         # 1 px leader line, a connector in the PPTX
    rx, rw, ry, step = 1370, 470, 290, 150
    for i, (num, name, desc) in enumerate(CHAIN):
        y = ry + i * step
        sl.text(rx, y, rw, 38, [[(num + '  ', BLUE, True), (name, NAVY, True)]], 26, NAVY, valign='m', lh=1.2)
        sl.text(rx, y + 44, rw, 54, desc, 18, BODY, lh=1.45)
        if i < len(CHAIN) - 1:
            sl.line(rx, y + step - 20, rx + rw, y + step - 20, RULE)
    sl.line(80, 790, 1840, 790, RULE)
    sl.icon('call_split_wght300_24px', 80, 830, 44, BLUE)
    sl.text(140, 826, 1200, 52, 'Delegate a step, keep the guarantees', 28, NAVY, bold=True, valign='m', lh=1.2)
    return sl


# Points on each raw illustration, in raw-image px (scripts/measure_art.py prints them). The
# placeholder brings its own; for real art fill these in, or the build stops rather than guess.
ANCHORS = {
    'pipeline': None,   # {'under': [(x, y) x5 slab edge below each station], 'top': [(x, y) x5 cube tops]}
}


def build_slides():
    pipeline = prep_art('pipeline', ANCHORS['pipeline'])
    return [slide1(pipeline), slide2(pipeline)]


# ---------------------------------------------------------------- HTML renderer (-> PDF)
def svg_el(e):
    if e['t'] == 'rect':
        return f'<rect x="{e["x"]}" y="{e["y"]}" width="{e["w"]}" height="{e["h"]}" fill="{e["fill"]}"/>'
    if e['t'] == 'line':
        return (f'<line x1="{e["x1"]}" y1="{e["y1"]}" x2="{e["x2"]}" y2="{e["y2"]}" stroke="{e["color"]}" '
                f'stroke-width="{e["sw"]}" shape-rendering="crispEdges"/>')
    if e['t'] == 'icon':
        vb, d = icon_svg(e['name'])
        return (f'<svg x="{e["x"]}" y="{e["y"]}" width="{e["size"]}" height="{e["size"]}" '
                f'viewBox="{" ".join(map(str, vb))}" fill="{e["color"]}"><path d="{d}"/></svg>')
    raise ValueError(e['t'])


def html_text(e):
    jc = {'t': 'flex-start', 'm': 'center', 'b': 'flex-end'}[e['valign']]
    ta = {'l': 'left', 'c': 'center', 'r': 'right'}[e['align']]
    st = (f'left:{e["x"]}px;top:{e["y"]}px;width:{e["w"]}px;height:{e["h"]}px;font-size:{e["size"]}px;'
          f'line-height:{e["lh"]};justify-content:{jc};text-align:{ta};letter-spacing:{e["spacing"]}px;')
    body = '<br>'.join(''.join(f'<span style="color:{c};font-weight:{700 if b else 400}">{html.escape(s)}</span>'
                               for s, c, b in ln) for ln in e['lines'])
    return f'<div class="t" style="{st}"><div>{body}</div></div>'


def latin_faces():
    """@font-face rules for the Latin files; a collection (.ttc) is referenced by family instead."""
    if any(LATIN[b][0].suffix.lower() in ('.ttc', '.otc') for b in (False, True)):
        return '', f'"{LATIN[False][2]}"', 0
    css = ''.join(f'@font-face {{ font-family: "DeckLatin"; src: url("{LATIN[b][0].as_uri()}"); '
                  f'font-weight: {700 if b else 400}; }}\n' for b in (False, True))
    return css, '"DeckLatin"', 2


def build_html(slides):
    faces, latin_family, _ = latin_faces()
    secs = []
    for sl in slides:
        imgs = ''.join(f'<img class="pic" src="{e["src"].as_uri()}" style="left:{e["x"]}px;top:{e["y"]}px;'
                       f'width:{e["w"]}px;height:{e["h"]}px">' for e in sl.els if e['t'] == 'image')
        shapes = ''.join(svg_el(e) for e in sl.els if e['t'] in ('rect', 'line', 'icon'))
        texts = ''.join(html_text(e) for e in sl.els if e['t'] == 'text')
        secs.append(f'<section class="slide">{imgs}<svg class="layer" width="{W}" height="{H}" '
                    f'viewBox="0 0 {W} {H}">{shapes}</svg>{texts}</section>')
    css = f"""{faces}
@page {{ size: {W}px {H}px; margin: 0 }}
html, body {{ margin: 0; padding: 0; background: #FFFFFF; }}
.slide {{ position: relative; width: {W}px; height: {H}px; overflow: hidden; background: #FFFFFF; break-after: page; }}
.slide:last-child {{ break-after: auto; }}
.layer, .pic {{ position: absolute; left: 0; top: 0; }}
.t {{ position: absolute; display: flex; flex-direction: column; white-space: pre;
  font-family: {latin_family}, "{CJK[False][2]}", sans-serif; }}
"""
    return (f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>{html.escape(ARGS.name)}</title>'
            f'<style>{css}</style></head><body>{"".join(secs)}</body></html>')


def find_chrome():
    for c in (os.environ.get('CHROME_BIN'), shutil.which('google-chrome'), shutil.which('chromium'),
              shutil.which('chromium-browser')):
        if c and os.path.exists(c):
            return c
    return None   # Playwright's bundled Chromium (npx playwright install chromium / python -m playwright install chromium)


def assert_by_name(role, font):
    """Chrome picks this font by family name, so fontconfig must map that name to the very file
    check_fit measured; otherwise the PDF silently uses some other font."""
    path, _, fam = font
    out = subprocess.run(['fc-list', f':family={fam}', 'file'], capture_output=True, text=True, check=True).stdout
    files = {os.path.realpath(ln.split(':')[0]) for ln in out.splitlines() if ln.strip()}
    if os.path.realpath(path) not in files:
        sys.exit(f'font: {role} {path} ("{fam}") is not what fontconfig serves under that name; Chrome would '
                 f'print with something else. Install the file (e.g. copy it to ~/.local/share/fonts and run '
                 f'fc-cache) or point DECK_* at the installed one.')


def render_pdf_and_icons(slides):
    hp = WORK / f'{ARGS.name}.html'
    hp.write_text(build_html(slides), encoding='utf-8')
    icons = sorted({(e['name'], e['color']) for sl in slides for e in sl.els if e['t'] == 'icon'})
    pngs = {}
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=find_chrome(), args=['--use-mock-keychain', '--password-store=basic'])
        pg = b.new_page(viewport={'width': W, 'height': H})
        pg.goto(hp.as_uri())
        pg.evaluate('document.fonts.ready')
        loaded = pg.evaluate('[...document.fonts].filter(f => f.status === "loaded").length')
        assert loaded == latin_faces()[2], f'Latin @font-face not loaded ({loaded}); check DECK_LATIN_*'
        assert pg.evaluate('[...document.images].every(i => i.complete && i.naturalWidth > 0)'), 'illustration not loaded'
        pg.pdf(path=str(OUTDIR / f'{ARGS.name}.pdf'), width=f'{W}px', height=f'{H}px',
               print_background=True, prefer_css_page_size=True)
        ip = b.new_context(device_scale_factor=6, viewport={'width': 200, 'height': 200}).new_page()
        for name, color in icons:   # 48 px at 6x = 288 px PNG fallback
            vb, d = icon_svg(name)
            ip.set_content(f'<html><body style="margin:0;background:transparent"><svg id="i" width="48" height="48" '
                           f'viewBox="{" ".join(map(str, vb))}" fill="{color}"><path d="{d}"/></svg></body></html>')
            fp = WORK / f'icon-{name}-{color.lstrip("#")}.png'
            ip.locator('#i').screenshot(path=str(fp), omit_background=True)
            pngs[(name, color)] = fp
        b.close()
    return pngs


# ---------------------------------------------------------------- PPTX renderer
SVG_EXT = '{96DAC541-7B7A-43D3-8B79-37D633B846F1}'
ASVG = 'http://schemas.microsoft.com/office/drawing/2016/SVG/main'


def E(px):
    return Emu(int(round(px * EMU)))


def rgb(h):
    return RGBColor.from_string(h.lstrip('#'))


def strip_style(shape):
    st = shape._element.find(qn('p:style'))
    if st is not None:
        shape._element.remove(st)


def office_svg(name, color):
    """Standalone SVG for the picture's svgBlip: positive viewBox origin, explicit fill."""
    (mx, my, vw, vh), d = icon_svg(name)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="96" height="96" viewBox="0 0 {vw:g} {vh:g}">'
            f'<g transform="translate({-mx:g} {-my:g})"><path fill="{color}" d="{d}"/></g></svg>').encode()


def add_svg_picture(slide, svg_bytes, png_path, x, y, w, h):
    """A PNG picture whose blip carries an asvg:svgBlip extension: PowerPoint 2016+/365 draws the SVG
    (sharp, recolourable, 'Convert to Shape'), older readers draw the PNG."""
    pic = slide.shapes.add_picture(str(png_path), x, y, w, h)
    pkg = slide.part.package
    part = Part(pkg.next_partname('/ppt/media/svg%d.svg'), 'image/svg+xml', pkg, svg_bytes)
    rid = slide.part.relate_to(part, RT.IMAGE)
    blip = pic._element.find('.//' + qn('a:blip'))
    ext = etree.SubElement(etree.SubElement(blip, qn('a:extLst')), qn('a:ext'))
    ext.set('uri', SVG_EXT)
    etree.SubElement(ext, f'{{{ASVG}}}svgBlip', nsmap={'asvg': ASVG}).set(qn('r:embed'), rid)
    return pic


def build_pptx(slides, icon_png):
    prs = Presentation()
    prs.slide_width, prs.slide_height = E(W), E(H)
    cp = prs.core_properties
    cp.title = ARGS.name
    cp.author = cp.last_modified_by = ''   # the file metadata ships to the audience too
    cp.comments = ''                        # python-pptx's template puts 'generated using python-pptx' here
    stats = []
    z = {'image': 0, 'rect': 1, 'line': 2, 'icon': 3, 'text': 4}   # the illustration is the bottom layer
    for sl in slides:
        s = prs.slides.add_slide(prs.slide_layouts[6])
        s.background.fill.solid()
        s.background.fill.fore_color.rgb = rgb('#FFFFFF')
        n = dict.fromkeys(z, 0)
        for e in sorted(sl.els, key=lambda e: z[e['t']]):
            n[e['t']] += 1
            if e['t'] == 'image':
                s.shapes.add_picture(str(e['src']), E(e['x']), E(e['y']), E(e['w']), E(e['h'])).name = 'Illustration'
            elif e['t'] == 'rect':
                shp = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, E(e['x']), E(e['y']), E(e['w']), E(e['h']))
                strip_style(shp)
                shp.fill.solid()
                shp.fill.fore_color.rgb = rgb(e['fill'])
                shp.line.fill.background()
            elif e['t'] == 'line':
                cn = s.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, E(e['x1']), E(e['y1']), E(e['x2']), E(e['y2']))
                strip_style(cn)
                cn.line.color.rgb = rgb(e['color'])
                cn.line.width = E(e['sw'])
            elif e['t'] == 'icon':
                add_svg_picture(s, office_svg(e['name'], e['color']), icon_png[(e['name'], e['color'])],
                                E(e['x']), E(e['y']), E(e['size']), E(e['size'])).name = f'Icon {e["name"]}'
            else:
                tb = s.shapes.add_textbox(E(e['x']), E(e['y']), E(e['w']), E(e['h']))
                tb.name = 'Text ' + ''.join(r[0] for r in e['lines'][0])[:24]   # readable in the selection pane
                tf = tb.text_frame
                tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
                tf.word_wrap = False                  # lines break where the table says, nowhere else
                tf.auto_size = MSO_AUTO_SIZE.NONE
                tf.vertical_anchor = {'t': MSO_ANCHOR.TOP, 'm': MSO_ANCHOR.MIDDLE, 'b': MSO_ANCHOR.BOTTOM}[e['valign']]
                for i, ln in enumerate(e['lines']):
                    p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
                    p.alignment = {'l': PP_ALIGN.LEFT, 'c': PP_ALIGN.CENTER, 'r': PP_ALIGN.RIGHT}[e['align']]
                    p.line_spacing = Pt(e['size'] * e['lh'] / 2)
                    for txt, color, bold in ln:
                        r = p.add_run()
                        r.text = txt
                        r.font.size, r.font.bold, r.font.name = Pt(e['size'] / 2), bold, PPTX_LATIN
                        r.font.color.rgb = rgb(color)
                        rpr = r._r.get_or_add_rPr()
                        if e['spacing']:
                            rpr.set('spc', str(int(e['spacing'] * 50)))   # 1 px = 0.5 pt = 50 hundredths
                        for tag in ('a:ea', 'a:cs'):
                            etree.SubElement(rpr, qn(tag)).set('typeface', PPTX_EA)
        stats.append(n)
    out = OUTDIR / f'{ARGS.name}.pptx'
    prs.save(out)
    return out, stats


def main():
    for b in (False, True):
        print(f'font: latin {"bold" if b else "regular"} = {LATIN[b][0]}#{LATIN[b][1]} ({LATIN[b][2]}); '
              f'cjk = {CJK[b][0]}#{CJK[b][1]} ({CJK[b][2]})')
    print(f'pptx font names: latin "{PPTX_LATIN}", east asian "{PPTX_EA}"')
    try:
        for b in (False, True):
            assert_by_name('cjk', CJK[b])                     # the HTML names CJK fonts by family
            if not latin_faces()[0]:
                assert_by_name('latin', LATIN[b])             # a .ttc Latin font is named by family too
        slides = build_slides()
        check_fit(slides)                 # before anything is written
        icon_png = render_pdf_and_icons(slides)
        out, stats = build_pptx(slides, icon_png)
        print('pdf :', OUTDIR / f'{ARGS.name}.pdf')
        print('pptx:', out)
        for i, n in enumerate(stats, 1):
            print(f'slide {i}:', n)
    finally:
        shutil.rmtree(WORK, ignore_errors=True)


if __name__ == '__main__':
    main()

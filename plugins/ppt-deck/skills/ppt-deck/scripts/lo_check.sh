#!/usr/bin/env bash
# Open the delivered PPTX in LibreOffice inside a container with no network, convert it to PDF,
# and render both that PDF and the Chrome PDF to PNGs page by page for side-by-side review.
#
# usage: lo_check.sh <deck.pptx> <deck.pdf> <outdir> [font dir ...]
#   font dirs are mounted read-only so LibreOffice lays text out with the deck's fonts
#   (pass the Latin font's directory and the CJK font's directory; without them it substitutes)
# env: LO_IMAGE (default ppt-deck-libreoffice:bookworm, built from libreoffice/Dockerfile if missing)
#      WIDTH (preview width in px, default 960; both PDFs are scaled to it, since Chrome prints
#      1920 px as 1440 pt and the PPTX page is 960 pt wide)
set -euo pipefail
[ $# -ge 3 ] || { sed -n '2,10p' "$0"; exit 2; }
pptx=$(realpath "$1"); pdf=$(realpath "$2"); out=$3; shift 3
img=${LO_IMAGE:-ppt-deck-libreoffice:bookworm}
width=${WIDTH:-960}
here=$(cd "$(dirname "$0")" && pwd)

if ! docker image inspect "$img" >/dev/null 2>&1; then
  echo "building $img (once, needs network)"
  docker build -t "$img" "$here/libreoffice"
fi

mkdir -p "$out"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cp "$pptx" "$work/deck.pptx"

mounts=()
i=0
for d in "$@"; do
  mounts+=(-v "$(realpath "$d"):/usr/share/fonts/extra-$i:ro")
  i=$((i + 1))
done

# No --user: under rootless Docker container root already is you, and another uid cannot write the
# mount (soffice then hangs at 0% CPU). The profile lives in the container's own /tmp, so nothing
# root-owned is left in the mount under rootful Docker either.
guard=()
command -v timeout >/dev/null && guard=(timeout 300)
${guard[@]+"${guard[@]}"} docker run --rm --network none \
  -v "$work:/work" ${mounts[@]+"${mounts[@]}"} "$img" \
  soffice -env:UserInstallation=file:///tmp/lo-profile --headless --convert-to pdf --outdir /work /work/deck.pptx \
  >"$work/soffice.log" 2>&1 || { cat "$work/soffice.log"; echo "FAIL: soffice"; exit 1; }
[ -s "$work/deck.pdf" ] || { cat "$work/soffice.log"; echo "FAIL: no PDF from LibreOffice"; exit 1; }

# the file LibreOffice opened must be the file being delivered
sha() { if command -v sha256sum >/dev/null; then sha256sum <"$1"; else shasum -a 256 <"$1"; fi | cut -c1-64; }
a=$(sha "$pptx"); b=$(sha "$work/deck.pptx")
[ "$a" = "$b" ] || { echo "FAIL: checked copy differs from $pptx"; exit 1; }

cp "$work/deck.pdf" "$out/libreoffice.pdf"
pages() { pdfinfo "$1" | awk '/^Pages:/ {print $2}'; }
np=$(pages "$pdf"); nl=$(pages "$out/libreoffice.pdf")
rm -f "$out"/chrome-p-*.png "$out"/lo-p-*.png
pdftoppm -scale-to "$width" -png "$pdf" "$out/chrome-p"
pdftoppm -scale-to "$width" -png "$out/libreoffice.pdf" "$out/lo-p"
echo "pptx sha256 $a (the delivered file)"
echo "pages: chrome pdf $np, libreoffice $nl"
ls "$out"/chrome-p-*.png "$out"/lo-p-*.png
[ "$np" = "$nl" ] || { echo "FAIL: page counts differ"; exit 1; }
echo "OK: now look at every chrome-p-N / lo-p-N pair"

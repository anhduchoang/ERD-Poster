#!/usr/bin/env bash
# Fetch Be Vietnam Pro (SIL Open Font License) once; the frame falls back to DejaVu Sans without it.
set -euo pipefail
mkdir -p assets/fonts
for w in Bold Regular; do
  f="assets/fonts/BeVietnamPro-$w.ttf"
  [ -s "$f" ] || curl -fsSL -o "$f" "https://github.com/google/fonts/raw/main/ofl/bevietnampro/BeVietnamPro-$w.ttf" || rm -f "$f"
done
# DM Serif Text (SIL Open Font License): the serif title, close to the Page logo's lettering.
f="assets/fonts/DMSerifText-Regular.ttf"
[ -s "$f" ] || curl -fsSL -o "$f" "https://github.com/google/fonts/raw/main/ofl/dmseriftext/DMSerifText-Regular.ttf" || rm -f "$f"
ls -la assets/fonts && head -c 64 assets/fonts/DMSerifText-Regular.ttf | od -c | head -2 || true
# Check each font opens; drop any download that is not a real font, so the fallback is used.
for f in assets/fonts/*.ttf; do
  python3 - "$f" <<'PY' || { echo "Not a usable font, removed: $f"; rm -f "$f"; }
import sys
from PIL import ImageFont
f = ImageFont.truetype(sys.argv[1], 20)
print("Font ready:", sys.argv[1], "-", " ".join(f.getname()))
PY
done

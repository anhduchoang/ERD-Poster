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
ls assets/fonts

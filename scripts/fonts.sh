#!/usr/bin/env bash
# Fetch Be Vietnam Pro (SIL Open Font License) once; the frame falls back to DejaVu Sans without it.
set -euo pipefail
mkdir -p assets/fonts
for w in Bold Regular; do
  f="assets/fonts/BeVietnamPro-$w.ttf"
  [ -s "$f" ] || curl -fsSL -o "$f" "https://github.com/google/fonts/raw/main/ofl/bevietnampro/BeVietnamPro-$w.ttf" || rm -f "$f"
done

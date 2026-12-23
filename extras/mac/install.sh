#!/bin/bash
# Educational Research Digest: install or update on this Mac.
# Run from the unzipped folder:   bash mac/install.sh
# Installs into ~/EducationalResearchDigest (your data there is kept on updates),
# sets up three background jobs with launchd, and opens the Studio.
set -euo pipefail

SRC="$(cd "$(dirname "$0")/.." && pwd)"
DEST="${ERD_HOME:-$HOME/EducationalResearchDigest}"
AGENTS="$HOME/Library/LaunchAgents"
LABEL="com.educationalresearchdigest"
PORT=8765
say() { printf '\n\033[1;31m▸\033[0m %s\n' "$1"; }

[ "$(uname)" = "Darwin" ] || { echo "This installer is for macOS."; exit 1; }

say "Checking Python 3"
PY=""
for c in /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
  if [ -x "$c" ] && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' 2>/dev/null; then PY="$c"; break; fi
done
if [ -z "$PY" ]; then
  echo "Python 3.9 or newer is needed. macOS offers it with the Command Line Tools:"
  echo "  xcode-select --install"
  echo "Run that, wait for it to finish, then run this installer again."
  exit 1
fi
echo "Using $PY ($("$PY" --version))"

say "Copying the program to $DEST"
mkdir -p "$DEST"
# Program files are replaced; data, photos, logs, settings and the Python environment are left alone.
for d in erd site mac extras; do rm -rf "${DEST:?}/$d"; [ -d "$SRC/$d" ] && cp -R "$SRC/$d" "$DEST/$d"; done
cp "$SRC/README.md" "$SRC/requirements.txt" "$DEST/"
find "$DEST" -name '__pycache__' -prune -exec rm -rf {} + 2>/dev/null || true
# Settings and journal lists: copy only the ones you don't have yet, so your edits survive updates.
mkdir -p "$DEST/config" "$DEST/data" "$DEST/images/uploads" "$DEST/logs" "$DEST/assets/fonts"
NEW_SETTINGS=0; [ -f "$DEST/config/settings.yaml" ] || NEW_SETTINGS=1
for f in "$SRC"/config/*.yaml; do [ -f "$DEST/config/$(basename "$f")" ] || cp "$f" "$DEST/config/"; done
# This update changes settings (Facebook posting back, photos only, full titles): replace an older
# settings.yaml once, keeping the old one beside it as a backup.
if ! grep -q '^config_version: 2' "$DEST/config/settings.yaml"; then
  cp "$DEST/config/settings.yaml" "$DEST/config/settings.before-update-$(date +%Y%m%d-%H%M).yaml"
  cp "$SRC/config/settings.yaml" "$DEST/config/settings.yaml"
  echo "  settings.yaml updated (your previous one is kept as settings.before-update-*.yaml)"
  NEW_SETTINGS=1
fi
# On the Mac, post text is written by your Claude through Claude Code (template if it is unavailable).
[ "$NEW_SETTINGS" = 1 ] && sed -i '' 's/^  provider: "[a-z]*"/  provider: "claude"/' "$DEST/config/settings.yaml"

say "Setting up a private Python environment (first time takes a minute)"
[ -x "$DEST/.venv/bin/python" ] || "$PY" -m venv "$DEST/.venv"
"$DEST/.venv/bin/python" -m pip install --quiet --upgrade pip
"$DEST/.venv/bin/python" -m pip install --quiet -r "$DEST/requirements.txt"

say "Getting the Be Vietnam Pro font (open licence)"
for w in Bold Regular; do
  f="$DEST/assets/fonts/BeVietnamPro-$w.ttf"
  [ -s "$f" ] || curl -fsSL -o "$f" "https://github.com/google/fonts/raw/main/ofl/bevietnampro/BeVietnamPro-$w.ttf" || { rm -f "$f"; echo "  (font download failed; Arial will be used)"; }
done

cat > "$DEST/digest" <<SH
#!/bin/bash
# Run a tool command, for example:  ~/EducationalResearchDigest/digest scan
cd "$DEST" && exec "$DEST/.venv/bin/python" -m erd "\$@"
SH
chmod +x "$DEST/digest"

say "Looking for Claude Code (writes the post text with your Claude account)"
CLAUDE=""
for c in "$(command -v claude 2>/dev/null || true)" "$HOME/.local/bin/claude" "$HOME/.claude/local/claude" /opt/homebrew/bin/claude /usr/local/bin/claude; do
  [ -n "$c" ] && [ -x "$c" ] && { CLAUDE="$c"; break; }
done
if [ -n "$CLAUDE" ]; then echo "Found $CLAUDE"; else
  echo "Claude Code was not found. Drafts will use the template until it is installed and signed in."
  echo "See https://docs.claude.com/en/docs/claude-code for how to install it."
fi

say "Setting up the background jobs"
mkdir -p "$AGENTS"
JOB_PATH="$DEST/.venv/bin:$HOME/.local/bin:$HOME/.claude/local:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
plist() { # name, args (space separated), schedule xml
  cat > "$AGENTS/$LABEL.$1.plist" <<XML
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL.$1</string>
  <key>ProgramArguments</key><array><string>$DEST/.venv/bin/python</string><string>-m</string><string>erd</string>$2</array>
  <key>WorkingDirectory</key><string>$DEST</string>
  <key>EnvironmentVariables</key><dict><key>PATH</key><string>$JOB_PATH</string><key>HOME</key><string>$HOME</string></dict>
  <key>StandardOutPath</key><string>$DEST/logs/$1.log</string>
  <key>StandardErrorPath</key><string>$DEST/logs/$1.log</string>
  $3
</dict></plist>
XML
  launchctl bootout "gui/$(id -u)/$LABEL.$1" 2>/dev/null || true
  launchctl bootstrap "gui/$(id -u)" "$AGENTS/$LABEL.$1.plist"
}
plist studio  "<string>serve</string>" "<key>RunAtLoad</key><true/><key>KeepAlive</key><true/>"
plist scan    "<string>scan</string><string>--notify</string>" "<key>StartCalendarInterval</key><dict><key>Weekday</key><integer>1</integer><key>Hour</key><integer>8</integer><key>Minute</key><integer>0</integer></dict>"
plist cfp     "<string>cfp</string><string>--notify</string>" "<key>StartCalendarInterval</key><array><dict><key>Day</key><integer>1</integer><key>Hour</key><integer>8</integer><key>Minute</key><integer>0</integer></dict><dict><key>Day</key><integer>15</integer><key>Hour</key><integer>8</integer><key>Minute</key><integer>0</integer></dict></array>"
echo "Studio (always on), weekly scan (Mondays 8:00), calls for papers (1st and 15th, 8:00)."

if [ ! -f "$DEST/data/library.json" ]; then
  say "Running the first weekly scan"
  "$DEST/digest" scan || echo "The first scan did not finish; press Run the scan now in the Studio later."
  "$DEST/digest" cfp || true
fi

sleep 2
say "Done. The Studio is at http://127.0.0.1:$PORT"
open "http://127.0.0.1:$PORT" || true

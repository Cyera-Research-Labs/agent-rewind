#!/bin/bash
# Start Agent Rewind on a Mac. Double-click this file.
# It reads your coding-agent history on this computer and uploads nothing.
cd "$(dirname "$0")" || exit 1

pause() {
  echo
  read -r -n 1 -s -p "Press any key to close this window." || true
  echo
}

# Needs Python 3.9 or later. No packages are needed.
PY=""
for candidate in python3 python; do
  if command -v "$candidate" >/dev/null 2>&1 &&
     "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' >/dev/null 2>&1; then
    PY="$candidate"
    break
  fi
done
if [ -z "$PY" ]; then
  echo "Agent Rewind needs Python 3.9 or later, and this computer does not have it."
  echo
  echo "If a window asks to install the command line developer tools, click Install."
  echo "When it finishes, start Agent Rewind again."
  echo "Or install Python from https://www.python.org/downloads/ and start it again."
  pause
  exit 1
fi

mkdir -p out
OUT="out/rewind-$(date +%Y%m%d-%H%M%S).html"
echo "Reading your coding-agent history on this computer. Nothing is uploaded."
echo "Big histories can take a few minutes. Leave this window open."
echo
if "$PY" rewind.py --time-zone auto --output "$OUT" --open; then
  echo
  echo "Done. Your replay is open in your browser. It is saved as $OUT"
else
  echo
  echo "Agent Rewind stopped before it finished. The message above says why."
fi
pause

#!/bin/zsh
# Starter für den Etikettendruck (Doppelklick im Finder)
cd "$(dirname "$0")"
PY=/usr/bin/python3
if ! command -v "$PY" >/dev/null 2>&1; then
    osascript -e 'display dialog "python3 wurde nicht gefunden. Bitte in der Terminal-App einmal \"xcode-select --install\" ausführen." buttons {"OK"} with icon stop'
    exit 1
fi
exec "$PY" "$(dirname "$0")/gc420tlabel.py"

#!/bin/sh
set -eu
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ] || ! .venv/bin/python -c 'import flask, segno, fpdf' 2>/dev/null; then
    printf '%s\n' 'Run ./setup.sh once before starting the app.' >&2
    exit 1
fi
exec .venv/bin/python app.py "$@"

#!/usr/bin/env bash
# Only the isolated matched browser lane needs the native RTP extras.
set -euo pipefail
reqs=(-r backend/requirements.txt)
case "${1:-}" in
  1) reqs+=(-r backend/requirements-voice-reference.txt) ;;
  0) ;;
  *) echo "Expected matched Voice mode 0 or 1" >&2; exit 2 ;;
esac
python -m pip install --no-cache-dir "${reqs[@]}"

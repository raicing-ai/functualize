#!/bin/sh
# Run a `func` command with fully isolated HOME/XDG roots.
B=/home/ubuntu/.hermes/cache/scratch/session-research/boundary
H=$B/home
mkdir -p "$H" "$H/.config" "$H/.data" "$H/.state" "$H/.cache"
exec env HOME="$H" \
  XDG_CONFIG_HOME="$H/.config" \
  XDG_DATA_HOME="$H/.data" \
  XDG_STATE_HOME="$H/.state" \
  XDG_CACHE_HOME="$H/.cache" \
  PYTHONDONTWRITEBYTECODE=1 \
  /home/ubuntu/.hermes/cache/scratch/sessionprobe/.venv/bin/func "$@"

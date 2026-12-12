#!/bin/bash
# Usage: unshare -rn bash -c "ip link set lo up; dbus-run-session -- ./uninstall_flag_check.sh <out dir> <path to gravitre-desktop-qa>"
# Throwaway gnome-keyring, synthetic secrets only, no display, no network.
set -u
OUT=$1; BIN=$2
export HOME=$OUT/home XDG_DATA_HOME=$OUT/home/.local/share XDG_CONFIG_HOME=$OUT/home/.config XDG_CACHE_HOME=$OUT/home/.cache
mkdir -p $HOME
eval "$(printf 'synthetic-unlock' | gnome-keyring-daemon --unlock --components=secrets 2>/dev/null)"; sleep 1
eval "$(gnome-keyring-daemon --start --components=secrets 2>/dev/null)"; sleep 1
seed() { printf '%s' "$3" | secret-tool store --label="$1 $2" service "$1" username "$2" target default application rust-keyring; }
seed app.gravitre.desktop.qa session synthetic-qa-session
seed app.gravitre.desktop session synthetic-prod-session
q() { secret-tool lookup service "$1" username session target default >/dev/null 2>&1 && echo present || echo absent; }
echo "before qa=$(q app.gravitre.desktop.qa) prod=$(q app.gravitre.desktop)"
"$BIN" --remove-saved-credentials > "$OUT/run1.log" 2>&1; echo "run1 exit=$?"
echo "after1 qa=$(q app.gravitre.desktop.qa) prod=$(q app.gravitre.desktop)"
"$BIN" --remove-saved-credentials > "$OUT/run2.log" 2>&1; echo "run2 exit=$?"
echo "after2 qa=$(q app.gravitre.desktop.qa) prod=$(q app.gravitre.desktop)"
find "$HOME/.local/share" -maxdepth 2 | sed "s#$HOME#~#"

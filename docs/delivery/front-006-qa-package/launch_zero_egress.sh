#!/bin/bash
# Usage: unshare -rn ./launch_zero_egress.sh <out dir> <path to gravitre-desktop-qa>
# No external network: loopback only, default route into loopback, every proxy request answered 403 and logged.
set -u
OUT=$1; BIN=$2
ip link set lo up; ip addr add 10.9.9.9/32 dev lo; ip route add default dev lo; ip route > "$OUT/routes.txt"
python3 "$(dirname "$0")/deny_proxy.py" "$OUT/proxy.jsonl" & PP=$!
export http_proxy=http://127.0.0.1:18080 https_proxy=http://127.0.0.1:18080 HTTP_PROXY=http://127.0.0.1:18080 HTTPS_PROXY=http://127.0.0.1:18080 no_proxy= NO_PROXY=
export HOME=$OUT/home XDG_CONFIG_HOME=$OUT/home/.config XDG_DATA_HOME=$OUT/home/.local/share XDG_CACHE_HOME=$OUT/home/.cache
mkdir -p $HOME
export WEBKIT_DISABLE_COMPOSITING_MODE=1 WEBKIT_DISABLE_SANDBOX_THIS_IS_DANGEROUS=1 LIBGL_ALWAYS_SOFTWARE=1
Xvfb :77 -screen 0 1280x860x24 >/dev/null 2>&1 & XP=$!
sleep 1; export DISPLAY=:77
dbus-run-session -- strace -f -qq -s 300 -e trace=%network,execve -o "$OUT/strace.txt" "$BIN" > "$OUT/app.log" 2>&1 & AP=$!
sleep 30
import -window root "$OUT/window.png" 2>/dev/null
python3 "$(dirname "$0")/xnames.py" | sort -u > "$OUT/windows.txt"
pkill -x gravitre-deskto; sleep 1; kill $AP $XP $PP 2>/dev/null; wait 2>/dev/null

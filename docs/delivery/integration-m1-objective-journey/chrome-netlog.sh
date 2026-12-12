#!/bin/sh
# Observation only: same Chromium, plus a NetLog of every socket/DNS/preconnect event.
exec /opt/pw-browsers/chromium-1243/chrome-linux64/chrome --log-net-log=/tmp/claude-0/s/665241247859/scratchpad/netlog.json --net-log-capture-mode=Default "$@"

#!/usr/bin/env bash
# Called only inside the existing scrubbed, unprivileged network namespace.
# Real disposable prerequisites for DEC-011 and Redis queue tests; no remote credentials.
set -euo pipefail
(( $# == 3 )) || exit 2
runner_temp=$1
shard_script=$2
shard_index=$3
[[ ${CI:-} == true && ${APP_ENV:-} == dev && $EUID != 0 ]]
[[ ${M1_CANDIDATE:-} =~ ^[0-9a-f]{40}$ && ${M1_TREE:-} =~ ^[0-9a-f]{40}$ ]]
[[ $shard_index =~ ^[0-9]$ && $runner_temp == "$HOME" && -d $runner_temp ]]
# No advertised external interface in the enclosing network namespace.
# Even a down non-loopback interface is rejected, not silently tolerated.
/usr/sbin/ip -j link show | "$runner_temp/m1-backend/bin/python" -c 'import json,sys; assert [link["ifname"] for link in json.load(sys.stdin)] == ["lo"]'
services=$(mktemp -d "$runner_temp/m1-regression-services.XXXXXXXX")
pg_bin=${GRAVITRE_PG_BIN:?}
pg_started=0
redis_started=0
cleanup() {
  if (( redis_started )); then
    /usr/bin/redis-cli -h 127.0.0.1 -p 6379 shutdown nosave >/dev/null 2>&1 || true
  fi
  if (( pg_started )); then
    "$pg_bin/pg_ctl" -D "$services/postgres" -m immediate -w stop >/dev/null 2>&1 || true
  fi
  rm -rf -- "$services"
}
trap cleanup EXIT
# Fresh dedicated DB; actual DEC-011 migration test creates its own roles and ledger.
"$pg_bin/initdb" -D "$services/postgres" --username=postgres --auth=trust --no-locale --encoding=UTF8 >/dev/null
"$pg_bin/pg_ctl" -D "$services/postgres" -l "$services/postgres.log" \
    -o "-h 127.0.0.1 -p 15432 -k $services" -w start >/dev/null
pg_started=1
"$pg_bin/createdb" -h 127.0.0.1 -p 15432 -U postgres dec011
# Isolated server, no persistence or host/managed-network exposure.
# DEC-011 uses database 14; workflow queue integration gets a separate logical DB.
redis-server --bind 127.0.0.1 --port 6379 --save '' --appendonly no \
  --protected-mode yes --dir "$services" --pidfile "$services/redis.pid" \
  --logfile "$services/redis.log" --daemonize yes
redis_started=1
for _ in {1..50}; do
  if [[ $(/usr/bin/redis-cli -h 127.0.0.1 -p 6379 ping 2>/dev/null || true) == PONG ]]; then break; fi
  sleep .1
done
[[ $(/usr/bin/redis-cli -h 127.0.0.1 -p 6379 ping) == PONG ]]
export DEC011_TEST_POSTGRES_DSN=postgresql://postgres@127.0.0.1:15432/dec011
export DEC011_TEST_REDIS_URL=redis://127.0.0.1:6379/14
# Queue integration uses its existing default redis://127.0.0.1:6379/15;
# do not switch on application-wide Redis or alter unrelated runtime defaults.
# No APP_ENV or model credentials are relaxed; all network remains loopback-only.
"$runner_temp/m1-backend/bin/python" "$shard_script" run "$runner_temp" "$shard_index" 10

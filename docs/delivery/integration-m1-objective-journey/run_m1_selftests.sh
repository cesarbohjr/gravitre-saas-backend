#!/bin/bash
# Self-test matrix for the M1 harness (NOT acceptance): test attestor + labeled overrides.
S=${S:?set S to the scratch dir holding stack-state.txt, venv312, m1g worktree}; d=$(cat $S/stack-state.txt); cd $S/m1g/backend; P=http://127.0.0.1:18999
COMMON="PYTHONUNBUFFERED=1 MSP_LOCAL_CONFIG=$d/config/local.json M1_CHILD=$S/m1_child.py JOURNEY_CONNECTORS=on JOURNEY_SELFTEST_ATTESTOR=1 JOURNEY_SELFTEST_RATELIMIT=1 JOURNEY_SELFTEST_ACTIONED=1 JOURNEY_SELFTEST_MEASURE_PREFLIGHT=1 JOURNEY_SELFTEST_WORKER_RUN_LOOKUP=1 HTTP_PROXY=$P HTTPS_PROXY=$P http_proxy=$P https_proxy=$P NO_PROXY=localhost,127.0.0.1 no_proxy=localhost,127.0.0.1 PYTHONPATH=$PWD PYTHONDONTWRITEBYTECODE=1"
run() { name=$1; shift; env $COMMON JOURNEY_LOG=$S/m1st-$name.json "$@" timeout 1800 $S/venv312/bin/python $S/journey_m1b.py > $S/m1st-$name.out 2>&1; echo "$name EXIT $?" >> $S/m1st-summary.txt; grep -v Deprecat $S/m1st-$name.out | grep -E "^(FIRST_BREAK|REACHED|UNCERTAIN)" >> $S/m1st-summary.txt; }
: > $S/m1st-summary.txt
for c in "$@"; do
  case $c in
    clean-insufficient) run $c MEASUREMENT_CASE=insufficient ;;
    kill-full) run $c INTERRUPT_CASE=kill ;;
    kill-incomplete) run $c INTERRUPT_CASE=kill READBACK_CASE=incomplete ;;
    reinstall) run $c REINSTALL_CASE=1 ;;
  esac
done
echo DONE >> $S/m1st-summary.txt

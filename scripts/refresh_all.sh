#!/bin/bash
# Run every fetcher IN PARALLEL (they are independent: each reads fixed inputs and writes its own data/parts/*.json),
# then rebuild data/conditions.json. One failing fetcher does not stop the others.
# Each fetcher's output is printed as a block as soon as it finishes, with how long it took, so a slow or stuck source shows.
# Time limits: each source gives up on its own (ic_common.SOURCE_LIMIT_S, fetch_nws.NWS_LIMIT_S) and keeps its previous data.
# As a backstop, a fetcher still running after HARD_LIMIT_S is killed here and its part marked not-ok (previous data kept),
# so one hung source can't run the workflow into its 15-minute limit. Written for bash 3.2 too (macOS): no `timeout`, no `wait -n`.
# Setup first (same Terminal window): set -a; source <your local env file>; set +a; export IC_USER_AGENT="..."
cd "$(dirname "$0")/.." || exit 1
[ -z "$IC_USER_AGENT" ] && echo "!! WARNING: IC_USER_AGENT is not set. NWS wants a contact in the User-Agent; alerts may be refused."
HARD_LIMIT_S=${IC_HARD_LIMIT_S:-540}
LOGS=$(mktemp -d); trap 'rm -rf "$LOGS"' EXIT
# script:part (the part file each fetcher writes under data/parts/)
FETCHERS="fetch_nws:nws fetch_snotel:snotel fetch_usgs:usgs fetch_noaa:noaa fetch_airnow:airnow fetch_airnow_forecast:airnow_forecast fetch_airnow_areas:airnow_areas fetch_nifc:nifc fetch_511:idaho511 fetch_r2r:r2r"

run_one() {  # $1 script, $2 part
  local s=$1 part=$2 t0=$SECONDS pid dog
  python3 scripts/$s.py >"$LOGS/$s.log" 2>&1 &
  pid=$!
  # Watchdog: kill the fetcher if it outlives HARD_LIMIT_S. Its own sleep is stopped when the fetcher ends first.
  ( trap 'kill $sp 2>/dev/null; exit 0' TERM
    sleep "$HARD_LIMIT_S" & sp=$!; wait $sp
    if kill -TERM $pid 2>/dev/null; then touch "$LOGS/$s.killed"; sleep 5; kill -KILL $pid 2>/dev/null; fi ) &
  dog=$!
  wait $pid; local rc=$?
  kill -TERM $dog 2>/dev/null; wait $dog 2>/dev/null
  if [ -e "$LOGS/$s.killed" ]; then
    echo "!! $s killed after ${HARD_LIMIT_S} s (time limit); keeping previous data" >>"$LOGS/$s.log"
    python3 scripts/ic_common.py mark-failed "$part" "killed after ${HARD_LIMIT_S} s (refresh time limit)" >>"$LOGS/$s.log" 2>&1
  elif [ $rc -ne 0 ]; then
    echo "!! $s failed" >>"$LOGS/$s.log"
  fi
  echo "$((SECONDS - t0))" >"$LOGS/$s.secs"
  touch "$LOGS/$s.done"
}

for f in $FETCHERS; do run_one "${f%%:*}" "${f##*:}" & done

# Print each block as soon as its fetcher is done (finish order), until all are printed.
left=$FETCHERS
while [ -n "$left" ]; do
  next=""
  for f in $left; do
    s=${f%%:*}
    if [ -e "$LOGS/$s.done" ]; then
      echo "== $s ($(cat "$LOGS/$s.secs") s)"; cat "$LOGS/$s.log"
    else
      next="$next $f"
    fi
  done
  left=${next# }
  [ -n "$left" ] && sleep 1
done
wait
echo "== build"; python3 scripts/build_conditions.py

#!/bin/bash
# Run a daily trading job on New York time, whatever timezone this machine is set to.
# Source it at the top of a job script, then call:  et_gate HHMM NAME
# It exits the script quietly unless it's a weekday in New York, at or after HH:MM there, and NAME hasn't
# already started today (New York date). launchd starts the job every 15 minutes (StartInterval 900), so
# it runs once, at the first check after HH:MM ET, and still runs later that evening if the Mac was asleep.
export TZ=America/New_York

et_gate() {
  local at=$1 name=$2 stamp_dir=${MTC_STAMP_DIR:-$ROOT/engine/state}
  local today dow now
  today=$(date +%F); dow=$(date +%u); now=$(date +%H%M)
  [ "$dow" -le 5 ] || exit 0                           # Saturday and Sunday in New York
  [ "$((10#$now))" -ge "$((10#$at))" ] || exit 0       # too early (10# so 0930 isn't read as octal)
  mkdir -p "$stamp_dir"
  local stamp="$stamp_dir/.ran-$name-$today"
  [ -e "$stamp" ] && exit 0                            # already started today
  touch "$stamp"
  find "$stamp_dir" -maxdepth 1 -name ".ran-$name-*" -mtime +10 -delete 2>/dev/null || true
  echo "$(date '+%F %T %Z') starting $name"
}

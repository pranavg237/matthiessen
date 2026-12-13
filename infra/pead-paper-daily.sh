#!/bin/bash
# Daily paper run of the PEAD book (mtc pead-paper) on the prod box, after the close.
#   1. append today's Alpaca daily bars (full-market SIP volume) for the candidate universe
#   2. replay the paper book from its start date and write the report
#   3. post the one-line result to Discord
# The live press-release poller (mtc edgar-live) runs separately and writes state/live-signals.db.
# Exit codes from step 2: 2 = stale data (nothing ran), 3 = kill file present.
set -uo pipefail
ROOT=${MTC_ROOT:-/opt/mtc}
set -a; [ -f "$ROOT/env" ] && source "$ROOT/env"; set +a
source "$(dirname "$0")/et-gate.sh"
et_gate "${MTC_PEAD_PAPER_AT:-1715}" pead-paper   # 5:15 pm New York time, weekdays
cd "$ROOT/engine"
MTC=".venv/bin/mtc"
BARS="${MTC_PAPER_BARS:-data/bars-daily}"
START="${MTC_PEAD_PAPER_START:?set MTC_PEAD_PAPER_START (first paper session, YYYY-MM-DD) in $ROOT/env}"
FEED="${MTC_ALPACA_FEED:-sip}"      # IEX volume is one exchange's share: it breaks the liquidity filter

notify() { .venv/bin/python -c 'import sys; from mtc.alerts import Alerter; Alerter("env").send(sys.argv[1])' "$1" || true; }

if ! $MTC alpaca-record --timeframe 1Day --feed "$FEED" --data "$BARS" \
      --symbols-file data/research/candidates.txt --symbols SPY,IWM >/dev/null 2>state/pead-paper-record.err; then
  notify "PEAD paper: bar recording failed (feed=$FEED): $(tail -1 state/pead-paper-record.err)"
fi
OUT=$($MTC pead-paper run --start "$START" --prices "$BARS" 2>&1); CODE=$?
notify "PEAD paper: $(echo "$OUT" | tail -1)"
exit $CODE

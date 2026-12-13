import sys, json, time, csv, os
sys.path.insert(0, "/Users/zachbas/matthtc-site/engine")
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor
from mtc.feeds import yahoo as Y
S = sys.argv[1]
os.makedirs(f"{S}/cefprices", exist_ok=True); os.makedirs(f"{S}/cefraw", exist_ok=True)
def raw(sym):
    import urllib.parse
    p = {"period1": str(int(datetime(2011,1,1).timestamp())), "period2": str(int(time.time())), "interval": "1d", "events": "div,split"}
    return Y.request("GET", Y.CHART_URL + urllib.parse.quote(Y.yahoo_symbol(sym)), headers=Y.HEADERS, params=p, retries=1)
def closes(payload):
    r = payload["chart"]["result"][0]; ts = r.get("timestamp") or []
    c = r["indicators"]["quote"][0].get("close") or []
    tz = Y._tz(r["meta"])
    return {Y._local_date(t, tz).isoformat(): v for t, v in zip(ts, c) if v is not None}
def one(t):
    try: nav = raw(f"X{t}X")
    except Exception: return t, "no nav"
    try:
        pr = raw(t)
        bars = Y.parse_chart(t, pr).bars
    except Exception as e: return t, f"no price {e!r}"[:80]
    with open(f"{S}/cefraw/{t}.json", "w") as f: json.dump({"nav": closes(nav), "close": closes(pr)}, f)
    with open(f"{S}/cefprices/{t}.csv", "w", newline="") as f:
        w = csv.writer(f); w.writerow(["ts","open","high","low","close","volume"])
        for b in bars: w.writerow([b.ts.isoformat(), f"{b.open:.4f}", f"{b.high:.4f}", f"{b.low:.4f}", f"{b.close:.4f}", int(b.volume)])
    return t, "ok"
syms = sorted(set(open(f"{S}/cef_cands.txt").read().split()))
from collections import Counter
c = Counter()
with ThreadPoolExecutor(3) as ex:
    for i, (t, st) in enumerate(ex.map(one, syms)):
        c[st if st in ("ok", "no nav") else "error"] += 1
        if i % 100 == 0: print(i, dict(c), flush=True)
print("done", dict(c), flush=True)

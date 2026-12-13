import sys, json, os, glob, statistics, csv, sqlite3
sys.path.insert(0, "/Users/zachbas/matthtc-site/engine")
from datetime import date, datetime, timedelta
from mtc.signals import SignalStore
S = sys.argv[1]
db = f"{S}/cef.db"
if os.path.exists(db): os.remove(db)
st = SignalStore(db)
uni = []
n_ev = n_bad = 0
for f in sorted(glob.glob(f"{S}/cefraw/*.json")):
    t = os.path.basename(f)[:-5]
    d = json.load(open(f)); nav, close = d["nav"], d["close"]
    vol = {}
    for r in csv.DictReader(open(f"{S}/cefprices/{t}.csv")): vol[r["ts"][:10]] = float(r["volume"])
    days = sorted(k for k in close if k in nav and nav[k] and nav[k] > 0)
    # drop bad NAV prints: >25% move from the previous NAV
    clean, prev = [], None
    for k in days:
        if prev is not None and abs(nav[k] / prev - 1) > 0.25: n_bad += 1; continue
        clean.append(k); prev = nav[k]
    disc = {k: close[k] / nav[k] - 1 for k in clean}
    ks = clean
    # universe: weekly (Mondays), using data through the previous session
    alld = sorted(close)
    for i, k in enumerate(alld):
        dd = date.fromisoformat(k)
        if dd.weekday() != 0 or i < 20: continue
        hist = alld[i-20:i]
        dv = statistics.median(close[h] * vol.get(h, 0) for h in hist)
        if close[alld[i-1]] >= 5 and dv >= 200_000: uni.append((k, t))
    # signal every Friday with a NAV
    for j, k in enumerate(ks):
        dd = date.fromisoformat(k)
        if dd.weekday() != 4: continue
        lo = dd - timedelta(days=366)
        past = [disc[x] for x in ks[max(0, j-300):j] if date.fromisoformat(x) > lo]
        if len(past) < 200: continue
        m, sd = statistics.fmean(past[-252:]), statistics.pstdev(past[-252:])
        if sd <= 0: continue
        z = (disc[k] - m) / sd
        st.add_signal(f"cefz:{t}:{k}", t, "cefz", datetime.combine(dd, datetime.min.time()) + timedelta(hours=18), -z,
                      {"discount": round(disc[k], 5), "mean": round(m, 5), "sd": round(sd, 5)}, model="yahoo", prompt_version="v1", commit=False)
        n_ev += 1
st.commit()
uni.sort()
with open(f"{S}/cef_universe.csv", "w") as f:
    f.write("date,symbol\n"); f.writelines(f"{d},{s}\n" for d, s in uni)
print("funds", len(glob.glob(f"{S}/cefraw/*.json")), "events", n_ev, "bad NAV prints dropped", n_bad, "universe rows", len(uni))

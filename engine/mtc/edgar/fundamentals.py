"""Slow fundamental signals from XBRL companyfacts, stamped at each filing's acceptance time.

Kinds (see docs/EDGE.md, "Fundamental anomalies for a small book"):
  nsi  minus log(split-adjusted year-over-year change in cover-page shares outstanding)
  gp   latest fiscal-year gross profit / total assets at that fiscal year's end
  ag   minus total-asset growth over the year to this filing's period end

Point-in-time rules:
  * One event per ORIGINAL 10-Q or 10-K (amendments ignored), at its EDGAR acceptance time.
  * Only facts filed on or before that filing's date are used, and for each period the value
    from the first filing that reported it (later restatements never replace it).
All datetimes are naive America/New_York.

Run:  python3 -m mtc.edgar.fundamentals --symbols-file data/research/candidates.txt \
          --signals-db data/research/signals.db [--workers 8]
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from .client import EdgarCacheMiss, EdgarClient, filings as fetch_filings
from .earnings import NICE_RATIOS, detect_splits, eps_facts, split_factor

FORMS = ("10-Q", "10-K")
GP_TAGS = ("GrossProfit",)
REV_TAGS = ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet",
            "RevenueFromContractWithCustomerIncludingAssessedTax")
COST_TAGS = ("CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold")
YEAR = (350, 380)
PRIOR_FILING = (330, 400)
MAX_NSI = math.log(3)


@dataclass
class Event:
    symbol: str
    cik: int
    kind: str
    accession: str
    form: str
    period_end: date
    accepted: datetime
    value: float
    meta: dict


def _d(s):
    return date.fromisoformat(s) if s else None


def _facts(cf: dict, ns: str, tag: str, unit: str) -> list[dict]:
    out = []
    for f in (((cf.get("facts") or {}).get(ns) or {}).get(tag) or {}).get("units", {}).get(unit, []):
        if f.get("val") is None or not f.get("filed") or not f.get("end"):
            continue
        out.append({**f, "filed": _d(f["filed"]), "end": _d(f["end"]), "start": _d(f.get("start"))})
    return out


def _first_filed(facts: list[dict], asof: date) -> dict:
    """(start, end) -> the earliest-filed fact on or before `asof`."""
    best: dict = {}
    for f in facts:
        if f["filed"] > asof:
            continue
        k = (f["start"], f["end"])
        if k not in best or (f["filed"], f.get("accn", "")) < (best[k]["filed"], best[k].get("accn", "")):
            best[k] = f
    return best


def _annual(facts: list[dict], asof: date) -> dict[date, float]:
    """Fiscal-year end -> first-filed full-year value."""
    out = {}
    for (s, e), f in _first_filed(facts, asof).items():
        if s is not None and YEAR[0] <= (e - s).days <= YEAR[1]:
            out[e] = f["val"]
    return out


def _instant(facts: list[dict], asof: date) -> dict[date, float]:
    return {e: f["val"] for (s, e), f in _first_filed(facts, asof).items() if s is None}


def _near_split(ratio: float, tol: float = 0.02) -> bool:
    return any(abs(ratio / c - 1) <= tol for n in NICE_RATIOS for c in (n, 1 / n))


def compute(symbol: str, cik: int, cf: dict, filings: list[dict], start: date | None = None) -> list[Event]:
    originals = [f for f in filings if f["form"] in FORMS and f["accepted"] is not None]
    by_accn = {f["accession"]: f for f in originals}
    shares = _facts(cf, "dei", "EntityCommonStockSharesOutstanding", "shares")
    assets = _facts(cf, "us-gaap", "Assets", "USD")
    gp_f = [x for t in GP_TAGS for x in _facts(cf, "us-gaap", t, "USD")]
    rev_f = {t: _facts(cf, "us-gaap", t, "USD") for t in REV_TAGS}
    cost_f = {t: _facts(cf, "us-gaap", t, "USD") for t in COST_TAGS}
    splits = detect_splits(eps_facts(cf))

    # cover-page shares and period end per original filing
    cover: dict[str, float] = {}
    for f in shares:
        if f.get("accn") in by_accn:
            cover[f["accn"]] = cover.get(f["accn"], 0.0) + f["val"]
    pend: dict[str, date] = {}
    for f in assets:
        a = f.get("accn")
        if a in by_accn and f.get("start") is None and (a not in pend or f["end"] > pend[a]):
            pend[a] = f["end"]

    out: list[Event] = []
    for fl in originals:
        # facts carry EDGAR's filing date, which is the next business day for filings accepted
        # after 17:30, so compare against this filing's own filing date, not its acceptance date
        acc = fl["accession"]
        asof = _d(fl["filing_date"]) or fl["accepted"].date()
        if start is not None and asof < start:
            continue
        pe = pend.get(acc)
        base = dict(symbol=symbol, cik=cik, accession=acc, form=fl["form"],
                    period_end=pe or asof, accepted=fl["accepted"])

        # nsi
        sh = cover.get(acc)
        if sh and sh > 0:
            prev = [p for p in originals if p["accession"] in cover and cover[p["accession"]] > 0
                    and PRIOR_FILING[0] <= (fl["accepted"] - p["accepted"]).days <= PRIOR_FILING[1]]
            if prev:
                p = min(prev, key=lambda p: abs((fl["accepted"] - p["accepted"]).days - 365))
                factor = split_factor(splits, p["accepted"].date(), asof)
                ratio = sh / (cover[p["accession"]] * factor)
                if abs(math.log(ratio)) <= MAX_NSI and not (abs(ratio - 1) > 0.3 and _near_split(ratio)):
                    out.append(Event(kind="nsi", value=-math.log(ratio),
                                     meta={"shares": sh, "shares_prev": cover[p["accession"]],
                                           "split_factor": factor, "prev_accession": p["accession"]}, **base))

        inst = _instant(assets, asof)
        # ag
        if pe is not None and inst.get(pe):
            prior = [e for e in inst if YEAR[0] <= (pe - e).days <= YEAR[1] and inst[e] > 0]
            if prior:
                e0 = min(prior, key=lambda e: abs((pe - e).days - 365))
                g = inst[pe] / inst[e0] - 1
                out.append(Event(kind="ag", value=-g, meta={"assets": inst[pe], "assets_prev": inst[e0],
                                                            "prev_end": e0.isoformat()}, **base))

        # gp
        gp = _annual(gp_f, asof)
        src = "GrossProfit"
        if not gp:
            for rt, rf in rev_f.items():
                rev = _annual(rf, asof)
                if not rev:
                    continue
                for ct, cfx in cost_f.items():
                    cost = _annual(cfx, asof)
                    both = {e: rev[e] - cost[e] for e in rev if e in cost}
                    if both:
                        gp, src = both, f"{rt}-{ct}"
                        break
                if gp:
                    break
        fys = [e for e in gp if inst.get(e) and inst[e] > 0 and (asof - e).days <= 450]
        if fys:
            fy = max(fys)
            out.append(Event(kind="gp", value=gp[fy] / inst[fy],
                             meta={"gross_profit": gp[fy], "assets": inst[fy], "fy_end": fy.isoformat(),
                                   "source": src}, **base))
    return out


def events_for(client: EdgarClient, symbol: str, cik: int, start: date | None = None) -> list[Event]:
    return compute(symbol, cik, client.companyfacts(cik, None), fetch_filings(client, cik, None, None), start)


def write(store, events: list[Event], latency_minutes: float = 5) -> int:
    for e in events:
        store.add_signal(f"{e.kind}:{e.cik}:{e.accession}", e.symbol, e.kind,
                         e.accepted + timedelta(minutes=latency_minutes), e.value,
                         {**e.meta, "form": e.form, "period_end": e.period_end.isoformat(),
                          "accession": e.accession},
                         model="edgar", prompt_version="v1", commit=False)
    store.commit()
    return len(events)


_client = None


def _one(job):
    global _client
    cache, sym, cik = job
    if _client is None:
        _client = EdgarClient(cache, cache_only=True)
    try:
        return sym, events_for(_client, sym, cik), None
    except EdgarCacheMiss:
        return sym, [], "not cached"
    except Exception as e:                               # one bad company must not stop the batch
        return sym, [], repr(e)


def main(argv=None) -> None:
    import argparse
    from collections import Counter
    from concurrent.futures import ProcessPoolExecutor
    from pathlib import Path

    from ..signals import SignalStore
    from .tickers import load as load_tickers, norm

    root = Path(__file__).resolve().parents[2]
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--symbols-file", required=True)
    ap.add_argument("--signals-db", required=True)
    ap.add_argument("--cache", default=str(root / "data" / "edgar"))
    ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args(argv)
    syms = [norm(s) for s in Path(a.symbols_file).read_text().split() if s.strip()]
    tickers = load_tickers(EdgarClient(a.cache, cache_only=True))
    jobs = [(a.cache, s, tickers.get(s).cik) for s in syms if tickers.get(s)]
    store = SignalStore(a.signals_db)
    kinds, errs = Counter(), Counter()
    with ProcessPoolExecutor(a.workers) as pool:
        for i, (sym, evs, err) in enumerate(pool.map(_one, jobs, chunksize=8)):
            if err:
                errs[err if err == "not cached" else "failed"] += 1
                continue
            write(store, evs)
            kinds.update(e.kind for e in evs)
            if i % 500 == 0:
                print(f"  {i}/{len(jobs)} {dict(kinds)}", flush=True)
    print(f"done: {len(jobs)} companies, {dict(kinds)}, errors {dict(errs)}")


if __name__ == "__main__":
    main()

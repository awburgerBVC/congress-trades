"""Nightly pipeline: collect House + Senate PTRs, enrich, write docs/data/trades.json.

Usage:  python -m pipeline.build [--max-new N] [--skip-senate] [--skip-house] [--no-prices]
"""
import argparse
import datetime as dt
import logging
import os
import re
import sys

from . import house, prices, senate, why
from .common import DOCS_DATA, amount_mid, load_json, log, parse_amount, save_json, today, window_start
from .members import load_members

OUT = os.path.join(DOCS_DATA, "trades.json")


def _location(m, fallback_dist=None):
    if m:
        if m["chamber"] == "Senate":
            return m["state"]
        d = m["district"]
        return f"{m['state']}-{'AL' if d in (0, None) else d}"
    if fallback_dist and len(fallback_dist) >= 3:
        d = fallback_dist[2:].lstrip("0") or "AL"
        return f"{fallback_dist[:2]}-{d}"
    return None


_ASSET_JUNK = re.compile(r"(?:\s+|^)(?:F\s+S|S\s+O|D|L|C)(?:\s*:.*|\s*$)|\s+gfedcb?\b.*", re.S)


_SHARES = re.compile(r"(?i)\b(?:D|DESCRIPTION)\s*:[^:]*?\b([\d,]{1,9}(?:\.\d+)?)\s+shares?\b")


def disclosed_shares(a):
    """Some filers put the share count in the description line (D: 100 shares)."""
    m = _SHARES.search((a or "").replace("\x00", " "))
    if not m:
        return None
    try:
        n = float(m.group(1).replace(",", ""))
    except ValueError:
        return None
    return int(n) if n >= 1 else None


def clean_asset(a):
    a = (a or "").replace("\x00", " ")
    a = re.sub(r"^\d{6,}\s+(?:(?:SP|JT|DC)\s+)?", "", a)
    a = _ASSET_JUNK.sub("", a)
    a = re.sub(r"\s+-\s+-\s+", " - ", a)
    a = re.sub(r"\s+F$", "", " ".join(a.split()))
    return a.strip(" -")


def fmt_amount(low, high, raw):
    if low is None:
        return raw
    if high is None:
        return f"Over ${low - 1:,}" if low > 1000 else f"${low:,}"
    return f"${low:,} - ${high:,}"


def normalize(filings, chamber, members):
    rows, unmatched = [], set()
    for f in filings:
        if chamber == "House":
            m = members.match_house(f.get("first"), f.get("last"), f.get("dist"))
        else:
            m = members.match_senate(f.get("first"), f.get("last"))
        if not m:
            unmatched.add(f"{f.get('first')} {f.get('last')}")
        for i, t in enumerate(f.get("trades") or []):
            low, high = parse_amount(t["amount"])
            rows.append({
                "id": f"{chamber[0]}{f['doc'][:13]}-{i}",
                "name": m["name"] if m else f"{f.get('first', '')} {f.get('last', '')}".strip(),
                "chamber": chamber,
                "title": m["title"] if m else ("Senator" if chamber == "Senate" else "Representative"),
                "role": m["role"] if m else None,
                "party": m["party"] if m else None,
                "state": m["state"] if m else (f.get("dist") or "")[:2] or None,
                "location": _location(m, f.get("dist")),
                "committees": m["committees"] if m else [],
                "unmatched": m is None,
                "ticker": t["ticker"],
                "asset": clean_asset(t.get("asset")),
                "shares": disclosed_shares(t.get("asset")),
                "type": t["type"],
                "owner": t.get("owner") or "Self",
                "trade_date": t.get("trade_date"),
                "filed": f.get("filed"),
                "amount": fmt_amount(low, high, t["amount"]),
                "amount_low": low,
                "amount_high": high,
                "amount_mid": amount_mid(low, high),
                "url": f.get("url"),
            })
    if unmatched:
        log.info("%s filers not matched to a current member: %s", chamber, sorted(unmatched)[:20])
    return rows


def dedupe(rows):
    """Amended filings repeat trades; keep the latest-filed copy."""
    rows.sort(key=lambda r: r.get("filed") or "", reverse=True)
    seen, out = set(), []
    for r in rows:
        k = (r["name"], r["ticker"], r["trade_date"], r["type"], r["owner"], r["amount"])
        if k in seen:
            continue
        seen.add(k)
        out.append(r)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-new", type=int, default=None)
    ap.add_argument("--skip-house", action="store_true")
    ap.add_argument("--skip-senate", action="store_true")
    ap.add_argument("--no-prices", action="store_true")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    members = load_members()
    status = {}
    rows = []

    if not a.skip_house:
        try:
            hf = house.collect(max_new=a.max_new)
            rows += normalize(hf, "House", members)
            status["house"] = {"ok": True, "filings": len(hf),
                               "unreadable": sum(1 for f in hf if not f.get("readable"))}
        except Exception as e:  # noqa: BLE001
            log.error("House failed: %s", e)
            status["house"] = {"ok": False, "error": str(e)[:200]}
    if not a.skip_senate:
        try:
            sf, live = senate.collect(max_new=a.max_new)
            rows += normalize(sf, "Senate", members)
            status["senate"] = {"ok": live, "filings": len(sf),
                                "unreadable": sum(1 for f in sf if not f.get("readable"))}
        except Exception as e:  # noqa: BLE001
            log.error("Senate failed: %s", e)
            status["senate"] = {"ok": False, "error": str(e)[:200]}

    start = window_start().isoformat()
    rows = [r for r in dedupe(rows) if (r["trade_date"] or r["filed"] or "") >= start
            and (r["trade_date"] or "") <= today().isoformat()]
    log.info("trades in window: %d", len(rows))

    series = {}
    if not a.no_prices and rows:
        series = prices.fetch([r["ticker"] for r in rows],
                              window_start() - dt.timedelta(days=45))
        for r in rows:
            prices.enrich(r, series.get(r["ticker"]))

    n_why = why.run(rows, series.get, prices.window_stats)

    rows.sort(key=lambda r: (r.get("filed") or "", r.get("trade_date") or ""), reverse=True)
    for r in rows:  # trim payload; committees ship once per member below
        r.pop("committees", None)
    prev = load_json(OUT, {})
    save_json(OUT, {
        "generated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"),
        "window_start": start,
        "window_days": 180,
        "why_threshold": why.THRESHOLD,
        "why_groups": n_why,
        "status": status,
        "members": {m["name"]: {"committees": m["committees"]} for m in members.all if m["committees"]},
        "trades": rows,
    }, compact=True)
    log.info("wrote %s (%d trades; previously %d)", OUT, len(rows), len(prev.get("trades", [])))
    if not any(s.get("ok") for s in status.values()):
        sys.exit(1)


if __name__ == "__main__":
    main()

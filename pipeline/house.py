"""House of Representatives Periodic Transaction Reports (PTRs).

Index: yearly ZIP of XML from the House Clerk; each PTR is a PDF.
Electronically filed PDFs are parsed with pdfplumber; scanned paper
filings have no text layer and are recorded as unreadable."""
import datetime as dt
import io
import re
import time
import zipfile
from xml.etree import ElementTree

import pdfplumber

from .common import CACHE_DIR, get, load_json, log, mdy_to_iso, save_json, session, today, window_start

ZIP_URL = "https://disclosures-clerk.house.gov/public_disc/financial-pdfs/{y}FD.zip"
PDF_URL = "https://disclosures-clerk.house.gov/public_disc/ptr-pdfs/{y}/{doc}.pdf"
CACHE = f"{CACHE_DIR}/house.json"
PARSER_VERSION = 2

OWNERS = {"": "Self", "SP": "Spouse", "JT": "Joint", "DC": "Child"}
EQUITY_TAGS = {"ST", "EF", "EQ"}
TICKER = re.compile(r"\(([A-Za-z][A-Za-z.\-]{0,6})\)")
TAG = re.compile(r"\[([A-Za-z]{2})\]")
STOP = re.compile(r"(?i)\b(FIL[I1]NG\s+STATUS|SUBHOLDING\s+OF|DESCRIPTION|LOCATION|COMMENTS?)\s*:"
                  r"|(?:^|\s)(?:F\s+S|S\s+O|D|L|C)\s*:\s")
DATE = r"\d{1,2}/\d{1,2}/\d{2,4}"
AMT = r"(?:\$[\d,]+(?:\s*-\s*(?:gfedc\s*)?\$[\d,]+)?|Over\s+\$[\d,]+|Spouse/DC\s+Over\s+\$[\d,]+)"
# Fallback for rows pdfplumber failed to split into columns.
ROW = re.compile(
    rf"(?:(?P<own>SP|JT|DC)\s+)?(?P<asset>.+?)\s+(?P<type>P|S\s*\(partial\)|S|E)\s+"
    rf"(?P<d1>{DATE})\s+(?P<d2>{DATE})\s+(?P<amt>{AMT})(?P<rest>.*)",
    re.I | re.S,
)


def _type(code):
    c = (code or "").strip().upper().replace(" ", "")
    if c.startswith("S(PARTIAL"):
        return "Sale (partial)"
    return {"P": "Purchase", "S": "Sale", "E": "Exchange"}.get(c)


def _clean(s):
    return " ".join((s or "").replace("\x00", " ").split())


def _asset_fields(asset_text):
    """Return (ticker, asset_name) if this is an equity row, else None."""
    region = asset_text
    stop = STOP.search(region)
    if stop:
        region = region[: stop.start()]
    tag = TAG.search(region)
    if tag and tag.group(1).upper() not in EQUITY_TAGS:
        return None
    tickers = TICKER.findall(region)
    if not tickers:
        return None
    tk = tickers[-1].upper()
    name = TAG.sub(" ", region)
    name = name.replace(f"({tickers[-1]})", " ")
    name = re.sub(r"(?i)\bgfedcb?\b|\$[\d,]+", " ", name)
    name = _clean(name).strip(" -")
    return tk, name


def _header_map(row):
    m = {}
    for i, cell in enumerate(row):
        c = _clean(cell).lower()
        if not c:
            continue
        if "asset" in c:
            m["asset"] = i
        elif "transaction type" in c or c == "type":
            m["type"] = i
        elif "notification" in c:
            m["notif"] = i
        elif "date" in c and "type" not in c:
            m.setdefault("date", i)
        elif "amount" in c:
            m["amount"] = i
        elif "owner" in c:
            m["owner"] = i
    return m if {"asset", "type", "date", "amount"} <= m.keys() else None


def parse_pdf(pdf_bytes, year):
    """-> (trades, readable). trades: list of dicts with raw fields."""
    trades = []
    text_chars = 0
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        cols = None
        for page in pdf.pages:
            text_chars += len(page.chars)
            for table in page.extract_tables() or []:
                for row in table:
                    if not row:
                        continue
                    hm = _header_map(row)
                    if hm:
                        cols = hm
                        continue
                    cells = [c for c in row if c]
                    jammed = len(cells) == 1 and row[0]
                    if cols and not jammed and len(row) > max(cols.values()):
                        t = _type(row[cols["type"]])
                        if not t:
                            continue
                        af = _asset_fields(_clean(row[cols["asset"]]))
                        if not af:
                            continue
                        own = _clean(row[cols["owner"]]).upper() if "owner" in cols else ""
                        trades.append({
                            "ticker": af[0], "asset": af[1], "type": t,
                            "owner": OWNERS.get(own, own.title() or "Self"),
                            "trade_date": mdy_to_iso(_clean(row[cols["date"]]), year),
                            "amount": _clean(row[cols["amount"]]),
                        })
                    else:
                        tr = _parse_loose(" ".join(_clean(c) for c in cells), year)
                        if tr:
                            trades.append(tr)
    # dedupe pdfplumber re-emits (identical rows across page breaks)
    seen, out = set(), []
    for t in trades:
        k = (t["ticker"], t["type"], t["owner"], t["trade_date"], t["amount"])
        if k not in seen:
            seen.add(k)
            out.append(t)
    return out, text_chars > 200


def _parse_loose(text, year):
    m = ROW.search(text)
    if not m:
        return None
    asset = m.group("asset")
    rest = m.group("rest")
    af = _asset_fields(asset) or _asset_fields(asset + " " + rest)
    if not af:
        return None
    amt = re.sub(r"(?i)gfedcb?\s*", "", _clean(m.group("amt")))
    if "-" in amt and not re.search(r"-\s*\$", amt):
        amt = amt.split("-")[0].strip()  # high half wrapped away; band table restores it
    return {
        "ticker": af[0], "asset": af[1], "type": _type(m.group("type")),
        "owner": OWNERS.get((m.group("own") or "").upper(), "Self"),
        "trade_date": mdy_to_iso(m.group("d1"), year),
        "amount": amt,
    }


def fetch_index(s, year):
    r = get(s, ZIP_URL.format(y=year), timeout=90)
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        name = next(n for n in z.namelist() if n.lower().endswith(".xml"))
        root = ElementTree.parse(z.open(name)).getroot()
    out = []
    for m in root.findall("Member"):
        if (m.findtext("FilingType") or "").strip() != "P":
            continue
        out.append({
            "doc": (m.findtext("DocID") or "").strip(),
            "first": _clean(m.findtext("First")),
            "last": _clean(m.findtext("Last")),
            "dist": _clean(m.findtext("StateDst")),
            "filed": mdy_to_iso(m.findtext("FilingDate") or ""),
            "year": year,
        })
    return out


def collect(max_new=None, delay=0.35):
    """Return list of filings {doc, first, last, dist, filed, url, readable, trades}."""
    s = session()
    cache = load_json(CACHE, {})
    start = window_start()
    years = sorted({today().year, (start - dt.timedelta(days=1)).year})
    filings = []
    for y in years:
        try:
            idx = fetch_index(s, y)
            log.info("House %d index: %d PTRs", y, len(idx))
            filings += idx
        except Exception as e:  # noqa: BLE001
            log.error("House index %d failed: %s", y, e)
    if not filings and not cache:
        raise RuntimeError("House index unavailable")

    filings = [f for f in filings if f["doc"] and f["filed"] and f["filed"] >= start.isoformat()]
    todo = [f for f in filings
            if cache.get(f["doc"], {}).get("v") != PARSER_VERSION]
    if max_new:
        todo = todo[:max_new]
    log.info("House: %d filings in window, %d to fetch", len(filings), len(todo))
    for i, f in enumerate(todo, 1):
        url = PDF_URL.format(y=f["year"], doc=f["doc"])
        try:
            pdf = get(s, url, timeout=60).content
            trades, readable = parse_pdf(pdf, f["year"])
        except Exception as e:  # noqa: BLE001
            log.warning("House %s failed: %s", f["doc"], e)
            continue
        cache[f["doc"]] = {**f, "url": url, "readable": readable, "trades": trades, "v": PARSER_VERSION}
        if i % 50 == 0:
            log.info("  House %d/%d", i, len(todo))
            save_json(CACHE, cache)
        time.sleep(delay)

    # prune filings that fell well out of the window
    cutoff = (start - dt.timedelta(days=30)).isoformat()
    cache = {k: v for k, v in cache.items() if v.get("filed", "") >= cutoff}
    save_json(CACHE, cache)
    return [v for v in cache.values() if v.get("filed", "") >= start.isoformat()]

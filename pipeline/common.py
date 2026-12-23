"""Shared helpers: HTTP, dates, amounts, JSON cache files."""
import datetime as dt
import json
import logging
import os
import re
import time

import requests

log = logging.getLogger("ctw")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE_DIR = os.path.join(ROOT, "data", "cache")
DOCS_DATA = os.path.join(ROOT, "docs", "data")

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0 Safari/537.36 CongressTradeWatch/1.0")

WINDOW_DAYS = 180


def today():
    return dt.datetime.now(dt.timezone.utc).date()


def window_start():
    return today() - dt.timedelta(days=WINDOW_DAYS)


def session():
    s = requests.Session()
    s.headers["User-Agent"] = UA
    return s


def get(s, url, tries=3, timeout=45, **kw):
    last = None
    for i in range(tries):
        try:
            r = s.get(url, timeout=timeout, **kw)
            r.raise_for_status()
            return r
        except Exception as e:  # noqa: BLE001
            last = e
            if i < tries - 1:
                time.sleep(2 ** i)
    raise last


_DATE_RE = re.compile(r"^\s*(\d{1,2})/(\d{1,2})/(\d{2,4})\s*$")


def mdy_to_iso(s, fallback_year=None):
    """'3/7/2026' -> '2026-03-07'. Returns None if unreadable. Snaps garbled
    years (OCR noise) to fallback_year when given."""
    m = _DATE_RE.match(s or "")
    if not m:
        return None
    mo, d, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if y < 100:
        y += 2000
    if fallback_year and not (2008 <= y <= today().year + 1):
        y = fallback_year
    try:
        return dt.date(y, mo, d).isoformat()
    except ValueError:
        return None


_NUM = re.compile(r"\$?\s*([\d,]+(?:\.\d+)?)")


# Standard STOCK Act reporting bands (low -> high)
BANDS = {1001: 15000, 15001: 50000, 50001: 100000, 100001: 250000, 250001: 500000,
         500001: 1000000, 1000001: 5000000, 5000001: 25000000, 25000001: 50000000}


def parse_amount(s):
    """'$15,001 - $50,000' -> (15001, 50000); 'Over $50,000,000' -> (50000001, None)."""
    s = " ".join((s or "").split())
    nums = [float(n.replace(",", "")) for n in _NUM.findall(s)]
    nums = [n for n in nums if n >= 1]
    if not nums:
        return None, None
    if "over" in s.lower():
        return int(nums[-1]) + 1, None
    if len(nums) >= 2:
        return int(nums[0]), int(nums[1])
    low = int(nums[0])
    return low, BANDS.get(low)


def amount_mid(low, high):
    if low is None:
        return None
    return (low + high) / 2 if high else low


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save_json(path, obj, compact=False):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        if compact:
            json.dump(obj, f, separators=(",", ":"), ensure_ascii=False)
        else:
            json.dump(obj, f, indent=1, ensure_ascii=False, sort_keys=True)
    os.replace(tmp, path)


def norm_name(s):
    import unicodedata
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z]", "", s.lower())

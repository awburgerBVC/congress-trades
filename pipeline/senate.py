"""Senate Periodic Transaction Reports from the eFD system (efdsearch.senate.gov).

Flow: accept the site's usage notice, page through the DataTables JSON search
for PTRs filed in the window, then read each electronic PTR's HTML table.
If the site's firewall blocks plain HTTP (it sometimes blocks cloud IPs),
the same flow runs in a headless browser via Playwright."""
import datetime as dt
import re
import time

from bs4 import BeautifulSoup

from .common import CACHE_DIR, UA, load_json, log, mdy_to_iso, save_json, session, window_start

BASE = "https://efdsearch.senate.gov"
CACHE = f"{CACHE_DIR}/senate.json"
PARSER_VERSION = 2


class Blocked(Exception):
    pass


def _type(s):
    s = (s or "").lower()
    if "purchase" in s:
        return "Purchase"
    if "partial" in s:
        return "Sale (partial)"
    if "sale" in s:
        return "Sale"
    if "exchange" in s:
        return "Exchange"
    return None


def _is_equity(asset_type):
    a = (asset_type or "").lower()
    if "option" in a or "non-public" in a:
        return False
    return "stock" in a or "other securities" in a or a in ("etf", "exchange traded fund")


def parse_ptr_html(html):
    soup = BeautifulSoup(html, "html.parser")
    table = soup.find("table", class_="table-striped") or soup.find("table")
    if not table:
        return None  # not a PTR page (blocked / expired session)
    heads = [th.get_text(" ", strip=True).lower() for th in table.select("thead th")]
    idx = {}
    for i, h in enumerate(heads):
        if "transaction date" in h:
            idx["date"] = i
        elif "owner" in h:
            idx["owner"] = i
        elif "ticker" in h:
            idx["ticker"] = i
        elif "asset name" in h:
            idx["asset"] = i
        elif "asset type" in h:
            idx["atype"] = i
        elif h == "type" or ("type" in h and "asset" not in h):
            idx["type"] = i
        elif "amount" in h:
            idx["amount"] = i
    if not idx:
        idx = {"date": 1, "owner": 2, "ticker": 3, "asset": 4, "atype": 5, "type": 6, "amount": 7}
    out = []
    rows = table.select("tbody tr") or table.find_all("tr")[1:]
    for tr in rows:
        cells = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
        if len(cells) <= max(idx.values()):
            continue
        c = lambda k: " ".join(cells[idx[k]].split()) if k in idx else ""  # noqa: E731
        tk = c("ticker").upper()
        if tk in ("", "--", "N/A") or not _is_equity(c("atype")):
            continue
        t = _type(c("type"))
        if not t:
            continue
        out.append({
            "ticker": tk.split()[0],
            "asset": c("asset"),
            "type": t,
            "owner": {"Dependent Child": "Child"}.get(c("owner"), c("owner") or "Self"),
            "trade_date": mdy_to_iso(c("date")),
            "amount": c("amount"),
        })
    return out


def _parse_search_rows(rows):
    out = []
    for r in rows:
        if len(r) < 5:
            continue
        link = r[3] if "href" in str(r[3]) else (r[5] if len(r) > 5 else "")
        m = re.search(r"href=[\"']([^\"']+)[\"']", str(link))
        if not m:
            continue
        href = m.group(1)
        label = re.sub(r"<[^>]+>", "", str(link))
        if "Periodic" not in label and "Periodic" not in str(r[3]):
            continue
        um = re.search(r"/(ptr|paper)/([0-9a-fA-F-]+)/", href)
        if not um:
            continue
        out.append({
            "doc": um.group(2),
            "paper": um.group(1) == "paper",
            "amendment": "amendment" in label.lower(),
            "first": " ".join(str(r[0]).split()),
            "last": " ".join(str(r[1]).split()),
            "office": " ".join(str(r[2]).split()),
            "filed": mdy_to_iso(str(r[4]).strip()),
            "url": href if href.startswith("http") else BASE + href,
        })
    return out


def _search_form(csrf, start_str, offset, length=100):
    return {
        "start": str(offset), "length": str(length),
        "report_types": "[11]", "filer_types": "[]",
        "report_type_id": "11", "filer_type_id": "1",
        "submitted_start_date": start_str, "submitted_end_date": "",
        "candidate_state": "", "senator_state": "", "office_id": "",
        "first_name": "", "last_name": "",
        "csrfmiddlewaretoken": csrf,
    }


# ---------------------------------------------------------------- HTTP path
class HttpClient:
    def __init__(self):
        self.s = session()
        r = self.s.get(f"{BASE}/search/home/", timeout=30)
        self._check(r)
        tok = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', r.text)
        csrf = tok.group(1) if tok else self.s.cookies.get("csrftoken")
        if not csrf:
            raise Blocked("no CSRF token")
        r = self.s.post(f"{BASE}/search/home/", timeout=30,
                        data={"prohibition_agreement": "1", "csrfmiddlewaretoken": csrf},
                        headers={"Referer": f"{BASE}/search/home/", "Origin": BASE})
        self._check(r)
        self.csrf = self.s.cookies.get("csrftoken") or csrf

    @staticmethod
    def _check(r):
        if r.status_code in (403, 429) or not r.text.strip():
            raise Blocked(f"HTTP {r.status_code}")

    def search(self, start_str):
        out, offset = [], 0
        while True:
            r = self.s.post(f"{BASE}/search/report/data/", timeout=45,
                            data=_search_form(self.csrf, start_str, offset),
                            headers={"Referer": f"{BASE}/search/", "Origin": BASE,
                                     "X-Requested-With": "XMLHttpRequest", "X-CSRFToken": self.csrf})
            self._check(r)
            try:
                d = r.json()
            except ValueError as e:
                raise Blocked("non-JSON search response") from e
            rows = d.get("data") or []
            out += _parse_search_rows(rows)
            offset += len(rows)
            if not rows or offset >= int(d.get("recordsFiltered") or d.get("recordsTotal") or 0):
                return out

    def page(self, url):
        r = self.s.get(url, timeout=45)
        self._check(r)
        if "/search/home" in r.url:
            raise Blocked("session expired")
        return r.text

    def close(self):
        pass


# ---------------------------------------------------------- browser path
class BrowserClient:
    def __init__(self):
        from playwright.sync_api import sync_playwright
        self._pw = sync_playwright().start()
        self.browser = self._pw.chromium.launch(headless=True)
        self.ctx = self.browser.new_context(user_agent=UA)
        self.p = self.ctx.new_page()
        self.p.goto(f"{BASE}/search/home/", wait_until="domcontentloaded", timeout=60000)
        box = self.p.locator("input[name='prohibition_agreement']")
        if box.count():
            box.first.check()
            self.p.wait_for_url("**/search/**", timeout=20000)
        self.p.wait_for_timeout(1000)

    def search(self, start_str):
        out, offset = [], 0
        while True:
            d = self.p.evaluate(
                """async ([form]) => {
                    const csrf = (document.cookie.match(/csrftoken=([^;]+)/)||[])[1] || '';
                    form.csrfmiddlewaretoken = csrf;
                    const r = await fetch('/search/report/data/', {method:'POST',
                      headers:{'Content-Type':'application/x-www-form-urlencoded','X-CSRFToken':csrf,
                               'X-Requested-With':'XMLHttpRequest'},
                      body:new URLSearchParams(form)});
                    return await r.json();
                }""", [_search_form("", start_str, offset)])
            rows = d.get("data") or []
            out += _parse_search_rows(rows)
            offset += len(rows)
            if not rows or offset >= int(d.get("recordsFiltered") or d.get("recordsTotal") or 0):
                return out

    def page(self, url):
        self.p.goto(url, wait_until="domcontentloaded", timeout=60000)
        return self.p.content()

    def close(self):
        self.browser.close()
        self._pw.stop()


def collect(max_new=None, delay=1.5):
    cache = load_json(CACHE, {})
    start = window_start()
    start_str = start.strftime("%m/%d/%Y") + " 00:00:00"
    client, mode = None, None
    try:
        client, mode = HttpClient(), "http"
        found = client.search(start_str)
    except Exception as e:  # noqa: BLE001
        log.warning("Senate HTTP path failed (%s); trying headless browser", e)
        try:
            client, mode = BrowserClient(), "browser"
            found = client.search(start_str)
        except Exception as e2:  # noqa: BLE001
            log.error("Senate browser path failed: %s", e2)
            found = None

    if found is not None:
        found = [f for f in found if (f.get("filed") or "") >= start.isoformat()
                 and "candidate" not in f.get("office", "").lower()]
        log.info("Senate: %d PTR filings since %s (%s)", len(found), start_str, mode)
        todo = [f for f in found if cache.get(f["doc"], {}).get("v") != PARSER_VERSION]
        todo.sort(key=lambda f: f.get("filed") or "", reverse=True)
        if max_new:
            todo = todo[:max_new]
        fails = 0
        for i, f in enumerate(todo, 1):
            if fails >= 4:
                log.warning("Senate: rate-limited; %d filings left for the next run", len(todo) - i + 1)
                break
            if f["paper"]:
                cache[f["doc"]] = {**f, "readable": False, "trades": [], "v": PARSER_VERSION}
                continue
            try:
                trades = parse_ptr_html(client.page(f["url"]))
            except Exception as e:  # noqa: BLE001
                trades, err = None, e
            else:
                err = "no table"
            if trades is None:
                fails += 1
                log.warning("Senate %s failed (%s); backing off", f["doc"], err)
                time.sleep(60 * fails)
                continue
            fails = 0
            cache[f["doc"]] = {**f, "readable": True, "trades": trades, "v": PARSER_VERSION}
            if i % 25 == 0:
                save_json(CACHE, cache)
            time.sleep(delay)
    if client:
        try:
            client.close()
        except Exception:  # noqa: BLE001
            pass

    cutoff = (start - dt.timedelta(days=30)).isoformat()
    cache = {k: v for k, v in cache.items() if v.get("filed", "") >= cutoff}
    save_json(CACHE, cache)
    filings = [v for v in cache.values() if v.get("filed", "") >= start.isoformat()]
    return filings, (found is not None)

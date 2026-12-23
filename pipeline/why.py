"""AI research notes for large trades (estimated value over $150K).

For each qualifying trade group (same member, ticker, date and direction),
Claude searches the web — company news, earnings, sector/policy events, the
member's committee work, prior trading pattern — and writes a sourced,
clearly-labelled explanation of why the trade may have been made.
Results are cached in docs/data/why/<id>.json and never regenerated."""
import hashlib
import json
import os
import re
import time

import requests

from .common import DOCS_DATA, log, save_json

THRESHOLD = 150_000
WHY_DIR = os.path.join(DOCS_DATA, "why")
API = "https://api.anthropic.com/v1/messages"
MODEL = os.environ.get("WHY_MODEL") or "claude-sonnet-5-6"
MAX_PER_RUN = int(os.environ.get("WHY_MAX_PER_RUN", "25"))

SYSTEM = """You are a careful financial research analyst. You explain why a member of the
U.S. Congress may have made a specific, publicly disclosed stock trade.

Use web search to investigate, focusing on the weeks before and after the trade date:
- company-specific news: earnings, guidance, deals, product news, analyst moves, lawsuits
- sector, macro and market events affecting the stock
- legislation, hearings, contracts, regulation or briefings tied to the member's committees
- the member's (or spouse's) known holdings, business ties, prior trades in this stock,
  and whether accounts are known to be professionally managed
- whether the trade looks routine (rebalancing, tax-loss selling, diversification, liquidity)

Rules:
- Disclosures give only dollar ranges and are filed up to 45 days late; say so if relevant.
- Separate documented fact (with sources) from inference. Label speculation plainly.
- Be even-handed. Mundane explanations are often the most likely. Never state or imply
  illegal conduct as fact; if timing coincides with non-public committee activity, describe
  the coincidence neutrally and note it is not evidence of wrongdoing.
- Only cite sources you actually found. Do not invent facts, dates or quotes.

Finish with ONLY a JSON object wrapped in <json></json> tags, with these keys:
{"summary": "2-3 sentence plain-English bottom line",
 "likely_reasons": [{"reason": "...", "evidence": "...", "confidence": "high|medium|low"}],
 "timeline": [{"date": "YYYY-MM-DD", "event": "..."}],
 "committee_relevance": "how (if at all) the member's committee work relates to this company",
 "pattern": "what is known about the member's prior trading in this stock or sector",
 "caveats": "limits of this analysis",
 "sources": [{"title": "...", "url": "..."}]}"""


def group_id(t):
    key = f"{t['chamber']}|{t['name']}|{t['ticker']}|{t['trade_date']}|{t['type'].split()[0]}"
    return hashlib.sha1(key.encode()).hexdigest()[:12]


def qualifies(t):
    return (t.get("amount_mid") or 0) > THRESHOLD and t.get("trade_date") and t.get("ticker")


def _call(messages, key):
    body = {"model": MODEL, "max_tokens": 6000, "system": SYSTEM, "messages": messages,
            "tools": [{"type": "web_search_20250305", "name": "web_search", "max_uses": 8}]}
    for attempt in range(4):
        r = requests.post(API, json=body, timeout=300, headers={
            "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
        if r.status_code in (429, 500, 502, 503, 529):
            time.sleep(15 * (attempt + 1))
            continue
        r.raise_for_status()
        return r.json()
    r.raise_for_status()


def research(group, key):
    t0 = group["trades"][0]
    facts = {
        "member": t0["name"], "title": t0.get("title"), "leadership_role": t0.get("role"),
        "party": t0.get("party"), "state": t0.get("location"),
        "committees": t0.get("committees") or "unknown",
        "ticker": t0["ticker"], "company": t0.get("asset"),
        "transaction": t0["type"], "trade_date": t0["trade_date"], "filed_date": t0.get("filed"),
        "disclosed_amounts": [f"{x['amount']} ({x.get('owner')})" for x in group["trades"]],
        "price_context": group.get("price_context"),
        "other_disclosed_trades_by_member_in_this_ticker_last_180_days": group.get("related", [])[:15],
    }
    prompt = ("Research and explain this disclosed congressional stock trade.\n\n"
              + json.dumps(facts, indent=1, default=str))
    messages = [{"role": "user", "content": prompt}]
    searches, found = 0, {}
    for _ in range(6):  # handle pause_turn continuations
        resp = _call(messages, key)
        searches += (resp.get("usage", {}).get("server_tool_use") or {}).get("web_search_requests", 0)
        for b in resp.get("content", []):
            if b.get("type") == "web_search_tool_result" and isinstance(b.get("content"), list):
                for r in b["content"]:
                    if r.get("url"):
                        found.setdefault(r["url"], r.get("title") or r["url"])
        if resp.get("stop_reason") == "pause_turn":
            messages = messages + [{"role": "assistant", "content": resp["content"]}]
            continue
        break
    text = "".join(b.get("text", "") for b in resp.get("content", []) if b.get("type") == "text")
    m = re.search(r"<json>(.*?)</json>", text, re.S) or re.search(r"(\{.*\})", text, re.S)
    if not m:
        raise ValueError("no JSON in response")
    data = json.loads(m.group(1))
    # Keep only cited URLs that the search actually returned, plus fill from results.
    cited = [s for s in data.get("sources", []) if s.get("url") in found]
    if not cited:
        cited = [{"title": v, "url": k} for k, v in list(found.items())[:8]]
    data["sources"] = cited
    return data, searches


def run(trades, series_for, stats_fn):
    """Attach `why` ids to qualifying trades; research new ones if an API key exists."""
    key = os.environ.get("ANTHROPIC_API_KEY")
    groups = {}
    for t in trades:
        if qualifies(t):
            gid = group_id(t)
            t["why"] = gid
            groups.setdefault(gid, {"id": gid, "trades": []})["trades"].append(t)
    existing = {f[:-5] for f in os.listdir(WHY_DIR) if f.endswith(".json")} if os.path.isdir(WHY_DIR) else set()
    todo = [g for gid, g in groups.items() if gid not in existing]
    # newest trades first
    todo.sort(key=lambda g: g["trades"][0]["trade_date"], reverse=True)
    log.info("why: %d qualifying groups, %d already researched, %d pending",
             len(groups), len(groups) - len(todo), len(todo))
    if not key:
        log.warning("why: ANTHROPIC_API_KEY not set; skipping research")
    else:
        for g in todo[:MAX_PER_RUN]:
            t0 = g["trades"][0]
            g["price_context"] = stats_fn(series_for(t0["ticker"]), t0["trade_date"])
            g["related"] = [f"{x['trade_date']} {x['type']} {x['amount']}" for x in trades
                            if x["name"] == t0["name"] and x["ticker"] == t0["ticker"]
                            and group_id(x) != g["id"]]
            try:
                data, n = research(g, key)
            except Exception as e:  # noqa: BLE001
                log.warning("why %s (%s %s) failed: %s", g["id"], t0["name"], t0["ticker"], e)
                continue
            keep = ("name", "title", "role", "party", "location", "chamber", "ticker", "asset",
                    "type", "trade_date", "filed", "committees", "url")
            save_json(os.path.join(WHY_DIR, f"{g['id']}.json"), {
                "id": g["id"], "model": MODEL, "searches": n,
                "generated": time.strftime("%Y-%m-%d"),
                "trade": {k: t0.get(k) for k in keep},
                "amounts": [{"amount": x["amount"], "owner": x.get("owner")} for x in g["trades"]],
                "price_context": g["price_context"],
                "analysis": data,
            })
            existing.add(g["id"])
            log.info("why: researched %s %s (%d searches)", t0["name"], t0["ticker"], n)
    # Only link trades whose write-up exists.
    for t in trades:
        if t.get("why") and t["why"] not in existing:
            t["why_pending"] = True
            del t["why"]
    return len(groups)


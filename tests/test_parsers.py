"""Offline checks for the parsers. Run: python tests/test_parsers.py"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from pipeline.common import parse_amount  # noqa: E402
from pipeline.house import _parse_loose, parse_pdf  # noqa: E402
from pipeline.senate import _parse_search_rows, parse_ptr_html  # noqa: E402


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    return cond


ok = True
ok &= check(parse_amount("$1,001 - $15,000") == (1001, 15000), "amount range")
ok &= check(parse_amount("$50,001 -") == (50001, 100000), "amount band restore")
ok &= check(parse_amount("Over $50,000,000") == (50000001, None), "amount over")

t = _parse_loose("SP Microsoft Corporation - Common Stock S 03/01/2026 03/02/2026 $15,001 - (MSFT) [ST] $50,000 F S : New", 2026)
ok &= check(t and t["ticker"] == "MSFT" and t["owner"] == "Spouse" and t["asset"] == "Microsoft Corporation - Common Stock", "house jammed row")
ok &= check(_parse_loose("JT Maryland St Health 5% P 02/12/2025 03/08/2025 $50,001 - [GS] $100,000", 2025) is None, "house non-equity rejected")

trades, readable = parse_pdf(open(os.path.join(HERE, "fixtures/house_sample.pdf"), "rb").read(), 2026)
ok &= check(readable and [x["ticker"] for x in trades] == ["NVDA", "AAPL"], "house table pdf")
ok &= check(trades[0]["asset"] == "NVIDIA Corporation - Common Stock" and trades[1]["type"] == "Sale (partial)", "house fields")

st = parse_ptr_html(open(os.path.join(HERE, "fixtures/senate_ptr.html")).read())
ok &= check([x["ticker"] for x in st] == ["MSFT", "XOM"], "senate table (bonds/options excluded)")
rows = _parse_search_rows([["A", "B", "B, A (Senator)", '<a href="/search/view/ptr/83de647b-ddf0/">Periodic Transaction Report for 12/01/2026</a>', "12/02/2026"]])
ok &= check(rows and rows[0]["filed"] == "2026-12-02" and not rows[0]["paper"], "senate search rows")

sys.exit(0 if ok else 1)

"""Builds a sample docs/data/trades.json for UI testing from real House rows
(house-stock-watcher-data) with SYNTHETIC prices. Never commit its output."""
import json, random, sys, datetime as dt, logging
sys.path.insert(0, '.')
logging.basicConfig(level=logging.INFO)
from pipeline.members import load_members
from pipeline.build import normalize, dedupe, OUT
from pipeline.common import save_json, window_start, mdy_to_iso
from pipeline import why

src = json.load(open(sys.argv[1]))
start = window_start().isoformat()
filings = {}
for r in src:
    td = mdy_to_iso(r['transaction_date']); fd = mdy_to_iso(r['disclosure_date'])
    if not td or td < start: continue
    first, *rest = r['representative'].split(' ')
    f = filings.setdefault(r['filing_id'], {'doc': r['filing_id'], 'first': first, 'last': rest[-1] if rest else '',
        'dist': r['district'], 'filed': fd, 'url': r['source_url'], 'readable': True, 'trades': []})
    f['trades'].append({'ticker': r['ticker'], 'asset': r['asset_description'], 'type': r['type'],
        'owner': {'Dependent Child': 'Child'}.get(r['owner'], r['owner']), 'trade_date': td, 'amount': r['amount']})
m = load_members()
rows = dedupe(normalize(list(filings.values()), 'House', m))
# a few fake senate rows for UI variety
sen = [x for x in m.all if x['chamber'] == 'Senate'][:6]
for i, s in enumerate(sen):
    for j, tk in enumerate(['NVDA', 'MSFT', 'XOM', 'LMT']):
        d = (dt.date.today() - dt.timedelta(days=10 + i * 17 + j * 5)).isoformat()
        rows.append({'id': f'S{i}{j}', 'name': s['name'], 'chamber': 'Senate', 'title': 'Senator', 'role': s['role'],
            'party': s['party'], 'state': s['state'], 'location': s['state'], 'former': False, 'ticker': tk,
            'asset': tk + ' Inc', 'type': ['Purchase', 'Sale', 'Sale (partial)'][(i + j) % 3], 'owner': 'Spouse',
            'trade_date': d, 'filed': d, 'amount': '$100,001 - $250,000' if j == 0 else '$15,001 - $50,000',
            'amount_low': 100001 if j == 0 else 15001, 'amount_high': 250000 if j == 0 else 50000,
            'amount_mid': 175000.5 if j == 0 else 32500.5, 'url': 'https://efdsearch.senate.gov/'})
random.seed(4)
for r in rows:
    p = round(random.uniform(8, 600), 2)
    r['est_price'] = p; r['est_shares'] = max(1, round(r['amount_mid'] / p)) if r['amount_mid'] else None
    r['perf'] = round(random.gauss(0.03, 0.15), 4); r['last_price'] = round(p * (1 + r['perf']), 2)
for r in rows: r.pop('committees', None)
big = [r for r in rows if why.qualifies(r)]
for r in big[:3]: r['why'] = 'sample'
for r in big[3:]: r['why_pending'] = True
rows.sort(key=lambda r: (r['filed'] or '', r['trade_date'] or ''), reverse=True)
save_json(OUT, {'generated': dt.datetime.now(dt.timezone.utc).isoformat(timespec='minutes'), 'window_start': start,
    'window_days': 180, 'why_threshold': 150000, 'sample': True,
    'status': {'house': {'ok': True, 'filings': len(filings), 'unreadable': 3}, 'senate': {'ok': True, 'filings': 6, 'unreadable': 1}},
    'members': {x['name']: {'committees': x['committees']} for x in m.all if x['committees']}, 'trades': rows}, compact=True)
print(len(rows), 'rows;', len(big), 'qualify for why')

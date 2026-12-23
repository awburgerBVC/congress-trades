"""Current members of Congress (party, state, district, title, committees)
from the public-domain unitedstates/congress-legislators dataset."""
import yaml

from .common import get, log, norm_name, session, today

BASE = "https://raw.githubusercontent.com/unitedstates/congress-legislators/main/"
PARTY = {"Democrat": "D", "Republican": "R", "Independent": "I"}
TERRITORY_TITLE = {"PR": "Resident Commissioner"}
DELEGATE_STATES = {"DC", "GU", "VI", "AS", "MP"}


class Members:
    def __init__(self, members):
        self.all = members
        self.house = {}          # (state, district) -> member
        self.by_last = {}        # (chamber, normalized last) -> [members]
        for m in members:
            if m["chamber"] == "House":
                self.house[(m["state"], m["district"])] = m
            for ln in m["lasts"]:
                self.by_last.setdefault((m["chamber"], ln), []).append(m)

    def match_house(self, first, last, state_dst):
        st, dist = None, None
        if state_dst and len(state_dst) >= 3:
            st, d = state_dst[:2].upper(), state_dst[2:]
            dist = int(d) if d.isdigit() else None
        m = self.house.get((st, dist))
        if m and _last_ok(m, last):
            return m
        return self._by_name("House", first, last, st) or self._by_name("Senate", first, last, st)

    def match_senate(self, first, last):
        return self._by_name("Senate", first, last, None) or self._by_name("House", first, last, None)

    def _by_name(self, chamber, first, last, state):
        cands = []
        for ln in _last_keys(last):
            cands += self.by_last.get((chamber, ln), [])
        cands = list({id(c): c for c in cands}.values())
        if state:
            cands = [c for c in cands if c["state"] == state] or cands
        if len(cands) > 1 and first:
            f = norm_name(first.split()[0]) if first.split() else ""
            narrowed = [c for c in cands if any(x.startswith(f[:3]) or f.startswith(x[:3]) for x in c["firsts"] if x)]
            cands = narrowed or cands
        return cands[0] if len(cands) == 1 else None


def _last_keys(last):
    last = (last or "").replace(",", " ").strip()
    keys = {norm_name(last)}
    parts = last.split()
    if parts:
        keys.add(norm_name(parts[-1]))
        keys.add(norm_name(parts[0]))
    keys.discard("")
    return keys


def _last_ok(m, last):
    return bool(_last_keys(last) & set(m["lasts"])) or not last


def load_members():
    s = session()
    leg = yaml.safe_load(get(s, BASE + "legislators-current.yaml").text)
    try:
        comms = yaml.safe_load(get(s, BASE + "committees-current.yaml").text)
        membership = yaml.safe_load(get(s, BASE + "committee-membership-current.yaml").text)
    except Exception as e:  # noqa: BLE001
        log.warning("committee data unavailable: %s", e)
        comms, membership = [], {}

    comm_names = {}
    for c in comms or []:
        comm_names[c["thomas_id"]] = c["name"]
    by_bio = {}
    for cid, people in (membership or {}).items():
        if cid not in comm_names:      # top-level committees only
            continue
        for p in people or []:
            by_bio.setdefault(p.get("bioguide"), []).append(comm_names[cid])

    now = today().isoformat()
    out = []
    for p in leg:
        t = p["terms"][-1]
        n = p["name"]
        chamber = "Senate" if t["type"] == "sen" else "House"
        st = t["state"]
        if chamber == "Senate":
            title = "Senator"
        elif st in DELEGATE_STATES:
            title = "Delegate"
        else:
            title = TERRITORY_TITLE.get(st, "Representative")
        role = None
        for r in p.get("leadership_roles", []) or []:
            if (r.get("chamber", chamber.lower()) == chamber.lower() and r.get("start", "") <= now
                    and (not r.get("end") or r["end"] > now)):
                role = r["title"]
        name = n.get("official_full") or f"{n.get('nickname') or n['first']} {n['last']}"
        out.append({
            "bioguide": p["id"]["bioguide"],
            "name": name,
            "firsts": [norm_name(x) for x in (n.get("first"), n.get("nickname"), n.get("middle")) if x],
            "lasts": list(_last_keys(n["last"]) | {norm_name(n["last"])}),
            "chamber": chamber,
            "title": title,
            "role": role,
            "party": PARTY.get(t.get("party"), (t.get("party") or "?")[:1]),
            "state": st,
            "district": t.get("district") if chamber == "House" else None,
            "committees": sorted(set(by_bio.get(p["id"]["bioguide"], []))),
        })
    log.info("members loaded: %d", len(out))
    return Members(out)

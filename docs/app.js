(() => {
  "use strict";
  const $ = (s) => document.querySelector(s);
  const PAGE = 50;
  const PARTY = { D: "Democrat", R: "Republican", I: "Independent" };
  const state = { all: [], view: [], sort: { key: "filed", dir: "desc" }, page: 1, data: null };

  // ---------- formatting
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const fmtDate = (iso) => {
    if (!iso) return "—";
    const [y, m, d] = iso.split("-").map(Number);
    return new Date(y, m - 1, d).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "2-digit" });
  };
  const money = (n, dp = 2) => n == null ? "—" : "$" + n.toLocaleString("en-US", { minimumFractionDigits: dp, maximumFractionDigits: dp });
  const compact = (n) => {
    if (n == null) return "—";
    if (n >= 1e9) return "$" + (n / 1e9).toFixed(1) + "B";
    if (n >= 1e6) return "$" + +(n / 1e6).toFixed(1) + "M";
    if (n >= 1e3) return "$" + Math.round(n / 1e3) + "K";
    return "$" + Math.round(n);
  };
  const shortAmt = (r) => {
    if (r.amount_low == null) return esc(r.amount);
    if (r.amount_high == null) return "Over " + compact(r.amount_low - 1);
    return compact(r.amount_low) + "–" + compact(r.amount_high);
  };
  const pct = (p) => p == null ? '<span class="muted">—</span>'
    : `<span class="${p >= 0 ? "up" : "down"}">${p >= 0 ? "+" : "−"}${Math.abs(p * 100).toFixed(1)}%</span>`;
  const kind = (t) => t.startsWith("Purchase") ? "buy" : t.startsWith("Sale") ? "sell" : "ex";
  const typeLabel = (t) => {
    const k = kind(t);
    const txt = k === "buy" ? "Buy" : k === "sell" ? (t.includes("partial") ? "Sell (part)" : "Sell") : "Exchange";
    return `<span class="t-${k}">${txt}</span>`;
  };
  const partyBadge = (p) => p ? `<span class="badge p-${esc(p)}" title="${esc(PARTY[p] || p)}">${esc(p)}</span>` : '<span class="muted">—</span>';
  const whyCell = (r) => r.why ? `<a class="why-link" href="why.html?id=${esc(r.why)}" onclick="event.stopPropagation()">Why →</a>`
    : r.why_pending ? '<span class="pending" title="Research queued for the next update">Queued</span>' : "";

  // ---------- columns
  const COLS = [
    { key: "name", label: "Politician", render: (r) => `<div class="who"><b><a class="linkish" href="#" data-filter-name="${esc(r.name)}">${esc(r.name)}</a></b>${r.role ? `<small>${esc(r.role)}</small>` : ""}</div>` },
    { key: "title", label: "Title", render: (r) => esc(r.title === "Representative" ? "Rep." : r.title === "Resident Commissioner" ? "Res. Comm." : r.title) },
    { key: "party", label: "Party", render: (r) => partyBadge(r.party) },
    { key: "location", label: "From", render: (r) => esc(r.location || r.state || "—") },
    { key: "ticker", label: "Ticker", render: (r) => `<div class="tk"><b><a class="linkish" href="#" data-filter-q="${esc(r.ticker)}">${esc(r.ticker)}</a></b><small title="${esc(r.asset)}">${esc(r.asset || "")}</small></div>` },
    { key: "type", label: "Type", render: (r) => typeLabel(r.type) },
    { key: "trade_date", label: "Traded", render: (r) => fmtDate(r.trade_date) },
    { key: "filed", label: "Filed", render: (r) => fmtDate(r.filed) },
    { key: "est_price", label: "Price", num: true, render: (r) => r.est_price == null ? '<span class="muted">—</span>' : money(r.est_price) + '<span class="est">est</span>' },
    { key: "est_shares", label: "Shares", num: true, render: (r) => r.est_shares == null ? '<span class="muted">—</span>' : r.shares ? `<span title="Share count stated in the filing">${r.shares.toLocaleString()}</span>` : "~" + r.est_shares.toLocaleString() + '<span class="est">est</span>' },
    { key: "amount_mid", label: "Amount", num: true, render: (r) => `<span title="${esc(r.amount)}">${shortAmt(r)}</span>` },
    { key: "perf", label: "Since trade", num: true, render: (r) => pct(r.perf) },
    { key: "why", label: "Why", render: whyCell },
  ];

  // ---------- filters
  const F = {
    q: $("#q"), chamber: $("#f-chamber"), party: $("#f-party"), type: $("#f-type"), state: $("#f-state"),
    owner: $("#f-owner"), days: $("#f-days"), min: $("#f-min"), why: $("#f-why"),
  };
  const FILTER_LABELS = { chamber: "Chamber", party: "Party", type: "Type", state: "State", owner: "Owner", days: "Traded", min: "Min", why: "Explained", q: "Search", name: "Politician" };
  let nameFilter = "";

  function readHash() {
    const p = new URLSearchParams(location.hash.slice(1));
    for (const [k, el] of Object.entries(F)) {
      if (k === "why") el.checked = p.get("why") === "1";
      else el.value = p.get(k) || "";
    }
    nameFilter = p.get("name") || "";
    const s = p.get("sort");
    if (s) { const [key, dir] = s.split(":"); state.sort = { key, dir: dir === "asc" ? "asc" : "desc" }; }
  }
  function writeHash() {
    const p = new URLSearchParams();
    for (const [k, el] of Object.entries(F)) {
      if (k === "why") { if (el.checked) p.set("why", "1"); }
      else if (el.value) p.set(k, el.value);
    }
    if (nameFilter) p.set("name", nameFilter);
    if (!(state.sort.key === "filed" && state.sort.dir === "desc")) p.set("sort", `${state.sort.key}:${state.sort.dir}`);
    const h = p.toString();
    history.replaceState(null, "", h ? "#" + h : location.pathname + location.search);
  }

  function apply() {
    const q = F.q.value.trim().toLowerCase();
    const days = +F.days.value || 0;
    const since = days ? new Date(Date.now() - days * 864e5).toISOString().slice(0, 10) : "";
    const min = +F.min.value || 0;
    state.view = state.all.filter((r) => {
      if (nameFilter && r.name !== nameFilter) return false;
      if (q && !(r._search.includes(q))) return false;
      if (F.chamber.value && r.chamber !== F.chamber.value) return false;
      if (F.party.value && r.party !== F.party.value) return false;
      if (F.type.value && kind(r.type) !== F.type.value) return false;
      if (F.state.value && r.state !== F.state.value) return false;
      if (F.owner.value && r.owner !== F.owner.value) return false;
      if (since && (r.trade_date || "") < since) return false;
      if (min && (r.amount_low || 0) < min) return false;
      if (F.why.checked && !r.why) return false;
      return true;
    });
    sortView();
    state.page = 1;
    for (const [k, el] of Object.entries(F)) {
      if (k === "why") $("#f-why-wrap").classList.toggle("on", el.checked);
      else if (el.tagName === "SELECT") el.classList.toggle("on", !!el.value);
    }
    $("#sort-mobile").value = `${state.sort.key}:${state.sort.dir}`;
    const nOn = Object.entries(F).filter(([k, el]) => k !== "q" && (k === "why" ? el.checked : el.value)).length;
    $("#ftoggle").textContent = nOn ? `Filters · ${nOn}` : "Filters";
    writeHash();
    render();
  }

  function sortView() {
    const { key, dir } = state.sort;
    const m = dir === "asc" ? 1 : -1;
    const val = (r) => key === "why" ? (r.why ? 2 : r.why_pending ? 1 : 0) : r[key];
    state.view.sort((a, b) => {
      const x = val(a), y = val(b);
      const xn = x == null || x === "", yn = y == null || y === "";
      if (xn && yn) return 0;
      if (xn) return 1;           // blanks always last
      if (yn) return -1;
      if (x < y) return -m;
      if (x > y) return m;
      return (b.filed || "").localeCompare(a.filed || "");
    });
  }

  // ---------- render
  function renderHead() {
    $("#head").innerHTML = COLS.map((c) => {
      const on = state.sort.key === c.key;
      const arr = on ? (state.sort.dir === "asc" ? "↑" : "↓") : "";
      return `<th data-key="${c.key}" class="${c.num ? "num" : ""}" aria-sort="${on ? (state.sort.dir === "asc" ? "ascending" : "descending") : "none"}">${c.label}<span class="arr">${arr}</span></th>`;
    }).join("");
  }

  function render() {
    renderHead();
    const v = state.view;
    const pages = Math.max(1, Math.ceil(v.length / PAGE));
    state.page = Math.min(state.page, pages);
    const slice = v.slice((state.page - 1) * PAGE, state.page * PAGE);
    $("#rows").innerHTML = slice.map((r) => `<tr data-id="${esc(r.id)}">${COLS.map((c) => `<td class="${c.num ? "num" : ""}">${c.render(r)}</td>`).join("")}</tr>`).join("");
    $("#cards").innerHTML = slice.map(card).join("") || '<div class="empty">No trades match these filters.</div>';
    $("#empty").hidden = v.length > 0;
    $("#count").textContent = `${v.length.toLocaleString()} of ${state.all.length.toLocaleString()} trades`;
    renderActive();
    renderKpis();
    $("#pager").innerHTML = pages <= 1 ? "" :
      `<button class="btn" data-page="${state.page - 1}" ${state.page === 1 ? "disabled" : ""}>‹ Prev</button>
       <span class="tnum">Page ${state.page} of ${pages}</span>
       <button class="btn" data-page="${state.page + 1}" ${state.page === pages ? "disabled" : ""}>Next ›</button>`;
  }

  function card(r) {
    return `<div class="card" data-id="${esc(r.id)}">
      <div class="row1"><div class="who"><b>${esc(r.name)}</b><small>${esc(r.title)} · ${esc(r.location || r.state || "")}</small></div>${partyBadge(r.party)}</div>
      <div class="row2"><span><b>${esc(r.ticker)}</b> ${typeLabel(r.type)}</span><span>${shortAmt(r)}</span></div>
      <div class="row3"><span>Traded <b>${fmtDate(r.trade_date)}</b></span><span>Since <b>${pct(r.perf)}</b></span>
      ${r.est_price != null ? `<span>${r.shares ? "" : "~"}${(r.est_shares || 0).toLocaleString()} sh @ ${money(r.est_price)}</span>` : ""}${whyCell(r)}</div></div>`;
  }

  function renderActive() {
    const chips = [];
    for (const [k, el] of Object.entries(F)) {
      if (k === "why" ? el.checked : el.value) {
        const txt = k === "why" ? "yes" : el.tagName === "SELECT" ? el.options[el.selectedIndex].text : el.value;
        chips.push(`<span class="af">${FILTER_LABELS[k]}: ${esc(txt)}<button data-clear="${k}" aria-label="Clear">×</button></span>`);
      }
    }
    if (nameFilter) chips.push(`<span class="af">${esc(nameFilter)}<button data-clear="name" aria-label="Clear">×</button></span>`);
    $("#active").innerHTML = chips.join("");
  }

  function renderKpis() {
    const v = state.view;
    const buys = v.filter((r) => kind(r.type) === "buy").length;
    const sells = v.filter((r) => kind(r.type) === "sell").length;
    const people = new Set(v.map((r) => r.name)).size;
    const vol = v.reduce((s, r) => s + (r.amount_mid || 0), 0);
    const tk = {};
    v.forEach((r) => { tk[r.ticker] = (tk[r.ticker] || 0) + 1; });
    const top = Object.entries(tk).sort((a, b) => b[1] - a[1])[0];
    const latest = v.reduce((m, r) => (r.filed || "") > m ? r.filed : m, "");
    $("#kpis").innerHTML = [
      ["Trades", v.length.toLocaleString(), latest ? `Latest filing ${fmtDate(latest)}` : ""],
      ["Members", people.toLocaleString(), "with disclosed trades"],
      ["Buys / Sells", `${buys.toLocaleString()} / ${sells.toLocaleString()}`, v.length ? `${Math.round(buys / v.length * 100)}% buys` : ""],
      ["Est. volume", compact(vol), "sum of range midpoints"],
      ["Most traded", top ? top[0] : "—", top ? `${top[1]} trades` : ""],
    ].map(([l, val, s]) => `<div class="kpi"><div class="label">${l}</div><div class="value tnum">${esc(val)}</div><div class="sub">${esc(s)}</div></div>`).join("");
  }

  // ---------- drawer
  function openDrawer(r) {
    const mem = (state.data.members || {})[r.name] || {};
    const comms = mem.committees || [];
    const others = state.all.filter((x) => x.name === r.name && x.ticker === r.ticker && x.id !== r.id);
    $("#drawer").innerHTML = `
      <button class="btn close" id="close">Close</button>
      <div class="muted">${esc(r.title)} · ${esc(PARTY[r.party] || "Party unknown")} · ${esc(r.location || r.state || "")}</div>
      <h2>${esc(r.name)}</h2>
      ${r.role ? `<div class="muted">${esc(r.role)}</div>` : ""}
      <dl class="dl">
        <dt>Asset</dt><dd><b>${esc(r.ticker)}</b> · ${esc(r.asset || "")}</dd>
        <dt>Transaction</dt><dd>${typeLabel(r.type)}</dd>
        <dt>Owner</dt><dd>${esc(r.owner)}</dd>
        <dt>Trade date</dt><dd>${fmtDate(r.trade_date)}</dd>
        <dt>Filed</dt><dd>${fmtDate(r.filed)}${r.trade_date && r.filed ? ` <span class="muted">(${Math.round((new Date(r.filed) - new Date(r.trade_date)) / 864e5)} days later)</span>` : ""}</dd>
        <dt>Amount</dt><dd>${esc(r.amount)}</dd>
        <dt>Price (est.)</dt><dd>${r.est_price != null ? money(r.est_price) + " <span class='muted'>trade-date close</span>" : "—"}</dd>
        <dt>Shares</dt><dd>${r.shares ? r.shares.toLocaleString() + " <span class='muted'>stated in filing</span>" : r.est_shares != null ? "~" + r.est_shares.toLocaleString() + " <span class='muted'>est. midpoint ÷ price</span>" : "—"}</dd>
        <dt>Latest price</dt><dd>${r.last_price != null ? money(r.last_price) + (r.last_date ? ` <span class="muted">${fmtDate(r.last_date)}</span>` : "") : "—"}</dd>
        <dt>Since trade</dt><dd>${pct(r.perf)}</dd>
        <dt>Filing</dt><dd>${r.url ? `<a href="${esc(r.url)}" target="_blank" rel="noopener">Original disclosure ↗</a>` : "—"}</dd>
      </dl>
      ${r.why ? `<div class="callout"><b>Why this trade?</b><br><a href="why.html?id=${esc(r.why)}">Read the research note →</a></div>`
        : r.why_pending ? `<div class="callout muted">A research note for this trade is queued for the next update.</div>` : ""}
      ${comms.length ? `<h3>Committees</h3><ul>${comms.map((c) => `<li>${esc(c)}</li>`).join("")}</ul>` : ""}
      ${others.length ? `<h3>Other ${esc(r.ticker)} trades by this member</h3><ul>${others.slice(0, 12).map((o) => `<li>${fmtDate(o.trade_date)} · ${typeLabel(o.type)} · ${esc(o.amount)}</li>`).join("")}</ul>` : ""}
      <p class="note">Ranges come from the filing. Estimated price and shares are derived, not disclosed.</p>`;
    $("#drawer").classList.add("open");
    $("#drawer").setAttribute("aria-hidden", "false");
    $("#scrim").classList.add("open");
    $("#close").onclick = closeDrawer;
  }
  function closeDrawer() {
    $("#drawer").classList.remove("open");
    $("#drawer").setAttribute("aria-hidden", "true");
    $("#scrim").classList.remove("open");
  }

  // ---------- CSV
  function csv() {
    const cols = ["name", "title", "party", "location", "chamber", "ticker", "asset", "type", "owner", "trade_date", "filed", "amount", "est_price", "est_shares", "last_price", "perf", "url"];
    const q = (s) => { s = s == null ? "" : String(s); return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s; };
    const lines = [cols.join(",")].concat(state.view.map((r) => cols.map((c) => q(c === "perf" && r.perf != null ? (r.perf * 100).toFixed(2) + "%" : r[c])).join(",")));
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([lines.join("\n")], { type: "text/csv" }));
    a.download = `congress-trades-${new Date().toISOString().slice(0, 10)}.csv`;
    a.click();
  }

  // ---------- events
  function wire() {
    let t;
    F.q.addEventListener("input", () => { clearTimeout(t); t = setTimeout(apply, 150); });
    for (const k of ["chamber", "party", "type", "state", "owner", "days", "min", "why"]) F[k].addEventListener("change", apply);
    $("#reset").onclick = () => { for (const [k, el] of Object.entries(F)) k === "why" ? (el.checked = false) : (el.value = ""); nameFilter = ""; state.sort = { key: "filed", dir: "desc" }; apply(); };
    $("#csv").onclick = csv;
    $("#ftoggle").onclick = () => $("#filters").classList.toggle("expanded");
    $("#sort-mobile").onchange = (e) => { const [key, dir] = e.target.value.split(":"); state.sort = { key, dir }; sortView(); writeHash(); render(); };
    $("#head").onclick = (e) => {
      const th = e.target.closest("th"); if (!th) return;
      const key = th.dataset.key;
      const textual = ["name", "title", "party", "location", "ticker", "type"].includes(key);
      state.sort = state.sort.key === key ? { key, dir: state.sort.dir === "asc" ? "desc" : "asc" } : { key, dir: textual ? "asc" : "desc" };
      sortView(); writeHash(); render();
    };
    const rowClick = (e) => {
      const nf = e.target.closest("[data-filter-name]");
      if (nf) { e.preventDefault(); e.stopPropagation(); nameFilter = nf.dataset.filterName; apply(); return; }
      const qf = e.target.closest("[data-filter-q]");
      if (qf) { e.preventDefault(); e.stopPropagation(); F.q.value = qf.dataset.filterQ; apply(); return; }
      if (e.target.closest("a")) return;
      const el = e.target.closest("[data-id]"); if (!el) return;
      const r = state.all.find((x) => x.id === el.dataset.id); if (r) openDrawer(r);
    };
    $("#rows").onclick = rowClick;
    $("#cards").onclick = rowClick;
    $("#active").onclick = (e) => {
      const b = e.target.closest("[data-clear]"); if (!b) return;
      const k = b.dataset.clear;
      if (k === "name") nameFilter = ""; else if (k === "why") F.why.checked = false; else F[k].value = "";
      apply();
    };
    $("#pager").onclick = (e) => { const b = e.target.closest("[data-page]"); if (!b || b.disabled) return; state.page = +b.dataset.page; render(); window.scrollTo({ top: $("#filters").offsetTop - 8, behavior: "smooth" }); };
    $("#scrim").onclick = closeDrawer;
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeDrawer(); });
    window.addEventListener("hashchange", () => { readHash(); apply(); });
  }

  // ---------- keep fresh when reopened from the home screen
  const loadedAt = Date.now();
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible" && Date.now() - loadedAt > 10 * 60 * 1000) location.reload();
  });

  // ---------- boot
  fetch("data/trades.json", { cache: "no-cache" }).then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); }).then((d) => {
    state.data = d;
    state.all = (d.trades || []).map((r) => ({ ...r, _search: `${r.name} ${r.ticker} ${r.asset || ""}`.toLowerCase() }));
    const states = [...new Set(state.all.map((r) => r.state).filter(Boolean))].sort();
    F.state.insertAdjacentHTML("beforeend", states.map((s) => `<option>${esc(s)}</option>`).join(""));
    const gen = d.generated ? new Date(d.generated) : null;
    const st = d.status || {};
    const bad = Object.entries(st).filter(([, s]) => !s.ok).map(([k]) => k[0].toUpperCase() + k.slice(1));
    $("#meta").innerHTML = `<span class="dot ${bad.length ? "bad" : ""}"></span>Updated ${gen ? gen.toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : "—"}`
      + (bad.length ? `<br>${esc(bad.join(" & "))} source unavailable on last run; showing cached data` : "<br>Refreshes every 6 hours");
    if (d.sample) $("#banner").innerHTML = '<div class="banner">Sample data for layout testing — prices are synthetic.</div>';
    readHash();
    wire();
    apply();
  }).catch((e) => {
    $("#meta").textContent = "";
    $("#kpis").innerHTML = "";
    $("#banner").innerHTML = `<div class="banner">No data yet. The first nightly update hasn't finished (${esc(e.message)}).</div>`;
  });
})();

// Member portal front end. Static: talks only to /api on this origin (see docs/API.md).
// ?demo=1 runs against an in-browser fake backend, labelled DEMO DATA, for trying the
// portal before the Mac mini backend is up. Nothing in demo mode leaves the browser.
"use strict";

const $app = document.getElementById("app");
const $nav = document.getElementById("nav");

// ---- helpers ---------------------------------------------------------------------------

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function money(x) {
  if (x === null || x === undefined || isNaN(x)) return "";
  const s = Math.abs(x).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return (x < 0 ? "-$" : "$") + s;
}
function pct(x) { return x === null || x === undefined ? "" : (x * 100).toFixed(1) + "%"; }
function when(iso) { return iso ? esc(String(iso).replace("T", " ").slice(0, 16)) : ""; }
function statusTag(s) { return `<span class="status ${esc(s)}">${esc(String(s).replace("_", " "))}</span>`; }
function go(hash) { if (location.hash === hash) route(); else location.hash = hash; }

class ApiError extends Error {
  constructor(status, msg) { super(msg); this.status = status; }
}

// ---- real backend ----------------------------------------------------------------------

const RealAPI = {
  async call(method, path, body) {
    const opts = { method, headers: { "Accept": "application/json" }, credentials: "same-origin" };
    if (method !== "GET") opts.headers["X-MTC"] = "1";
    if (body !== undefined) { opts.headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(body); }
    let r;
    try { r = await fetch("/api" + path, opts); }
    catch (e) { throw new ApiError(0, "Can't reach the server. Check your connection."); }
    if (r.status === 204) return null;
    let data = null;
    const text = await r.text();
    try { data = text ? JSON.parse(text) : null; } catch (e) { data = null; }
    if (!r.ok) {
      if (data === null && r.status >= 500) throw new ApiError(r.status, "The members' backend isn't connected yet.");
      throw new ApiError(r.status, (data && data.error) || `Request failed (${r.status}).`);
    }
    return data;
  },
};

// ---- demo backend (browser only) -----------------------------------------------------------

const DemoAPI = (() => {
  const KEY = "mtc-portal-demo";
  const load = () => JSON.parse(localStorage.getItem(KEY) || "null") || seed();
  const save = db => localStorage.setItem(KEY, JSON.stringify(db));
  function seed() {
    const now = new Date().toISOString().slice(0, 19);
    const daily = [];
    let eq = 0, peak = 0, seedv = 7;
    const rnd = () => (seedv = (seedv * 16807) % 2147483647) / 2147483647 - 0.5;
    for (let i = 0; i < 30; i++) {
      const d = new Date(Date.UTC(2026, 10, 2) + i * 86400000);
      if (d.getUTCDay() === 0 || d.getUTCDay() === 6) continue;
      const p = Math.round(rnd() * 900 * 100) / 100;
      eq += p; peak = Math.max(peak, eq);
      daily.push({ session: d.toISOString().slice(0, 10), equity: +eq.toFixed(2), day_pnl: p, drawdown: +(peak - eq).toFixed(2),
                   names: Math.min(150, 20 + i * 6), long_dollars: Math.min(80000, 10000 + i * 3000), hedge_dollars: -Math.min(64000, 8000 + i * 2400), fills_today: 3 });
    }
    const db = {
      user: null,
      users: [{ id: "u_demo", name: "Demo Member", email: "demo@example.edu", role: "founder", school: "UIUC", joined: now, password: "demo-password" }],
      strategies: [{
        id: "s_1", name: "example-drift", title: "Example: post-earnings drift", owner: { id: "u_demo", name: "Demo Member" },
        status: "changes_requested", hypothesis: "Example text.", data: "Example text.",
        test_plan: { metric: "net Sharpe", threshold: "deflated Sharpe >= 0.95", in_sample: "2014-2020", out_of_sample: "2021-2026", trials: 1 },
        repo_url: "https://github.com/example/strategy", commit: "0".repeat(40), entry: "strategies.example:Example",
        params_toml: "hold_days = 60\n", created: now, updated: now,
        reviews: [{ by: "Demo Member", at: now, decision: "changes_requested", note: "Example review note." }],
        backtest: null, paper: null,
      }],
      firm: { start: "2026-11-02", status: "OK", dry_run: true, daily, positions: { EXAMPLE: 10, IWM: -6 }, queued: [] },
    };
    save(db);
    return db;
  }
  const need = db => { if (!db.user) throw new ApiError(401, "Log in first."); return db.users.find(u => u.id === db.user); };
  const pub = u => ({ id: u.id, name: u.name, email: u.email, role: u.role, school: u.school, joined: u.joined });
  return {
    async call(method, path, body) {
      await new Promise(r => setTimeout(r, 120));
      const db = load();
      const m = path.match(/^\/strategies\/([^/]+)(\/review|\/paper)?$/);
      if (path === "/health") return { ok: true, version: "demo" };
      if (path === "/auth/login") {
        const u = db.users.find(u => u.email.toLowerCase() === String(body.email).toLowerCase() && u.password === body.password);
        if (!u) throw new ApiError(401, "Wrong email or password. (Demo login: demo@example.edu / demo-password)");
        db.user = u.id; save(db); return pub(u);
      }
      if (path === "/auth/signup") {
        if (body.invite_code !== "DEMO") throw new ApiError(400, "That invite code isn't valid. (Demo code: DEMO)");
        if ((body.password || "").length < 12) throw new ApiError(400, "Use a password of at least 12 characters.");
        if (db.users.some(u => u.email.toLowerCase() === String(body.email).toLowerCase())) throw new ApiError(400, "That email already has an account.");
        const u = { id: "u_" + Date.now(), name: body.name, email: body.email, role: "member", school: "", joined: new Date().toISOString().slice(0, 19), password: body.password };
        db.users.push(u); db.user = u.id; save(db); return pub(u);
      }
      if (path === "/auth/logout") { db.user = null; save(db); return null; }
      const me = need(db);
      if (path === "/me") return pub(me);
      if (path === "/firm/paper") return db.firm;
      if (path === "/strategies" && method === "GET")
        return { strategies: db.strategies.filter(s => me.role === "founder" || s.owner.id === me.id) };
      if (path === "/strategies" && method === "POST") {
        const now = new Date().toISOString().slice(0, 19);
        const s = { ...body, id: "s_" + Date.now(), owner: { id: me.id, name: me.name }, status: "submitted", created: now, updated: now, reviews: [], backtest: null, paper: null };
        db.strategies.unshift(s); save(db); return s;
      }
      if (m) {
        const s = db.strategies.find(x => x.id === m[1] && (me.role === "founder" || x.owner.id === me.id));
        if (!s) throw new ApiError(404, "No such strategy.");
        if (!m[2] && method === "GET") return s;
        if (!m[2] && method === "PUT") {
          if (!["submitted", "changes_requested"].includes(s.status)) throw new ApiError(409, "This strategy can't be edited at its current stage.");
          Object.assign(s, body, { status: "submitted", updated: new Date().toISOString().slice(0, 19) }); save(db); return s;
        }
        if (m[2] === "/review") {
          if (me.role !== "founder") throw new ApiError(403, "Only founders can review.");
          s.reviews.push({ by: me.name, at: new Date().toISOString().slice(0, 19), decision: body.decision, note: body.note });
          s.status = body.decision; save(db); return s;
        }
        if (m[2] === "/paper") { if (!s.paper) throw new ApiError(404, "This strategy isn't on paper."); return s.paper; }
      }
      throw new ApiError(404, "Not found.");
    },
  };
})();

const DEMO = new URLSearchParams(location.search).get("demo") === "1";
const API = DEMO ? DemoAPI : RealAPI;
if (DEMO) document.getElementById("demo").hidden = false;
const api = {
  get: p => API.call("GET", p),
  post: (p, b) => API.call("POST", p, b ?? {}),
  put: (p, b) => API.call("PUT", p, b),
};

// ---- session -------------------------------------------------------------------------------

let me = null;

// Outside demo mode there is no login form here: the password page in front of the site
// (middleware.js) records the member's email and vouches for it to the backend.
let gateEmail = "", notLinkedMsg = "";

function renderNav() {
  if (!me) {
    $nav.innerHTML = DEMO ? `<a href="#/login">Log in</a><a href="#/signup">Sign up</a>`
      : (gateEmail ? `<span class="small who">${esc(gateEmail)}</span>` : "") + `<a href="/__gate/logout">Sign out</a>`;
    return;
  }
  $nav.innerHTML = `<a href="#/">Strategies</a><a href="#/new">Submit</a><a href="#/firm">Firm paper book</a>` +
    `<span class="small who">${esc(me.name)}${me.role === "founder" ? " (founder)" : ""}</span>` +
    (DEMO ? `<a href="#/logout">Log out</a>` : `<a href="/__gate/logout">Sign out</a>`);
}

async function loadMe() {
  if (!DEMO && !gateEmail) {
    try { gateEmail = (await (await fetch("/__gate/me", { credentials: "same-origin" })).json()).email || ""; } catch (e) { gateEmail = ""; }
  }
  try { me = await api.get("/me"); }
  catch (e) { me = null; if (e.status !== 401) throw e; notLinkedMsg = e.message; }
  renderNav();
}

// ---- pages -----------------------------------------------------------------------------------

function formError(form, msg) {
  let p = form.querySelector(".err");
  if (!p) { p = document.createElement("p"); p.className = "err"; form.appendChild(p); }
  p.textContent = msg;
}

async function submitForm(form, fn) {
  const btn = form.querySelector("button[type=submit]");
  btn.disabled = true;
  try { await fn(); }
  catch (e) { formError(form, e.message); }
  finally { btn.disabled = false; }
}

// Real mode: signed in at the password page, but the backend didn't accept it.
function pageNotLinked(msg) {
  $app.innerHTML = `<div class="box narrow"><h1>Almost there</h1>
    <p>You're signed in${gateEmail ? ` as <b>${esc(gateEmail)}</b>` : ""}, but the members' backend didn't accept it${msg ? `: ${esc(msg)}` : "."}</p>
    <p class="small">The backend runs on the firm's Mac mini. If this keeps happening, tell a founder.
    <a href="/__gate/logout">Sign out</a> to use a different email, or <a href="?demo=1">try the portal with demo data</a>.</p></div>`;
}

function pageLogin(msg) {
  if (!DEMO) { pageNotLinked(msg); return; }
  $app.innerHTML = `<div class="box narrow"><h1>Log in</h1>
    <form id="f"><label for="email">Email</label><input id="email" type="email" autocomplete="username" required>
    <label for="pw">Password</label><input id="pw" type="password" autocomplete="current-password" required>
    <button type="submit">Log in</button></form>
    <p class="small">New member? <a href="#/signup">Sign up with your invite code</a>.</p></div>`;
  const f = document.getElementById("f");
  f.onsubmit = ev => { ev.preventDefault(); submitForm(f, async () => {
    me = await api.post("/auth/login", { email: f.elements["email"].value.trim(), password: f.elements["pw"].value });
    renderNav(); go("#/");
  }); };
}

function pageSignup() {
  $app.innerHTML = `<div class="box narrow"><h1>Sign up</h1>
    <p class="small">You need an invite code from a founder.</p>
    <form id="f"><label for="code">Invite code</label><input id="code" required autocomplete="off">
    <label for="name">Name</label><input id="name" required autocomplete="name">
    <label for="email">School email</label><input id="email" type="email" required autocomplete="email">
    <label for="pw">Password <span class="hint">(12 characters or more)</span></label><input id="pw" type="password" minlength="12" required autocomplete="new-password">
    <button type="submit">Create account</button></form></div>`;
  const f = document.getElementById("f");
  f.onsubmit = ev => { ev.preventDefault(); submitForm(f, async () => {
    me = await api.post("/auth/signup", { invite_code: f.elements["code"].value.trim(), name: f.elements["name"].value.trim(), email: f.elements["email"].value.trim(), password: f.elements["pw"].value });
    renderNav(); go("#/");
  }); };
}

async function pageList() {
  const { strategies } = await api.get("/strategies");
  const rows = strategies.map(s => `<tr><td><a href="#/s/${encodeURIComponent(s.id)}">${esc(s.title || s.name)}</a><br><span class="small muted">${esc(s.name)}</span></td>
    ${me.role === "founder" ? `<td>${esc(s.owner?.name)}</td>` : ""}<td>${statusTag(s.status)}</td><td>${when(s.updated)}</td></tr>`).join("");
  $app.innerHTML = `<h1>${me.role === "founder" ? "All strategies" : "Your strategies"}</h1>
    ${strategies.length ? `<table class="data"><tr><th>Strategy</th>${me.role === "founder" ? "<th>Member</th>" : ""}<th>Status</th><th>Updated</th></tr>${rows}</table>`
      : `<div class="box"><p>No strategies yet.</p><p><a href="#/new">Submit your first one</a>. Write the test plan before you look at any results: it's the rule here.</p></div>`}
    <p class="small">How a strategy moves: submitted, then in review, then backtest (a founder reruns it), then paper, then live.
    Every step after "submitted" is a founder's decision.</p>`;
}

function strategyForm(s) {
  const t = s?.test_plan || {};
  return `<form id="f">
  <div class="grid"><div><label for="title">Title</label><input id="title" required maxlength="120" value="${esc(s?.title)}"></div>
  <div><label for="name">Short name <span class="hint">(lowercase, digits, dashes)</span></label><input id="name" class="code" required pattern="[a-z0-9\\-]{3,40}" value="${esc(s?.name)}"></div></div>
  <label for="hyp">Hypothesis <span class="hint">(why it makes money, and who loses it to you)</span></label><textarea id="hyp" required maxlength="4000">${esc(s?.hypothesis)}</textarea>
  <label for="data">Data <span class="hint">(what, from when, and how you know it was available at the time)</span></label><textarea id="data" required maxlength="4000">${esc(s?.data)}</textarea>
  <h2>Pre-registered test plan</h2>
  <p class="small">Fixed before you see any result. Changing it later counts as a new trial.</p>
  <div class="grid"><div><label for="metric">Metric</label><input id="metric" required maxlength="200" value="${esc(t.metric || "net long-minus-benchmark Sharpe")}"></div>
  <div><label for="thr">Pass bar</label><input id="thr" required maxlength="200" value="${esc(t.threshold || "deflated Sharpe >= 0.95")}"></div>
  <div><label for="ins">In-sample period</label><input id="ins" required maxlength="40" value="${esc(t.in_sample)}" placeholder="2014-2020"></div>
  <div><label for="oos">Out-of-sample period</label><input id="oos" required maxlength="40" value="${esc(t.out_of_sample)}" placeholder="2021-2026"></div>
  <div><label for="trials">Variants tried so far</label><input id="trials" type="number" min="1" required value="${esc(t.trials || 1)}"></div></div>
  <h2>Code</h2>
  <p class="small">A git commit, not an upload. Nothing runs until a founder moves it to backtest, and then only in the sandboxed cluster.</p>
  <label for="repo">Repository URL</label><input id="repo" type="url" required pattern="https://.*" value="${esc(s?.repo_url)}" placeholder="https://github.com/you/repo">
  <div class="grid"><div><label for="commit">Commit <span class="hint">(40-character SHA)</span></label><input id="commit" class="code" required pattern="[0-9a-fA-F]{40}" value="${esc(s?.commit)}"></div>
  <div><label for="entry">Entry point</label><input id="entry" class="code" required pattern="[A-Za-z_][\\w.]*:[A-Za-z_]\\w*" value="${esc(s?.entry)}" placeholder="package.module:ClassName"></div></div>
  <label for="params">Parameters <span class="hint">(TOML, optional)</span></label><textarea id="params" class="code" maxlength="8000">${esc(s?.params_toml)}</textarea>
  <button type="submit">${s ? "Save and resubmit" : "Submit for review"}</button></form>`;
}

function readStrategyForm(f) {
  return {
    title: f.elements["title"].value.trim(), name: f.elements["name"].value.trim(), hypothesis: f.elements["hyp"].value.trim(), data: f.elements["data"].value.trim(),
    test_plan: { metric: f.elements["metric"].value.trim(), threshold: f.elements["thr"].value.trim(), in_sample: f.elements["ins"].value.trim(),
                 out_of_sample: f.elements["oos"].value.trim(), trials: parseInt(f.elements["trials"].value, 10) },
    repo_url: f.elements["repo"].value.trim(), commit: f.elements["commit"].value.trim().toLowerCase(), entry: f.elements["entry"].value.trim(),
    params_toml: f.elements["params"].value,
  };
}

function pageNew() {
  $app.innerHTML = `<h1>Submit a strategy</h1>${strategyForm(null)}`;
  const f = document.getElementById("f");
  f.onsubmit = ev => { ev.preventDefault(); submitForm(f, async () => {
    const s = await api.post("/strategies", readStrategyForm(f));
    go(`#/s/${encodeURIComponent(s.id)}`);
  }); };
}

async function pageEdit(id) {
  const s = await api.get(`/strategies/${encodeURIComponent(id)}`);
  $app.innerHTML = `<h1>Edit: ${esc(s.title)}</h1>${strategyForm(s)}`;
  const f = document.getElementById("f");
  f.onsubmit = ev => { ev.preventDefault(); submitForm(f, async () => {
    await api.put(`/strategies/${encodeURIComponent(id)}`, readStrategyForm(f));
    go(`#/s/${encodeURIComponent(id)}`);
  }); };
}

function equityChart(daily) {
  if (!daily || daily.length < 2) return `<p class="small muted">Not enough days for a chart yet.</p>`;
  const W = 900, H = 220, P = 8;
  const ys = daily.map(d => d.equity);
  let lo = Math.min(0, ...ys), hi = Math.max(0, ...ys);
  if (hi === lo) hi = lo + 1;
  const x = i => P + (i / (daily.length - 1)) * (W - P - 8);
  const y = v => 8 + (hi - v) / (hi - lo) * (H - 16);
  const pts = ys.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
  return `<svg class="chart" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="Paper equity, dollars, by session">
    <line x1="${P}" x2="${W - 8}" y1="${y(0)}" y2="${y(0)}" stroke="#999" stroke-dasharray="4 3"/>
    <polyline points="${pts}" fill="none" stroke="#000" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>
    <p class="small caption">Paper equity, ${esc(daily[0].session)} to ${esc(daily[daily.length - 1].session)}.
    High ${esc(money(Math.max(...ys)))}, low ${esc(money(Math.min(...ys)))}; dashed line is $0.</p>`;
}

function paperBlock(p) {
  const last = p.daily[p.daily.length - 1] || {};
  const rows = p.daily.slice(-15).reverse().map(d => `<tr><td class="nowrap">${esc(d.session)}</td><td class="num">${money(d.equity)}</td><td class="num">${money(d.day_pnl)}</td>
    <td class="num">${money(d.drawdown)}</td><td class="num">${esc(d.names)}</td><td class="num">${esc(d.fills_today)}</td></tr>`).join("");
  const pos = Object.entries(p.positions || {}).sort().map(([s, q]) => `${esc(s)} ${esc(q)}`).join(", ") || "none";
  const queued = (p.queued || []).map(([s, side, q]) => `${esc(side)} ${esc(q)} ${esc(s)}`).join(", ") || "none";
  return `${p.dry_run ? `<p class="err">Dry run on research prices: not a paper record.</p>` : ""}
    <p>Started ${esc(p.start)}. Status ${statusTag(p.status)}. Equity <b>${money(last.equity)}</b> after ${p.daily.length} sessions; drawdown ${money(last.drawdown)}.</p>
    ${equityChart(p.daily)}
    <table class="data"><tr><th>Session</th><th class="num">Equity</th><th class="num">Day</th><th class="num">Drawdown</th><th class="num">Names</th><th class="num">Fills</th></tr>${rows}</table>
    <p class="small"><b>Positions:</b> ${pos}<br><b>Orders for the next open:</b> ${queued}</p>`;
}

async function pageStrategy(id) {
  const s = await api.get(`/strategies/${encodeURIComponent(id)}`);
  const t = s.test_plan || {};
  const editable = s.owner?.id === me.id && ["submitted", "changes_requested"].includes(s.status);
  const reviews = (s.reviews || []).map(r => `<tr><td>${when(r.at)}</td><td>${esc(r.by)}</td><td>${statusTag(r.decision)}</td><td>${esc(r.note)}</td></tr>`).join("");
  const b = s.backtest;
  $app.innerHTML = `<h1>${esc(s.title)}</h1>
    <p>${statusTag(s.status)} <span class="small">${esc(s.name)} by ${esc(s.owner?.name)}, submitted ${when(s.created)}</span>
    ${editable ? ` <a href="#/s/${encodeURIComponent(s.id)}/edit">Edit</a>` : ""}</p>
    <h2>Hypothesis</h2><p>${esc(s.hypothesis)}</p>
    <h2>Data</h2><p>${esc(s.data)}</p>
    <h2>Test plan</h2><table class="data"><tr><th>Metric</th><td>${esc(t.metric)}</td></tr><tr><th>Pass bar</th><td>${esc(t.threshold)}</td></tr>
      <tr><th>In sample</th><td>${esc(t.in_sample)}</td></tr><tr><th>Out of sample</th><td>${esc(t.out_of_sample)}</td></tr><tr><th>Variants tried</th><td>${esc(t.trials)}</td></tr></table>
    <h2>Code</h2><p><a href="${esc(/^https:\/\//.test(s.repo_url) ? s.repo_url : "#")}" rel="noopener noreferrer" target="_blank">${esc(s.repo_url)}</a> at <code>${esc(s.commit)}</code>, entry <code>${esc(s.entry)}</code></p>
    ${s.params_toml ? `<pre>${esc(s.params_toml)}</pre>` : ""}
    <h2>Backtest</h2>${b ? `<table class="data"><tr><th>Period</th><td>${esc(b.start)} to ${esc(b.end)}</td></tr><tr><th>Net return / yr</th><td>${pct(b.net_ann_return)}</td></tr>
      <tr><th>Volatility</th><td>${pct(b.ann_vol)}</td></tr><tr><th>Sharpe</th><td>${esc(b.sharpe)}</td></tr><tr><th>Deflated Sharpe</th><td>${esc(b.deflated_sharpe)} (${esc(b.trials_counted)} trials)</td></tr>
      <tr><th>Max drawdown</th><td>${pct(b.max_drawdown)}</td></tr></table>${b.notes ? `<p>${esc(b.notes)}</p>` : ""}` : `<p class="muted">Not run yet. A founder runs it after review.</p>`}
    <h2>Paper</h2><div id="paper">${s.paper ? "Loading..." : `<p class="muted">Not on paper.</p>`}</div>
    <h2>Reviews</h2>${reviews ? `<table class="data"><tr><th>When</th><th>By</th><th>Decision</th><th>Note</th></tr>${reviews}</table>` : `<p class="muted">None yet.</p>`}
    ${me.role === "founder" ? `<div class="box"><h2>Review</h2><form id="rv"><label for="dec">Decision</label><select id="dec">
      ${["in_review", "changes_requested", "rejected", "backtest", "paper", "live"].map(d => `<option value="${d}">${d.replace("_", " ")}</option>`).join("")}</select>
      <label for="note">Note to the member</label><textarea id="note" maxlength="4000"></textarea>
      <p class="small">Moving to live records the decision only: the allocation itself is a reviewed edit to allocations.toml.</p>
      <button type="submit">Record review</button></form></div>` : ""}`;
  if (s.paper) {
    api.get(`/strategies/${encodeURIComponent(id)}/paper`).then(p => { document.getElementById("paper").innerHTML = paperBlock(p); })
      .catch(e => { document.getElementById("paper").innerHTML = `<p class="err">${esc(e.message)}</p>`; });
  }
  const rv = document.getElementById("rv");
  if (rv) rv.onsubmit = ev => { ev.preventDefault(); submitForm(rv, async () => {
    await api.post(`/strategies/${encodeURIComponent(id)}/review`, { decision: rv.elements["dec"].value, note: rv.elements["note"].value.trim() });
    route();
  }); };
}

async function pageFirm() {
  const p = await api.get("/firm/paper");
  $app.innerHTML = `<h1>Firm paper book: PEAD</h1>
    <p class="small">Long the largest positive earnings surprises, 150 names, 60-day hold, short IWM against it.
    Fills are simulated against each next day's real prices; no order goes to a broker.
    This is what a strategy's paper record looks like before anyone considers it for real money.</p>
    ${paperBlock(p)}`;
}

// ---- router ------------------------------------------------------------------------------------

async function route() {
  const h = location.hash || "#/";
  try {
    if (h === "#/logout") { await api.post("/auth/logout"); me = null; renderNav(); go("#/login"); return; }
    if (me === null && (!DEMO || !["#/login", "#/signup"].includes(h))) { await loadMe(); }
    if (!me) { DEMO && h === "#/signup" ? pageSignup() : pageLogin(notLinkedMsg); return; }
    let m;
    if (h === "#/" || h === "#/login" || h === "#/signup") await pageList();
    else if (h === "#/new") pageNew();
    else if (h === "#/firm") await pageFirm();
    else if ((m = h.match(/^#\/s\/([^/]+)\/edit$/))) await pageEdit(decodeURIComponent(m[1]));
    else if ((m = h.match(/^#\/s\/([^/]+)$/))) await pageStrategy(decodeURIComponent(m[1]));
    else $app.innerHTML = `<h1>Not found</h1><p><a href="#/">Back to your strategies</a>.</p>`;
  } catch (e) {
    if (e.status === 401) { me = null; renderNav(); pageLogin(e.message); return; }
    $app.innerHTML = `<div class="box"><p class="err">${esc(e.message)}</p>
      ${e.status === 0 || e.status >= 500 ? `<p class="small">The members' backend runs on the firm's Mac mini and may not be up yet.
      <a href="?demo=1">Try the portal with demo data</a>.</p>` : ""}</div>`;
  }
}

window.addEventListener("hashchange", route);
route();

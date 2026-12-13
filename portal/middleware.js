// Password gate for app.matthtc.com: every request needs a signed gate cookie, which you get by
// entering the portal password. Wrong passwords are limited to FAILS_PER_IP per visitor IP in a
// rolling 7 days, and GLOBAL_FAILS across everyone (so rotating IPs can't brute-force it).
// Failed tries are stored as empty markers in the private Blob store "matthtc-gate", keyed by a
// salted hash of the IP: no raw IPs are kept. Founders reset a lockout by deleting the markers
// (`vercel blob list` / `vercel blob del` with prefix fails/).
//
// The form also asks for an email. It isn't checked against any list (there is one shared
// password); it's only recorded, so founders can see who entered. Each successful entry is stored
// as logins/<time>-<rand>.json and each failed one carries its email in its fails/ marker.
//
// That email is also the member's identity in the portal: there is no second login. The cookie
// carries it, and every /api request is forwarded to the backend with three headers it checks:
//   X-MTC-Gate-Email  the email, lowercased
//   X-MTC-Gate-Time   unix seconds when Vercel sent it
//   X-MTC-Gate-Sig    base64url HMAC-SHA256 of "<email>\n<time>" keyed with GATE_BACKEND_SECRET
// Any copies of those headers sent by the browser are dropped first. See docs/API.md, "Sign-in".
//
// Secrets (Vercel env, never in git): GATE_PASSWORD_HASH (scrypt$N$r$p$salt$hash), GATE_SECRET
// (cookie signing key), GATE_BACKEND_SECRET (shared with the backend), BLOB_READ_WRITE_TOKEN (added by the Blob store link).
import crypto from "node:crypto";
import { put, list } from "@vercel/blob";
import { ipAddress, next } from "@vercel/functions";

export const config = { runtime: "nodejs", matcher: "/:path*" };

const FAILS_PER_IP = 3;
const GLOBAL_FAILS = 50;
const WINDOW_MS = 7 * 24 * 3600 * 1000;
const COOKIE = "mtc_gate";
const COOKIE_DAYS = 30;
const EMAIL_RE = /^[^\s@<>"]+@[^\s@<>"]+\.[^\s@<>"]+$/;
const OPEN = new Set(["/app.css", "/favicon.png", "/favicon.ico", "/robots.txt"]);

function sign(exp, email) {
  return crypto.createHmac("sha256", process.env.GATE_SECRET).update(`gate2:${exp}:${email}`).digest("base64url");
}

// Returns the signed-in email, or null. Cookie: <expiry ms>.<email base64url>.<signature>
function cookieEmail(req) {
  const m = (req.headers.get("cookie") || "").match(/(?:^|;\s*)mtc_gate=(\d+)\.([A-Za-z0-9_-]+)\.([A-Za-z0-9_-]+)/);
  if (!m || !(Number(m[1]) > Date.now())) return null;
  const email = Buffer.from(m[2], "base64url").toString("utf8");
  const a = Buffer.from(sign(m[1], email)), b = Buffer.from(m[3]);
  return a.length === b.length && crypto.timingSafeEqual(a, b) && EMAIL_RE.test(email) ? email : null;
}

function json(obj, status = 200, extra = {}) {
  return new Response(JSON.stringify(obj), { status, headers: { "Content-Type": "application/json", "Cache-Control": "no-store", ...extra } });
}

// Forward an /api request with the signed identity headers, and without our own cookie.
function forwardApi(req, email) {
  const h = new Headers(req.headers);
  for (const k of ["x-mtc-gate-email", "x-mtc-gate-time", "x-mtc-gate-sig"]) h.delete(k);
  const rest = (h.get("cookie") || "").split(/;\s*/).filter(c => c && !c.startsWith(`${COOKIE}=`)).join("; ");
  rest ? h.set("cookie", rest) : h.delete("cookie");
  const t = String(Math.floor(Date.now() / 1000));
  h.set("x-mtc-gate-email", email);
  h.set("x-mtc-gate-time", t);
  h.set("x-mtc-gate-sig", crypto.createHmac("sha256", process.env.GATE_BACKEND_SECRET).update(`${email}\n${t}`).digest("base64url"));
  return next({ request: { headers: h } });
}

function checkPassword(pw) {
  const [alg, N, r, p, salt, hash] = String(process.env.GATE_PASSWORD_HASH || "").split("$");
  if (alg !== "scrypt" || !hash) return false;                  // misconfigured: fail closed
  const want = Buffer.from(hash, "base64");
  const got = crypto.scryptSync(String(pw).normalize("NFC"), Buffer.from(salt, "base64"), want.length,
                                { N: Number(N), r: Number(r), p: Number(p), maxmem: 64 * 1024 * 1024 });
  return crypto.timingSafeEqual(got, want);
}

function ipKey(req) {
  const ip = ipAddress(req) || req.headers.get("x-real-ip") || "unknown";
  return crypto.createHmac("sha256", process.env.GATE_SECRET).update(`ip:${ip}`).digest("hex").slice(0, 32);
}

async function recentFails(prefix) {
  const since = Date.now() - WINDOW_MS;
  const times = [];
  let cursor;
  do {
    const r = await list({ prefix, cursor, limit: 1000 });
    for (const b of r.blobs) {
      const t = new Date(b.uploadedAt).getTime();
      if (t >= since) times.push(t);
    }
    cursor = r.hasMore ? r.cursor : undefined;
  } while (cursor && times.length <= GLOBAL_FAILS);
  return times.sort((x, y) => x - y);
}

function esc(s) {
  return String(s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function page(message, status = 200, locked = false, email = "") {
  const body = `<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex">
<title>Members | Matthiessen Trading Company</title><link rel="icon" href="/favicon.png"><link rel="stylesheet" href="/app.css"></head>
<body><table class="top" width="100%"><tr><td><a href="https://matthtc.com/" class="brand"><img src="/favicon.png" width="28" height="28" alt=""> Matthiessen Trading Company</a> <span class="small">members</span></td></tr></table><hr>
<div class="box narrow"><h1>Members only</h1>
${message ? `<p class="${locked ? "err" : "err"}">${esc(message)}</p>` : `<p>Enter your email and the portal password to continue.</p>`}
${locked ? "" : `<form method="post" action="/__gate"><label for="em">Email</label>
<input id="em" name="email" type="email" autocomplete="email" maxlength="254" required value="${esc(email)}"${email ? "" : " autofocus"}>
<label for="pw">Password</label>
<input id="pw" name="password" type="password" autocomplete="current-password" required${email ? " autofocus" : ""}>
<button type="submit">Enter</button></form>
<p class="small">You get ${FAILS_PER_IP} wrong tries a week.</p>`}</div>
<hr><p class="small"><a href="https://matthtc.com/">matthtc.com</a></p></body></html>`;
  return new Response(body, { status, headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" } });
}

function lockedMessage(times, perIp) {
  const until = new Date(times[0] + WINDOW_MS);
  const when = until.toUTCString().replace(" GMT", " UTC");
  return perIp ? `Too many wrong tries from your network. Try again after ${when}.`
               : `The portal is locked after too many wrong tries. Try again after ${when}, or ask a founder.`;
}

export default async function middleware(req) {
  const url = new URL(req.url);
  if (OPEN.has(url.pathname)) return;                       // the gate page's own assets
  const who = cookieEmail(req);
  if (url.pathname === "/__gate/logout") {
    return new Response(null, { status: 303, headers: { "Location": "/", "Cache-Control": "no-store",
      "Set-Cookie": `${COOKIE}=; Path=/; Max-Age=0; HttpOnly; Secure; SameSite=Lax` } });
  }
  if (who) {
    if (url.pathname === "/__gate/me") return json({ email: who });
    if (url.pathname.startsWith("/api/")) {
      if (!process.env.GATE_BACKEND_SECRET) return json({ error: "Portal sign-in isn't configured." }, 503);
      return forwardApi(req, who);
    }
    return;                                                 // continue to the site
  }

  if (url.pathname !== "/__gate" || req.method !== "POST") {
    if (url.pathname.startsWith("/api/")) {
      return new Response(JSON.stringify({ error: "Enter the portal password first." }),
                          { status: 401, headers: { "Content-Type": "application/json", "Cache-Control": "no-store" } });
    }
    return page("", 401);
  }

  try {
    const key = ipKey(req);
    const mine = await recentFails(`fails/${key}/`);
    if (mine.length >= FAILS_PER_IP) return page(lockedMessage(mine, true), 429, true);
    const all = await recentFails("fails/");
    if (all.length >= GLOBAL_FAILS) return page(lockedMessage(all, false), 429, true);

    const form = await req.formData();
    const pw = String(form.get("password") || "");
    const email = String(form.get("email") || "").trim().toLowerCase();
    if (!EMAIL_RE.test(email) || email.length > 254) return page("Enter a valid email address.", 400, false, email);
    const now = Date.now();
    const record = JSON.stringify({ email, at: new Date(now).toISOString(), ip: key,
                                    ua: (req.headers.get("user-agent") || "").slice(0, 200) });
    const id = `${now}-${crypto.randomBytes(6).toString("hex")}`;
    if (pw.length > 0 && pw.length <= 200 && checkPassword(pw)) {
      await put(`logins/${id}.json`, record, { access: "private", addRandomSuffix: false, contentType: "application/json" });
      console.log("gate login", email);
      const exp = String(Date.now() + COOKIE_DAYS * 86400 * 1000);
      const value = `${exp}.${Buffer.from(email).toString("base64url")}.${sign(exp, email)}`;
      return new Response(null, { status: 303, headers: {
        "Location": "/", "Cache-Control": "no-store",
        "Set-Cookie": `${COOKIE}=${value}; Path=/; Max-Age=${COOKIE_DAYS * 86400}; HttpOnly; Secure; SameSite=Lax`,
      } });
    }
    await put(`fails/${key}/${id}.json`, record, {
      access: "private", addRandomSuffix: false, contentType: "application/json" });
    console.log("gate wrong password", email);
    const left = FAILS_PER_IP - mine.length - 1;
    if (left <= 0) return page(lockedMessage([Date.now(), ...mine], true), 429, true);
    return page(`Wrong password. ${left} ${left === 1 ? "try" : "tries"} left this week.`, 401, false, email);
  } catch (e) {
    console.error("gate error", e);
    return page("The password check is unavailable right now. Try again later.", 503, true);  // fail closed
  }
}

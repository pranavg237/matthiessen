// Show who entered app.matthtc.com: node tools/logins.mjs [days]   (default 30)
// Needs the Blob token: run `vercel env pull .env.local --environment production` in portal/ first.
import fs from "node:fs";
import { list } from "@vercel/blob";

if (!process.env.BLOB_READ_WRITE_TOKEN && fs.existsSync(".env.local")) {
  const m = fs.readFileSync(".env.local", "utf8").match(/^BLOB_READ_WRITE_TOKEN="?([^"\n]+)"?/m);
  if (m) process.env.BLOB_READ_WRITE_TOKEN = m[1];
}
const since = Date.now() - Number(process.argv[2] || 30) * 86400e3;
const token = process.env.BLOB_READ_WRITE_TOKEN;

async function rows(prefix, ok) {
  const out = [];
  let cursor;
  do {
    const r = await list({ prefix, cursor, limit: 1000 });
    for (const b of r.blobs) {
      if (new Date(b.uploadedAt).getTime() < since) continue;
      const res = await fetch(b.url, { headers: { authorization: `Bearer ${token}` } });
      let rec = {};
      try { rec = await res.json(); } catch {}
      out.push({ at: rec.at || new Date(b.uploadedAt).toISOString(), email: rec.email || "(none)", ok, ip: rec.ip || "" });
    }
    cursor = r.hasMore ? r.cursor : undefined;
  } while (cursor);
  return out;
}

const all = [...await rows("logins/", true), ...await rows("fails/", false)].sort((a, b) => a.at.localeCompare(b.at));
for (const r of all) console.log(`${r.at.slice(0, 19).replace("T", " ")} UTC  ${r.ok ? "entered     " : "WRONG PASSWD"}  ${r.email}  (visitor ${r.ip.slice(0, 8)})`);
console.log(`${all.filter(r => r.ok).length} entries, ${all.filter(r => !r.ok).length} wrong tries in the last ${process.argv[2] || 30} days`);

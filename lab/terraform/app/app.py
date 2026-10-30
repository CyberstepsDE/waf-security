# Cyber Security Demo Web: the lab's deliberately weak app. Python stdlib only, so it runs on
# a stock python image with no build step.
#
# It is vulnerable ON PURPOSE, and only in ways that can't hurt anything:
#   /search?q=   reflected XSS (echoes your input unescaped)
#   /user?id=    SQL injection against an in-memory SQLite DB of fake users
#   /file?name=  path traversal (reads any file in this throwaway container)
# There is no real command execution. All data is fake.
#
# The home page is an attack console: fire each attack from the browser and see who answered,
# the app (exploited) or the WAF (403), plus the KQL to find that request in the logs.

import html
import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

TEAM = os.environ.get("TEAM", "lab")
DOCS = "/tmp/docs"
GUIDE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "guide.html")

os.makedirs(DOCS, exist_ok=True)
with open(os.path.join(DOCS, "welcome.txt"), "w") as f:
    f.write("Welcome to Cyber Security Demo Web! Opening hours are 9-17.\n")

db = sqlite3.connect(":memory:", check_same_thread=False)
db.executescript("""
CREATE TABLE users (id TEXT, name TEXT, email TEXT, card TEXT);
INSERT INTO users VALUES ('1','Alice Admin','alice@demoweb.test','4111-xxxx-xxxx-1111');
INSERT INTO users VALUES ('2','Bob Buyer','bob@demoweb.test','5500-xxxx-xxxx-0004');
INSERT INTO users VALUES ('3','Carol Customer','carol@demoweb.test','3400-xxxx-xxxx-0009');
INSERT INTO users VALUES ('4','Dave Developer','dave@demoweb.test','6011-xxxx-xxxx-0004');
""")

BASE_CSS = """
:root{--bg:#0f1117;--card:#181b24;--card2:#20242f;--fg:#e8eaf0;--muted:#8d93a5;--line:#2c3140;
--accent:#7c5cff;--ok:#2fd18b;--bad:#ff5d6c;--warn:#ffb547;--mono:ui-monospace,SFMono-Regular,Menlo,monospace}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.55 system-ui,-apple-system,Segoe UI,sans-serif}
a{color:#a996ff}
.wrap{max-width:1100px;margin:0 auto;padding:20px 16px 60px}
code,pre{font-family:var(--mono);font-size:.86em}
pre{background:#0a0c11;border:1px solid var(--line);border-radius:8px;padding:10px;overflow-x:auto;
    white-space:pre-wrap;word-break:break-all;margin:.4rem 0}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px 18px;margin:14px 0}
table{border-collapse:collapse;width:100%}
td,th{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left;vertical-align:top;font-size:.9em}
"""


class Handler(BaseHTTPRequestHandler):
    server_version = "DemoWeb/1.0"

    def log_message(self, fmt, *args):
        # One JSON line per request. `./lab.sh logs app` shows what actually reached the app.
        print(json.dumps({
            "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "peer": self.client_address[0],
            "x_forwarded_for": self.headers.get("X-Forwarded-For"),
            "host": self.headers.get("Host"),
            "method": self.command,
            "path": self.path,
            "user_agent": self.headers.get("User-Agent"),
            "status": args[1] if len(args) > 1 else None,
        }), flush=True)

    def do_GET(self):
        url = urlparse(self.path)
        qs = parse_qs(url.query)
        arg = lambda k, d="": qs.get(k, [d])[0]

        if url.path in ("/healthz", "/api/ping"):
            return self.send("ok", ctype="text/plain")
        if url.path == "/guide":
            try:
                with open(GUIDE) as fh:
                    return self.send(fh.read())
            except OSError:
                return self.simple("Lab guide", "<p>The guide isn't mounted in this container.</p>", status=404)
        if url.path == "/api/whoami":
            return self.send(json.dumps(self.whoami(), indent=2), ctype="application/json")
        if url.path == "/search":
            q = arg("q")
            # VULNERABLE: q goes into the page unescaped -> reflected XSS.
            return self.simple("Product search",
                               f"<p>You searched for: {q}</p><p>0 products found.</p>")
        if url.path == "/user":
            uid = arg("id", "1")
            # VULNERABLE: string-built SQL -> try id=1' OR '1'='1
            sql = f"SELECT id, name, email, card FROM users WHERE id = '{uid}'"
            rows = []
            try:
                rows = db.execute(sql).fetchall()
                res = "".join(f"<tr>{''.join(f'<td>{html.escape(str(c))}</td>' for c in r)}</tr>" for r in rows)
                res = f"<table><tr><th>id</th><th>name</th><th>email</th><th>card</th></tr>{res}</table>"
            except Exception as e:
                res = f"<p>Database error: <code>{html.escape(str(e))}</code></p>"
            return self.simple("User lookup",
                               f"<p>SQL the app ran:</p><pre>{html.escape(sql)}</pre>"
                               f"<p>{len(rows)} row(s) returned</p>{res}")
        if url.path == "/file":
            name = arg("name", "welcome.txt")
            # VULNERABLE: no normalisation -> try name=../../etc/passwd
            path = os.path.join(DOCS, name)
            try:
                with open(path, errors="replace") as fh:
                    content = fh.read(20000)
            except Exception as e:
                content = f"error: {e}"
            return self.simple("Document viewer",
                               f"<p>Reading <code>{html.escape(path)}</code></p><pre>{html.escape(content)}</pre>")
        if url.path == "/":
            return self.send(CONSOLE.replace("__TEAM__", html.escape(TEAM))
                             .replace("__WHOAMI__", json.dumps(self.whoami()).replace("</", "<\\/")))
        return self.simple("404", "<p>Nothing here.</p>", status=404)

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        data = self.rfile.read(min(length, 65536)).decode(errors="replace")
        self.simple("POST received", f"<pre>{html.escape(data)}</pre>")

    def whoami(self):
        return {
            "peer": self.client_address[0],
            "x_forwarded_for": self.headers.get("X-Forwarded-For"),
            "host": self.headers.get("X-Original-Host") or self.headers.get("Host"),
            "headers": dict(self.headers.items()),
        }

    def simple(self, title, body, status=200):
        self.send(f"<!doctype html><html><head><meta charset='utf-8'>"
                  f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
                  f"<title>{html.escape(title)} · Cyber Security Demo Web</title><style>{BASE_CSS}</style></head>"
                  f"<body><div class='wrap'><p><a href='/'>← Cyber Security Demo Web</a> · team "
                  f"<b>{html.escape(TEAM)}</b></p><div class='card'><h2>{html.escape(title)}</h2>{body}</div>"
                  f"</div></body></html>", status=status)

    def send(self, text, status=200, ctype="text/html; charset=utf-8"):
        data = text.encode()
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)


CONSOLE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Cyber Security Demo Web · __TEAM__</title>
<style>""" + BASE_CSS + r"""
header{display:flex;flex-wrap:wrap;gap:12px;align-items:center;justify-content:space-between}
h1{margin:0;font-size:1.7rem;letter-spacing:-.02em} h1 span{color:var(--accent)}
.sub{color:var(--muted);margin:2px 0 0}
.pill{display:inline-block;padding:4px 10px;border-radius:99px;font-weight:600;font-size:.82rem;border:1px solid var(--line)}
.journey{display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin-top:6px}
.hop{padding:10px 14px;border-radius:10px;background:var(--card2);border:1px solid var(--line);min-width:110px;text-align:center;opacity:.35}
.hop b{display:block} .hop small{color:var(--muted)}
.hop.on{opacity:1;border-color:var(--accent);box-shadow:0 0 0 1px var(--accent) inset}
.arrow{color:var(--muted)}
.why{color:var(--muted);font-size:.92em;margin:.6rem 0 0}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:12px}
.atk{background:var(--card2);border:1px solid var(--line);border-radius:12px;padding:12px 14px;display:flex;flex-direction:column;gap:6px}
.atk h3{margin:0;font-size:1rem} .atk code{color:#cbbcff;word-break:break-all}
.tag{font-size:.72rem;text-transform:uppercase;letter-spacing:.06em;color:var(--muted)}
.atk.normal{border-left:4px solid var(--ok)} .atk.attack{border-left:4px solid var(--bad)}
button{font:inherit;font-weight:600;border:0;border-radius:8px;padding:8px 12px;cursor:pointer;background:var(--accent);color:#fff}
button.ghost{background:transparent;border:1px solid var(--line);color:var(--fg)}
button:disabled{opacity:.5;cursor:wait}
.res{font-size:.88rem;min-height:1.4em}
.v-ok{color:var(--ok)} .v-bad{color:var(--bad)} .v-waf{color:var(--warn)}
input{font:inherit;font-family:var(--mono);background:#0a0c11;border:1px solid var(--line);color:var(--fg);border-radius:8px;padding:8px 10px;width:100%}
.row{display:flex;gap:8px;flex-wrap:wrap} .row>*{flex:1 1 200px}
.result-box{display:grid;grid-template-columns:1fr 1fr;gap:12px} @media(max-width:760px){.result-box{grid-template-columns:1fr}}
iframe{width:100%;height:280px;border:1px solid var(--line);border-radius:8px;background:#fff}
.bar{display:flex;height:26px;border-radius:8px;overflow:hidden;background:var(--card2);margin:8px 0}
.bar div{transition:width .15s} .b200{background:var(--ok)} .b403{background:var(--bad)} .berr{background:var(--muted)}
.big{font-size:1.6rem;font-weight:800}
#history td:nth-child(1){white-space:nowrap;color:var(--muted)}
.copy{float:right;font-size:.75rem;padding:3px 8px}
</style></head><body><div class="wrap">

<header>
  <div><h1>🛡️ Cyber Security <span>Demo Web</span></h1>
  <p class="sub">Team <b>__TEAM__</b> · a deliberately vulnerable app for the WAF lab · fake data only</p></div>
  <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"><span id="via" class="pill"></span>
  <a class="pill" href="/guide" style="text-decoration:none">📘 Lab guide</a></div>
</header>

<div class="card">
  <div class="tag">How did your request get here?</div>
  <div class="journey">
    <div class="hop on" id="h-user"><b>👤 You</b><small id="h-user-ip"></small></div><span class="arrow">→</span>
    <div class="hop" id="h-dns"><b>🌐 DNS</b><small id="h-dns-name">name → IP</small></div><span class="arrow">→</span>
    <div class="hop" id="h-waf"><b>🛡️ WAF</b><small>App Gateway</small></div><span class="arrow">→</span>
    <div class="hop on" id="h-app"><b>🖥️ App</b><small>this container</small></div>
  </div>
  <p class="why" id="why"></p>
  <p class="why" id="next"></p>
</div>

<div class="card">
  <div class="tag">Attack console. Each button sends a real request from your browser</div>
  <div class="grid" id="attacks"></div>
</div>

<div class="card">
  <div class="tag">Last response: what came back, and who sent it</div>
  <div class="result-box">
    <div>
      <div id="last-verdict" class="big">Fire something above ↑</div>
      <pre id="last-meta">—</pre>
      <div class="tag">Find it in the logs (Log Analytics → Logs)<button class="ghost copy" onclick="copyKql(event)">copy</button></div>
      <pre id="kql">—</pre>
    </div>
    <div><div class="tag">Rendered response (sandboxed: scripts can't run here)</div>
      <iframe id="preview" sandbox=""></iframe>
      <p class="why"><a id="open-tab" href="#" target="_blank" rel="noopener">Open this request in a new tab</a>. Scripts DO run there, so the XSS pops for real.</p></div>
  </div>
</div>

<div class="card">
  <div class="tag">Your own request (a mini CLI)</div>
  <div class="row" style="margin-top:6px">
    <input id="custom" value="/search?q=hello" aria-label="path and query">
    <button onclick="fireCustom()" style="flex:0 0 auto">Send ▶</button>
  </div>
  <p class="why">Try <code>/user?id=2</code>, <code>/user?id=1' UNION SELECT 1,2,3,4--</code>, <code>/file?name=../../proc/version</code>, <code>/search?q=&lt;img src=x onerror=alert(1)&gt;</code>. Anything you type is URL-encoded for you.</p>
</div>

<div class="card">
  <div class="tag">Flood test: the rate limit</div>
  <div class="row" style="margin-top:6px;align-items:center">
    <span style="flex:0 0 auto">Send</span><input id="flood-n" type="number" value="150" min="10" max="500" style="flex:0 0 100px">
    <span style="flex:0 0 auto">requests as fast as the browser can</span>
    <button id="flood-btn" onclick="flood()" style="flex:0 0 auto">Flood 🌊</button>
  </div>
  <div class="bar"><div class="b200" id="fb200" style="width:0"></div><div class="b403" id="fb403" style="width:0"></div><div class="berr" id="fberr" style="width:0"></div></div>
  <div id="flood-txt" class="res">Through the WAF in Prevention mode, you'll see green turn red once you cross the per-minute limit.</div>
</div>

<div class="card">
  <div class="tag">History</div>
  <table id="history"><tr><th>time</th><th>request</th><th>status</th><th>verdict</th><th>ms</th></tr></table>
</div>

<details class="card"><summary>What the app received (all request headers)</summary><pre id="headers"></pre></details>

</div>
<script>
const ME = __WHOAMI__;
const viaWaf = !!ME.x_forwarded_for;
const host = location.hostname;
const byName = !/^\d+\.\d+\.\d+\.\d+$/.test(host);
const clientIp = viaWaf ? ME.x_forwarded_for.split(",")[0].split(":")[0].trim() : ME.peer;

document.getElementById("h-user-ip").textContent = clientIp;
if (byName) { document.getElementById("h-dns").classList.add("on"); document.getElementById("h-dns-name").textContent = host; }
if (viaWaf) document.getElementById("h-waf").classList.add("on");
const via = document.getElementById("via");
via.textContent = viaWaf ? "✅ Through the gateway (WAF)" : "⚠️ Direct: no WAF in front";
via.style.color = viaWaf ? "var(--ok)" : "var(--bad)";
document.getElementById("why").innerHTML = viaWaf
  ? `The app saw the request coming from the gateway (${ME.peer}). Your real IP (${clientIp}) only survives in the <code>X-Forwarded-For</code> header. ` +
    (byName ? `You came in by name: DNS resolved <b>${host}</b> to the gateway's IP.` : `You used the gateway's raw IP, so no DNS was involved.`)
  : `Nothing sits between you and the app. It sees your IP (${ME.peer}) directly, and every attack below lands.`;
document.getElementById("next").innerHTML = "<b>Next:</b> " + (!viaWaf
  ? "this URL never has protection. Use the <b>WAF URL</b> (<code>terraform output waf_url</code>) to follow the phases."
  : "fire the attacks. Phase 1 (<code>waf_enabled = false</code>): they work. Phase 2 (<code>true</code>): they still work, but get logged. Phase 3 (<code>waf_mode = \"Prevention\"</code>): 403.")
  + ' · <a href="/guide#steps">full guide</a>';
document.getElementById("headers").textContent = JSON.stringify(ME.headers, null, 2);

const ATTACKS = [
  {id:"home",  kind:"normal", name:"Normal visit",     path:"/user?id=1", note:"Look up user #1. Should always work."},
  {id:"srch",  kind:"normal", name:"Normal search",    path:"/search?q=running shoes", note:"A harmless search."},
  {id:"xss",   kind:"attack", name:"XSS",              path:"/search?q=<script>alert('hacked')<\/script>", proof:"<script>alert('hacked')<\/script>", note:"Injects JavaScript into the page."},
  {id:"sqli",  kind:"attack", name:"SQL injection",    path:"/user?id=1' OR '1'='1", proof:"4 row(s)", note:"Dumps every user, not just #1."},
  {id:"trav",  kind:"attack", name:"Path traversal",   path:"/file?name=../../etc/passwd", proof:"root:", note:"Reads a system file off the server."},
  {id:"cmdi",  kind:"attack", name:"Command injection",path:"/search?q=; cat /etc/passwd", note:"The app isn't vulnerable to this. Does the WAF still stop it?"},
];

function enc(path){ const i=path.indexOf("?"); if(i<0) return path;
  return path.slice(0,i+1) + path.slice(i+1).split("&").map(kv=>{const j=kv.indexOf("=");
    return j<0?encodeURIComponent(kv):kv.slice(0,j)+"="+encodeURIComponent(kv.slice(j+1));}).join("&"); }

const grid = document.getElementById("attacks");
for (const a of ATTACKS) {
  const el = document.createElement("div"); el.className = "atk " + a.kind;
  el.innerHTML = `<span class="tag">${a.kind}</span><h3>${a.name}</h3><code></code><span class="why" style="margin:0">${a.note}</span>
    <button>Fire ▶</button><div class="res" id="r-${a.id}"></div>`;
  el.querySelector("code").textContent = a.path;
  el.querySelector("button").onclick = (e) => fire(a, e.target);
  grid.appendChild(el);
}

function verdict(a, status, body) {
  const waf = status === 403 && /Microsoft-Azure-Application-Gateway/i.test(body);
  if (waf) return {cls:"v-waf", txt:"🛡️ Blocked by the WAF: the app never saw it"};
  if (status === 0) return {cls:"v-bad", txt:"❌ No response (network error)"};
  if (status >= 500) return {cls:"v-bad", txt:`❌ ${status} from the gateway or app`};
  if (a.proof && body.includes(a.proof))
    return {cls:"v-bad", txt: viaWaf ? "💥 Exploited. The WAF is off, or only logging (Detection)" : "💥 Exploited. Nothing in front to stop it"};
  if (a.kind === "attack") return {cls:"v-ok", txt: viaWaf ? "⚠️ Reached the app (harmless here). The WAF let it through" : "⚠️ Reached the app (harmless here)"};
  return {cls:"v-ok", txt:"✅ Works"};
}

async function send(path) {
  const url = enc(path), t0 = performance.now();
  try { const r = await fetch(url, {cache:"no-store"}); const body = await r.text();
        return {url, status:r.status, body, ms:Math.round(performance.now()-t0), server:r.headers.get("server")}; }
  catch (e) { return {url, status:0, body:String(e), ms:Math.round(performance.now()-t0)}; }
}

async function fire(a, btn) {
  if (btn) btn.disabled = true;
  const r = await send(a.path), v = verdict(a, r.status, r.body);
  if (btn) btn.disabled = false;
  const slot = document.getElementById("r-" + a.id);
  if (slot) slot.innerHTML = `<b>${r.status || "ERR"}</b> · <span class="${v.cls}">${v.txt}</span>`;
  show(a, r, v);
}

function show(a, r, v) {
  const lv = document.getElementById("last-verdict"); lv.className = "big " + v.cls; lv.textContent = `${r.status || "ERR"} · ${v.txt}`;
  document.getElementById("last-meta").textContent =
    `GET ${r.url}\nstatus : ${r.status}\nserver : ${r.server || "?"}\ntime   : ${r.ms} ms\nyour IP: ${clientIp}\nat     : ${new Date().toISOString()}`;
  document.getElementById("preview").srcdoc = r.body;
  document.getElementById("open-tab").href = r.url;
  const uriKey = r.url.split("?")[0];
  document.getElementById("kql").textContent = viaWaf
? `// What did the WAF decide, and which rule fired?
AzureDiagnostics
| where Category == "ApplicationGatewayFirewallLog"
| where clientIp_s == "${clientIp}" and requestUri_s startswith "${uriKey}"
| project TimeGenerated, requestUri_s, ruleId_s, action_s, Message, details_data_s
| order by TimeGenerated desc

// Every request with its status code (200 = passed, 403 = blocked)
AzureDiagnostics
| where Category == "ApplicationGatewayAccessLog" and clientIP_s == "${clientIp}"
| project TimeGenerated, requestUri_s, httpStatus_d, userAgent_s, transactionId_g
| order by TimeGenerated desc`
: `No WAF, no WAF logs. Only the app's own log knows:
  ./lab.sh logs app
(and an attacker can simply delete or flood that).`;
  const tr = document.createElement("tr");
  tr.innerHTML = `<td>${new Date().toLocaleTimeString()}</td><td><code></code></td><td>${r.status || "ERR"}</td><td class="${v.cls}">${v.txt}</td><td>${r.ms}</td>`;
  tr.querySelector("code").textContent = decodeURIComponent(r.url);
  document.getElementById("history").rows[0].after(tr);
}

function fireCustom() {
  let p = document.getElementById("custom").value.trim(); if (!p.startsWith("/")) p = "/" + p;
  fire({id:"custom", kind:/[<>'";]|\.\.|union|select/i.test(p) ? "attack" : "normal", path:p, proof:"4 row(s)"});
}
document.getElementById("custom").addEventListener("keydown", e => { if (e.key === "Enter") fireCustom(); });

function copyText(text) {
  // navigator.clipboard only exists on HTTPS pages; this lab is HTTP, so fall back to execCommand.
  if (navigator.clipboard && window.isSecureContext) return navigator.clipboard.writeText(text);
  const ta = document.createElement("textarea");
  ta.value = text; ta.setAttribute("readonly", ""); ta.style.position = "fixed"; ta.style.opacity = "0";
  document.body.appendChild(ta); ta.select();
  const ok = document.execCommand("copy"); ta.remove();
  return ok ? Promise.resolve() : Promise.reject(new Error("copy failed"));
}
function copyKql(e){ const b = e && e.target;
  copyText(document.getElementById("kql").textContent).then(() => { if (b) { b.textContent = "copied ✓"; setTimeout(() => b.textContent = "copy", 1200); } },
    () => { getSelection().selectAllChildren(document.getElementById("kql")); if (b) b.textContent = "press ⌘C"; }); }

async function flood() {
  const n = Math.min(500, Math.max(10, +document.getElementById("flood-n").value || 150));
  const btn = document.getElementById("flood-btn"); btn.disabled = true;
  const c = {ok:0, waf:0, err:0}; let done = 0, i = 0;
  const paint = () => { for (const [k,id] of [["ok","fb200"],["waf","fb403"],["err","fberr"]])
      document.getElementById(id).style.width = (100*c[k]/n) + "%";
    document.getElementById("flood-txt").innerHTML =
      `<span class="v-ok">${c.ok} × 200 passed</span> · <span class="v-bad">${c.waf} × 403 blocked</span> · ${c.err} errors · ${done}/${n}`; };
  async function worker(){ while (i < n) { i++; const r = await send("/api/ping?flood=" + i);
      if (r.status === 200) c.ok++; else if (r.status === 403) c.waf++; else c.err++; done++; paint(); } }
  await Promise.all(Array.from({length:8}, worker));
  btn.disabled = false;
  document.getElementById("flood-txt").innerHTML += c.waf
    ? " · <b>Rate limit hit.</b> Wait about a minute and normal browsing comes back."
    : viaWaf ? " · No blocks. The rate limit only acts with waf_enabled = true and waf_mode = \"Prevention\"." : " · No WAF, so nothing limits you.";
}
</script></body></html>"""

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "80"))
    print(f"Cyber Security Demo Web listening on :{port}", file=sys.stderr, flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()

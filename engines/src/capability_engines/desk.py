"""Single-use loopback intake. A browser can submit text, never paths or a command."""

from __future__ import annotations

import secrets
import subprocess
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

from . import flow, trials

PAGE = r"""<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Private trial · Capability Engines</title>
<style nonce="__NONCE__">
*{box-sizing:border-box}body{margin:0;background:#f7f7f2;color:#122f2b;font:16px/1.55 system-ui,sans-serif}
main{width:min(730px,90%);margin:auto;padding-bottom:64px}header,.row{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}
header{padding:28px 0;border-bottom:1px solid #cad3cc}header strong{letter-spacing:-.6px;font-size:19px}
small,.tag{font:12px/1.45 ui-monospace,monospace;letter-spacing:.04em;color:#285d52}
.tag{background:#e2f3de;border-radius:4px;padding:7px 10px}
h1{font:normal clamp(38px,6.8vw,61px)/1.02 Georgia,serif;letter-spacing:-.045em;margin:58px 0 18px}
h2{margin:0;font-size:23px}p{color:#475f5b;margin:12px 0 24px}
textarea,article{display:block;width:100%;border:1px solid #b7c6bd;background:white;border-radius:12px;padding:21px;margin:18px 0}
textarea{resize:vertical;font:17px/1.5 system-ui;color:inherit;min-height:190px}
textarea:focus,button:focus-visible,a:focus-visible{outline:3px solid #659c88;outline-offset:3px}
button,a{background:#174939;color:white;padding:13px 20px;border:0;border-radius:8px;font:600 15px system-ui;cursor:pointer;text-decoration:none}
button:disabled{opacity:.5;cursor:wait}a{display:inline-block}article p{margin-bottom:17px}
code{display:block;overflow-wrap:anywhere;margin:14px 0;color:#46655d}#state{font-weight:600}
[hidden]{display:none}
</style></head>
<body><main><header><strong>Capability Engines</strong><span class="tag">● Local session</span></header>
<section id="intake"><h1>What keeps getting<br>in your way?</h1>
<p>Paste a thought, a traceback or a messy log. We'll buffer it here, select an engine and replay a blinded comparison. Nothing is sent to a remote service by this page.</p>
<form id="form"><label for="raw"><strong>Describe the problem in your own words</strong></label>
<textarea id="raw" placeholder="I keep losing thoughts while the agent is midway through a commit…" required spellcheck="false" autocomplete="off"></textarea>
<div class="row"><small>__SCOPE__ · $0 charged</small><button type="submit">Run private trial →</button></div></form>
<p>Your note stays in this project's private inbox. Only use a baseline you trust. Public exercises demonstrate behavior on examples.</p></section>
<section id="proof" hidden><h1>Your comparison</h1><div id="results"></div></section>
<p id="state" role="status" aria-live="polite"></p>
</main>
<script nonce="__NONCE__">
const token=location.hash.slice(1), $=id=>document.getElementById(id);
history.replaceState(null,"","/");
const button=document.querySelector("button");
function add(parent,tag,text){const e=document.createElement(tag);e.textContent=text;parent.append(e);return e}
function show(row,basis){
  const box=add($("results"),"article",""), title=add(box,"div","");title.className="row";
  add(title,"h2",row.operation[0].toUpperCase()+row.operation.slice(1));
  const label={evicted:"Evicted · $0",verified_lift:"Verified lift",insufficient_evidence:"Inconclusive · $0",timeout:"Timed out · $0"};
  add(title,"span",label[row.status]).className="tag";
  if(!row.signed){add(box,"p","Stopped before the deadline. No offer issued.");return}
  const r=row.signed.payload.trial.result;
  add(box,"p",r.wins+" wins · "+r.losses+" losses · "+(r.both+r.neither)+" ties. Accuracy change "+(r.gain_bps/100).toFixed(2)+" percentage points.");
  if(row.amount_micros) add(box,"p",(basis==="illustrative"?"Illustrative offer":"Buyer terms")+" of $"+(row.amount_micros/1e6).toFixed(6)+". No order placed.");
  add(box,"small","Ed25519 · Buyer-local replay");
  add(box,"code",row.receipt_file);
  const a=add(box,"a","Save signed receipt");a.download=row.operation+".lift.json";
  a.href=URL.createObjectURL(new Blob([row.canonical],{type:"application/json"}));
}
$("form").onsubmit=async e=>{
  e.preventDefault();const raw=$("raw").value;if(!raw.trim())return;
  button.disabled=true;$("state").textContent="Running the baseline and the installed engine, then checking a fresh replay…";
  try{
    const response=await fetch("/trial",{method:"POST",headers:{"Content-Type":"text/plain;charset=UTF-8","X-Session":token},body:raw});
    if(!response.ok)throw Error();
    const data=await response.json();
    $("raw").value="";$("intake").hidden=true;$("proof").hidden=false;
    for(const result of data.results)show(result,data.price_basis);
    $("state").textContent="Finished in "+data.wall_seconds.toFixed(2)+" s. Paid $0. This one-use session is closed.";
  }catch{
    $("state").textContent="Could not complete a verified trial. Check the local session and your trusted baseline. No charge.";
    button.disabled=false;
  }
};
</script></body></html>"""


def serve(project, *, launch=False):
    secret = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(24)
    result = None
    scope = (
        "Buyer holdout"
        if project.study
        else ("Your baseline on public checks" if project.baseline else "Public checks")
    )
    page = PAGE.replace("__NONCE__", nonce).replace("__SCOPE__", scope).encode()

    class Intake(BaseHTTPRequestHandler):
        timeout = 3

        def log_message(self, *args):
            pass  # Never log a request, including its URL.

        def reply(self, status, body=b"", kind="text/plain"):
            self.send_response(status)
            self.send_header("Content-Type", kind + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header(
                "Content-Security-Policy",
                f"default-src 'none'; connect-src 'self'; script-src 'nonce-{nonce}'; "
                f"style-src 'nonce-{nonce}'; frame-ancestors 'none'; form-action 'none'; base-uri 'none'",
            )
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/" and self.headers.get_all("Host") == [host]:
                return self.reply(200, page, "text/html")
            self.reply(404)

        def do_POST(self):
            nonlocal result
            h = self.headers
            if (
                self.path != "/trial"
                or h.get_all("Host") != [host]
                or h.get_all("Origin") != [origin]
                or h.get_content_type() != "text/plain"
                or not secrets.compare_digest(
                    h.get("X-Session", "").encode(), secret.encode()
                )
                or "Transfer-Encoding" in h
                or len(h.get_all("Content-Length", [])) != 1
            ):
                return self.reply(403)
            try:
                size = int(h["Content-Length"])
                if not 0 < size <= flow.MAX_TEXT:
                    return self.reply(413)
                raw = self.rfile.read(size)
                if len(raw) != size:
                    return self.reply(400)
                result = project.run("onboard", {"text": raw.decode()})
                # Preserve Python's exact signed serialization when downloading.
                # JS would otherwise normalize floating point numbers like 1.0.
                for row in result["results"]:
                    if row["signed"]:
                        row["canonical"] = trials.encode(row["signed"]).decode()
            except (
                ValueError,
                OSError,
                TypeError,
                RuntimeError,
                KeyError,
                subprocess.SubprocessError,
            ):
                return self.reply(422)
            self.reply(200, trials.encode(result), "application/json")

    with HTTPServer(("127.0.0.1", 0), Intake) as server:
        host = f"127.0.0.1:{server.server_port}"
        origin = "http://" + host
        url = origin + "/#" + secret
        server.timeout = 0.5
        print(url, flush=True)
        if launch:
            import webbrowser

            webbrowser.open(url)
        end = time.monotonic() + 600
        while result is None and time.monotonic() < end:
            server.handle_request()
    return result

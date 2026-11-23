"""The desk's page: type a ticker, press Run, watch each node, read the verified report (Lab 05).

  .venv/bin/python desk_ui.py            then open http://127.0.0.1:8765

The page runs the same commands as the terminal, in this order, fixed in code:
  1. flow_desk.py TICKER [--peers ...] [--price P] [--live]    the agent team and the Verifier
  2. the value worksheet skill on the team's saved run             (when the box is ticked)
  3. hooks/check_numbers.py on the worksheet                       the hook
It listens on this computer only (127.0.0.1). It shows only files inside runs/.
Nothing in the code names a company.
"""
from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent
PYTHON = sys.executable
WORKSHEET = ROOT / ".agents" / "skills" / "value-worksheet" / "scripts" / "worksheet.py"
HOOK = ROOT / "hooks" / "check_numbers.py"
TICKER = re.compile(r"^[A-Z][A-Z0-9.\-]{0,9}$")
PRICE = re.compile(r"^\d{1,7}(?:\.\d{1,4})?$")
NODES = ["gather_filings", "research_analyst", "financial_analyst", "investment_advisor",
         "strategy_manager", "compile_report", "verifier"]

JOBS: dict[str, dict] = {}
LOCK = threading.Lock()


def build_command(form):
    """The flow_desk command for the form, or ValueError. Arguments are a list: no shell."""
    ticker = str(form.get("ticker", "")).strip().upper()
    if not TICKER.match(ticker):
        raise ValueError("Type a ticker: letters, digits, '.' or '-', up to 10 characters.")
    command = [PYTHON, "-u", str(ROOT / "flow_desk.py"), ticker]
    peers = [p.strip().upper() for p in re.split(r"[,\s]+", str(form.get("peers", ""))) if p.strip()]
    if any(not TICKER.match(p) for p in peers):
        raise ValueError("Peers: tickers separated by commas.")
    if peers:
        command += ["--peers", ",".join(peers)]
    price = str(form.get("price", "")).strip()
    if price:
        if not PRICE.match(price) or float(price) <= 0:
            raise ValueError("Price: a positive number in USD, such as 123.45, or leave it empty for the closes reader.")
        command += ["--price", price]
    if form.get("live"):
        command.append("--live")
    return command


def run_job(job_id, form):
    job = JOBS[job_id]

    def emit(text):
        with LOCK:
            job["lines"].append(text)
            match = re.match(r"Node: (\w+)", text)
            if match:
                job["nodes"].append(match.group(1) + (" (send-back)" if "send-back" in text else ""))

    def run(command, label):
        emit(f"$ {label}")
        started = time.monotonic()
        process = subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   text=True, bufsize=1)
        for line in process.stdout:
            emit(line.rstrip("\n"))
        code = process.wait()
        emit(f"({label}: exit {code}, {time.monotonic() - started:.0f} seconds)")
        return code

    try:
        command = job["command"]
        code = run(command, "agent team: " + " ".join(command[3:]))
        reports = [l.split("Verified report:", 1)[1].split(" - ")[0].strip() for l in job["lines"] if l.startswith("Verified report:")]
        live = [re.match(r"Live record saved: (.+?) \(inside", l) for l in job["lines"]]
        live = [m.group(1) for m in live if m]
        with LOCK:
            job["team_exit"] = code
            job["report"] = reports[-1] if reports else None
        if job["report"] and form.get("worksheet"):
            target = live[-1] if live else str(Path(job["report"]).parents[2])
            command = [PYTHON, "-u", str(WORKSHEET), target] + (["--no-model"] if form.get("no_model") else [])
            run(command, "worksheet skill")
            sheets = [l.split("Worksheet:", 1)[1].strip() for l in job["lines"] if l.startswith("Worksheet:")]
            if sheets:
                with LOCK:
                    job["worksheet"] = sheets[-1]
                hook = run([PYTHON, str(HOOK), sheets[-1]], "hook")
                with LOCK:
                    job["hook"] = "silent: every number holds" if hook == 0 else "REFUSED: see the lines above"
    except Exception as exc:  # shown on the page; the run folder is kept
        emit(f"ERROR: {type(exc).__name__}: {exc}")
    finally:
        with LOCK:
            job["done"] = True


def inside_runs(path):
    path = Path(path).resolve()
    runs = (ROOT / "runs").resolve()
    return path.suffix == ".md" and runs in path.parents and path.exists()


class Handler(BaseHTTPRequestHandler):
    def send(self, status, body, kind="application/json"):
        data = body if isinstance(body, bytes) else (json.dumps(body) if kind == "application/json" else body).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass

    def do_GET(self):
        url = urlparse(self.path)
        query = parse_qs(url.query)
        if url.path == "/":
            return self.send(200, PAGE, "text/html")
        if url.path == "/status":
            job = JOBS.get(query.get("job", [""])[0])
            if not job:
                return self.send(404, {"error": "no such run"})
            since = int(query.get("since", ["0"])[0])
            with LOCK:
                return self.send(200, {k: v for k, v in job.items() if k != "lines"} | {"lines": job["lines"][since:],
                                                                                       "count": len(job["lines"])})
        if url.path == "/file":
            path = query.get("path", [""])[0]
            if not inside_runs(path):
                return self.send(403, {"error": "only Markdown files inside runs/ are shown"})
            return self.send(200, Path(path).read_text(encoding="utf-8"), "text/plain")
        return self.send(404, {"error": "not found"})

    def do_POST(self):
        if urlparse(self.path).path != "/run":
            return self.send(404, {"error": "not found"})
        if self.headers.get("Origin") not in (None, f"http://{self.headers.get('Host')}"):
            return self.send(403, {"error": "the run must come from this page"})
        try:
            form = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))) or b"{}")
            command = build_command(form)
        except ValueError as exc:
            return self.send(400, {"error": str(exc)})
        with LOCK:
            if any(not j["done"] for j in JOBS.values()):
                return self.send(409, {"error": "A run is still going. Wait for it to end."})
            job_id = str(len(JOBS) + 1)
            JOBS[job_id] = {"command": command, "lines": [], "nodes": [], "done": False, "team_exit": None,
                            "report": None, "worksheet": None, "hook": None, "node_order": NODES}
        threading.Thread(target=run_job, args=(job_id, form), daemon=True).start()
        return self.send(200, {"job": job_id})


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Research Desk</title>
<script src="https://cdn.jsdelivr.net/npm/marked@12.0.2/marked.min.js"></script>
<style>
:root{--bg:#f7f6f2;--card:#fff;--ink:#1d1d1b;--muted:#6b6a64;--line:#dedcd3;--accent:#2f5d50;--bad:#a33;--good:#2f6b3a}
@media (prefers-color-scheme: dark){:root{--bg:#161614;--card:#1f1f1c;--ink:#ecebe6;--muted:#a3a198;--line:#3a3933;--accent:#7fb8a6;--bad:#e07a7a;--good:#8cc98f}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,-apple-system,Segoe UI,sans-serif}
main{max-width:1100px;margin:0 auto;padding:24px 16px}h1{font-size:22px;margin:0 0 4px}p.sub{color:var(--muted);margin:0 0 20px}
form{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px;background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px}
label{display:flex;flex-direction:column;font-size:13px;color:var(--muted);gap:4px}label.box{flex-direction:row;align-items:center;gap:8px;color:var(--ink)}
input[type=text]{font:inherit;padding:8px;border:1px solid var(--line);border-radius:6px;background:var(--bg);color:var(--ink)}
button{font:inherit;font-weight:600;padding:10px;border:0;border-radius:6px;background:var(--accent);color:#fff;cursor:pointer}button:disabled{opacity:.5}
.err{color:var(--bad);margin:8px 0}.nodes{display:flex;flex-wrap:wrap;gap:6px;margin:16px 0}
.node{padding:4px 10px;border-radius:999px;border:1px solid var(--line);color:var(--muted);font-size:13px}.node.on{background:var(--accent);color:#fff;border-color:var(--accent)}
details{margin:12px 0}pre.log{max-height:260px;overflow:auto;background:var(--card);border:1px solid var(--line);border-radius:8px;padding:10px;font-size:12px;white-space:pre-wrap}
.tabs{display:flex;gap:8px;margin-top:16px}.tabs button{background:var(--card);color:var(--ink);border:1px solid var(--line)}.tabs button.on{background:var(--accent);color:#fff}
article{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px;margin-top:8px;overflow-x:auto}
article table{border-collapse:collapse;font-size:13px}article td,article th{border:1px solid var(--line);padding:4px 6px;vertical-align:top}
.status{font-weight:600}.status.good{color:var(--good)}.status.bad{color:var(--bad)}
</style></head><body><main>
<h1>Research Desk</h1><p class="sub">Type a ticker and press Run. The agent team, the Verifier, the worksheet and the hook run in a fixed order. Screens, not recommendations.</p>
<form id="f">
<label>Ticker<input type="text" name="ticker" required placeholder="TICKER" autocomplete="off"></label>
<label>Peers (optional)<input type="text" name="peers" placeholder="AAA,BBB,CCC" autocomplete="off"></label>
<label>Price in USD (optional)<input type="text" name="price" placeholder="empty = closes reader" autocomplete="off"></label>
<label class="box"><input type="checkbox" name="worksheet" checked> Value worksheet + hook</label>
<label class="box"><input type="checkbox" name="no_model"> Worksheet without its model call</label>
<label class="box"><input type="checkbox" name="live"> Live record run</label>
<button id="go">Run</button></form>
<div class="err" id="err"></div>
<div class="nodes" id="nodes"></div>
<div class="status" id="status"></div>
<details><summary>Run log</summary><pre class="log" id="log"></pre></details>
<div class="tabs" id="tabs" hidden><button data-k="report" class="on">Verified report</button><button data-k="worksheet">Worksheet</button></div>
<article id="out" hidden></article>
</main><script>
const NODES=["gather_filings","research_analyst","financial_analyst","investment_advisor","strategy_manager","compile_report","verifier"];
const $=id=>document.getElementById(id);let job=null,count=0,files={};
function drawNodes(seen){$("nodes").innerHTML=NODES.map(n=>`<span class="node ${seen.some(s=>s.startsWith(n))?"on":""}">${n}</span>`).join("")+
 seen.filter(s=>s.includes("send-back")).map(s=>`<span class="node on">${s}</span>`).join("")}
drawNodes([]);
function render(md){try{return window.marked?marked.parse(md):null}catch(e){return null}}
async function show(k){document.querySelectorAll("#tabs button").forEach(b=>b.classList.toggle("on",b.dataset.k===k));
 const p=files[k];if(!p){$("out").textContent="Not written in this run.";return}
 const r=await fetch("/file?path="+encodeURIComponent(p));const t=await r.text();const h=render(t);
 if(h){$("out").innerHTML=h}else{$("out").innerHTML="";const pre=document.createElement("pre");pre.textContent=t;$("out").appendChild(pre)}}
$("tabs").onclick=e=>{if(e.target.dataset.k)show(e.target.dataset.k)};
async function poll(){const r=await fetch(`/status?job=${job}&since=${count}`);const s=await r.json();
 count=s.count;if(s.lines.length){$("log").textContent+=s.lines.join("\\n")+"\\n";$("log").scrollTop=1e9}
 drawNodes(s.nodes);
 if(!s.done){$("status").textContent="Running: "+(s.nodes.at(-1)||"starting");$("status").className="status";setTimeout(poll,1500);return}
 $("go").disabled=false;files={report:s.report,worksheet:s.worksheet};
 const ok=s.report&&(s.team_exit===0);$("status").className="status "+(ok?"good":"bad");
 $("status").textContent=(s.report?(s.team_exit===0?"Done: all roles passed.":"Done, but a role did not pass its check (exit "+s.team_exit+"). Read the report's first lines."):"The run stopped before a report. Open the run log.")+(s.hook?" Hook: "+s.hook:"");
 if(s.report){$("tabs").hidden=false;$("out").hidden=false;show("report")}}
$("f").onsubmit=async e=>{e.preventDefault();$("err").textContent="";const d=new FormData($("f"));
 const body={ticker:d.get("ticker"),peers:d.get("peers"),price:d.get("price"),worksheet:!!d.get("worksheet"),no_model:!!d.get("no_model"),live:!!d.get("live")};
 const r=await fetch("/run",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});const s=await r.json();
 if(!r.ok){$("err").textContent=s.error;return}job=s.job;count=0;$("log").textContent="";$("tabs").hidden=true;$("out").hidden=true;$("go").disabled=true;poll()};
</script></body></html>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description="Start the desk's page on this computer.")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"Desk page: http://127.0.0.1:{args.port}  (Ctrl-C stops it)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())

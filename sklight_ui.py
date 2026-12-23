#!/usr/bin/env python3
"""
sklight_ui.py - local web UI for SKLight Bluetooth lanterns.

Run it on a Windows or Linux machine with Bluetooth, standing within ~10 ft of
the lanterns. It starts a small web server on 127.0.0.1 and opens your browser
with a colour wheel, white slider, scenes, presets and power, for one lantern,
a few, or all of them at once.

    python sklight_ui.py                 (or double-click sklight-ui.exe)
    python sklight_ui.py --port 8765 --no-browser

Sessions stay open after a command when the lantern allows it (fast colour
dragging); if the lantern drops the link, the next command reconnects and
redoes the handshake automatically.

Labels, scene names and presets persist in sklight-ui.json next to the
program; the log is sklight-ui.log.
"""

import argparse
import asyncio
import datetime
import json
import logging
import os
import secrets
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import sklight_core as core

BASE = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).parent
CFG_PATH = BASE / "sklight-ui.json"
LOG_PATH = BASE / "sklight-ui.log"


# ------------------------------------------------------------------ config --
def load_cfg():
    try:
        return json.loads(CFG_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}  # first run: no saved settings yet
    except Exception as e:  # noqa: BLE001
        logging.getLogger("sklight").warning("could not read config, using defaults: %s", e)
        return {}


def save_cfg(cfg):
    try:
        CFG_PATH.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        logging.getLogger("sklight").warning("could not save config: %s", e)


class App:
    """Fleet + persisted labels/presets + activity log, shared with the HTTP handler."""

    def __init__(self):
        self.cfg = load_cfg()
        self.cfg.setdefault("known", [])
        self.cfg.setdefault("labels", {})
        self.cfg.setdefault("scenes", {})
        self.cfg.setdefault("presets", [])
        self.cfg.setdefault("expected", 0)  # 0 = don't know how many lanterns there are
        for i, n in enumerate(core.SCENE_NAMES, 1):
            self.cfg["scenes"].setdefault(str(i), n)
        self.log = []
        self.fleet = core.Fleet(known=self.cfg["known"], on_note=self.note, on_new=self._remember)

    def _remember(self, lantern):
        if lantern.mac not in self.cfg["known"]:
            self.cfg["known"].append(lantern.mac)
            save_cfg(self.cfg)

    def note(self, msg, ok=True):
        self.log.append({"t": datetime.datetime.now().strftime("%H:%M:%S"), "msg": msg, "ok": ok})
        del self.log[:-40]

    def label(self, mac):
        return self.cfg["labels"].get(mac) or mac[-5:].replace(":", "")

    def apply(self, targets, cmd, what):
        packet = core.packet_from_command(cmd)
        queued, skipped = self.fleet.apply(targets, packet)
        for m in skipped:
            self.note(f"{self.label(m)}: not in range, skipped", ok=False)
        if queued:
            self.note(f"{what} -> {', '.join(self.label(m) for m in queued)}")
        elif not skipped:
            self.note(f"{what}: no lantern in range", ok=False)

    def snapshot(self):
        lanterns = []
        for s in self.fleet.snapshot():
            s["label"] = self.label(s["mac"])
            lanterns.append(s)
        lanterns.sort(key=lambda s: s["label"])
        return {
            "lanterns": lanterns,
            "scanning": self.fleet.scanning,
            "expected": self.cfg["expected"],
            "scenes": self.cfg["scenes"],
            "presets": self.cfg["presets"],
            "log": self.log[-30:],
        }


APP = App()
TOKEN = secrets.token_urlsafe(16)


def run_async(coro):
    return asyncio.run_coroutine_threadsafe(coro, APP.fleet.loop)


# -------------------------------------------------------------------- html --
HTML = r"""<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>SKLight</title>
<style>
:root{--bg:#0f1115;--panel:#171a21;--line:#2a2f3a;--fg:#e8e9ee;--mut:#8a90a0;--acc:#f5b942;--ok:#49c27a;--bad:#ef5b5b}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px system-ui,Segoe UI,sans-serif;padding:14px 16px 40px}
h1{font-size:20px;margin:0 0 10px;display:flex;align-items:center;gap:10px;flex-wrap:wrap}h1 small{color:var(--mut);font-weight:400;font-size:13px}
.row{display:flex;flex-wrap:wrap;gap:10px;margin:10px 0}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:12px 14px}
.chip{display:flex;flex-direction:column;gap:4px;min-width:150px;flex:1;border:2px solid var(--line);border-radius:12px;padding:10px 12px;cursor:pointer;background:var(--panel);user-select:none}
.chip.sel{border-color:var(--acc)}.chip .nm{font-weight:600;display:flex;justify-content:space-between;align-items:center}
.chip .st{font-size:12px;color:var(--mut)}.chip.off{opacity:.5}
.dot{width:9px;height:9px;border-radius:50%;display:inline-block;background:var(--mut)}.dot.on{background:var(--ok)}.dot.busy{background:var(--acc)}.dot.bad{background:var(--bad)}
.bars{font-family:monospace;font-size:12px;color:var(--mut)}
button{background:#232838;color:var(--fg);border:1px solid var(--line);border-radius:10px;padding:10px 14px;font-size:15px;cursor:pointer}
button:hover{border-color:var(--acc)}button.primary{background:var(--acc);color:#111;border-color:var(--acc);font-weight:600}
button.danger{border-color:var(--bad);color:var(--bad)}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(96px,1fr));gap:8px}
label{color:var(--mut);font-size:13px}input[type=range]{width:100%;accent-color:var(--acc)}
#wheel{touch-action:none;border-radius:50%;display:block;margin:0 auto;max-width:100%}
.col{flex:1;min-width:260px}.log{font:12px/1.5 ui-monospace,Consolas,monospace;max-height:180px;overflow:auto;color:var(--mut)}
.log .bad{color:var(--bad)}.hint{font-size:12px;color:var(--mut)}
#cur{display:flex;align-items:center;gap:12px;margin-top:8px}#curSw{width:56px;height:56px;border-radius:12px;border:1px solid var(--line)}
.top{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-left:auto}
</style></head><body>
<h1>SKLight lanterns <small id="status">starting</small>
  <span class="top"><button onclick="api('scan')">Rescan</button><button class="danger" onclick="quitApp()">Quit</button></span></h1>

<div class="row" id="chips"></div>

<div class="row">
 <div class="panel col">
  <canvas id="wheel" width="280" height="280"></canvas>
  <div id="cur"><div id="curSw"></div><div><div id="curTxt">rgb(255,255,255)</div><div class="hint">Drag on the wheel. Brightness scales the colour (the lanterns have no separate dimmer).</div></div></div>
  <label>Brightness <span id="bri">100</span>%</label>
  <input type="range" id="briSl" min="5" max="100" value="100">
  <div class="row"><button class="primary" onclick="sendRGB(true)">Send colour</button><label><input type="checkbox" id="live" checked> live while dragging</label></div>
 </div>
 <div class="panel col">
  <label>Warm white <span id="wv">255</span> (floor 86)</label>
  <input type="range" id="white" min="86" max="255" value="255" onchange="sendWhite()">
  <div class="row"><button onclick="sendWhite()">Warm white</button><button onclick="send({kind:'rgb',r:255,g:255,b:255},'RGB white')">RGB white</button>
   <button onclick="send({kind:'power',on:true},'on')">On</button><button class="danger" onclick="send({kind:'power',on:false},'off')">Off</button></div>
  <label>Scenes (built-in animations; right-click to rename)</label>
  <div class="grid" id="scenes"></div>
  <label style="display:block;margin-top:12px">Presets</label>
  <div class="row" id="presets"></div>
  <div class="row"><button onclick="savePreset()">Save current colour as preset...</button></div>
 </div>
</div>

<div class="panel"><label>Activity</label><div class="log" id="log"></div></div>

<script>
const T = new URLSearchParams(location.search).get('t') || localStorage.getItem('skt');
if (T) localStorage.setItem('skt', T);
let S = {lanterns:[],scenes:{},presets:[],log:[]};
let sel = new Set(); let allMode = true;
let hsv = {h:40,s:0,v:1}; let rgb=[255,255,255];
const BUILTIN = [{n:'Warm white',kind:'white',w:255},{n:'RGB white',kind:'rgb',r:255,g:255,b:255},{n:'Red',kind:'rgb',r:255,g:0,b:0},
 {n:'Green',kind:'rgb',r:0,g:255,b:0},{n:'Blue',kind:'rgb',r:0,g:0,b:255},{n:'Amber',kind:'rgb',r:255,g:120,b:0},{n:'Purple',kind:'rgb',r:160,g:0,b:255},{n:'Pink',kind:'rgb',r:255,g:40,b:120}];

async function api(path, body){
  const r = await fetch('/api/'+path+'?t='+encodeURIComponent(T), body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});
  if(!r.ok){ document.getElementById('status').textContent='error '+r.status; return null; }
  return r.json();
}
function targets(){ return allMode ? 'all' : [...sel]; }
function send(cmd, what){ if(!allMode && sel.size===0){ alert('Pick a lantern or All'); return;} api('set', Object.assign({targets:targets(), what:what||cmd.kind}, cmd)); }
function sendWhite(){ const w=+document.getElementById('white').value; send({kind:'white',w:w},'white '+w); }
function sendRGB(force){ const [r,g,b]=scaled(); send({kind:'rgb',r,g,b},'rgb('+r+','+g+','+b+')'); }
function scaled(){ const v=+document.getElementById('briSl').value/100; return rgb.map(x=>Math.round(x*v)); }
function hsv2rgb(h,s,v){ let c=v*s,x=c*(1-Math.abs((h/60)%2-1)),m=v-c,r,g,b;
  if(h<60){r=c;g=x;b=0}else if(h<120){r=x;g=c;b=0}else if(h<180){r=0;g=c;b=x}else if(h<240){r=0;g=x;b=c}else if(h<300){r=x;g=0;b=c}else{r=c;g=0;b=x}
  return [Math.round((r+m)*255),Math.round((g+m)*255),Math.round((b+m)*255)]; }

const cv=document.getElementById('wheel'), cx=cv.getContext('2d'), R=cv.width/2;
function drawWheel(){ const img=cx.createImageData(cv.width,cv.height); const d=img.data;
  for(let y=0;y<cv.height;y++)for(let x=0;x<cv.width;x++){ const dx=x-R,dy=y-R,dist=Math.hypot(dx,dy); const i=(y*cv.width+x)*4;
    if(dist>R){d[i+3]=0;continue;} let h=(Math.atan2(dy,dx)*180/Math.PI+360)%360; const [r,g,b]=hsv2rgb(h,Math.min(1,dist/R),1); d[i]=r;d[i+1]=g;d[i+2]=b;d[i+3]=255; }
  cx.putImageData(img,0,0);
  const a=hsv.h*Math.PI/180, px=R+Math.cos(a)*hsv.s*R, py=R+Math.sin(a)*hsv.s*R;
  cx.beginPath();cx.arc(px,py,9,0,7);cx.lineWidth=3;cx.strokeStyle='#fff';cx.stroke();cx.lineWidth=1;cx.strokeStyle='#000';cx.stroke(); }
function pick(e){ const b=cv.getBoundingClientRect(); const x=(e.clientX-b.left)*cv.width/b.width-R, y=(e.clientY-b.top)*cv.height/b.height-R;
  hsv.h=(Math.atan2(y,x)*180/Math.PI+360)%360; hsv.s=Math.min(1,Math.hypot(x,y)/R); rgb=hsv2rgb(hsv.h,hsv.s,1); drawWheel(); showCur(); }
let dragging=false, lastLive=0;
cv.addEventListener('pointerdown',e=>{dragging=true;cv.setPointerCapture(e.pointerId);pick(e);});
cv.addEventListener('pointermove',e=>{ if(!dragging)return; pick(e); if(document.getElementById('live').checked && Date.now()-lastLive>400){lastLive=Date.now();sendRGB();} });
cv.addEventListener('pointerup',e=>{ if(!dragging)return; dragging=false; pick(e); sendRGB(true); });
document.getElementById('briSl').addEventListener('input',()=>{document.getElementById('bri').textContent=document.getElementById('briSl').value; showCur();});
document.getElementById('briSl').addEventListener('change',()=>sendRGB(true));
document.getElementById('white').addEventListener('input',()=>document.getElementById('wv').textContent=document.getElementById('white').value);
function showCur(){ const [r,g,b]=scaled(); document.getElementById('curSw').style.background=`rgb(${r},${g},${b})`; document.getElementById('curTxt').textContent=`rgb(${r},${g},${b})`; }

function bars(r){ if(r==null) return '----'; const n=r>-70?4:r>-80?3:r>-90?2:1; return '█'.repeat(n)+'░'.repeat(4-n)+' '+r+' dBm'; }
function render(){
  const c=document.getElementById('chips'); c.innerHTML='';
  const all=document.createElement('div'); all.className='chip'+(allMode?' sel':''); all.innerHTML='<div class="nm">All lanterns</div><div class="st">send to every lantern in range</div>';
  all.onclick=()=>{allMode=true;sel.clear();render();}; c.appendChild(all);
  for(const l of S.lanterns){ const d=document.createElement('div'); d.className='chip'+(sel.has(l.mac)&&!allMode?' sel':'')+(l.inRange?'':' off');
    const dot=l.error&&!l.connected?'bad':l.busy?'busy':l.connected?'on':'';
    d.innerHTML=`<div class="nm"><span>${l.label}</span><span class="dot ${dot}"></span></div><div class="bars">${l.inRange?bars(l.rssi):'not in range'}</div><div class="st">${l.connected?'linked':'idle'} · ${l.state}${l.error&&!l.connected?' · '+l.error:''}</div>`;
    d.onclick=()=>{ allMode=false; sel.has(l.mac)?sel.delete(l.mac):sel.add(l.mac); render(); };
    d.oncontextmenu=e=>{e.preventDefault(); const n=prompt('Name this lantern ('+l.mac+')', l.label); if(n!=null) api('label',{mac:l.mac,label:n});};
    c.appendChild(d); }
  const sc=document.getElementById('scenes'); sc.innerHTML='';
  for(let i=1;i<=9;i++){ const b=document.createElement('button'); b.textContent=S.scenes[i]||('Scene '+i);
    b.onclick=()=>send({kind:'scene',n:i},'scene '+i+' '+(S.scenes[i]||'')); b.oncontextmenu=e=>{e.preventDefault(); const n=prompt('Name for scene '+i, S.scenes[i]||''); if(n!=null) api('label',{scene:i,label:n});}; sc.appendChild(b); }
  const pr=document.getElementById('presets'); pr.innerHTML='';
  for(const p of BUILTIN.concat(S.presets)){ const b=document.createElement('button');
    if(p.kind==='rgb'){ b.innerHTML=`<span style="display:inline-block;width:14px;height:14px;border-radius:4px;vertical-align:-2px;margin-right:6px;background:rgb(${p.r},${p.g},${p.b})"></span>`+p.n; } else b.textContent=p.n;
    b.onclick=()=>{ if(p.kind==='rgb') send({kind:'rgb',r:p.r,g:p.g,b:p.b},p.n); else send({kind:'white',w:p.w},p.n); };
    if(S.presets.includes(p)) b.oncontextmenu=e=>{e.preventDefault(); if(confirm('Delete preset '+p.n+'?')) api('preset',{del:p.n});};
    pr.appendChild(b); }
  const lg=document.getElementById('log'); lg.innerHTML=S.log.slice().reverse().map(x=>`<div class="${x.ok?'':'bad'}">${x.t} ${x.msg}</div>`).join('');
  const inr=S.lanterns.filter(l=>l.inRange).length, exp=S.expected||0;
  let st=S.scanning?'scanning...':(exp?inr+' of '+exp+' lanterns in range':inr+' lantern'+(inr===1?'':'s')+' in range');
  if(!S.scanning && (inr===0 || (exp && inr<exp))) st+=' - move closer and Rescan';
  document.getElementById('status').textContent=st;
}
function savePreset(){ const n=prompt('Preset name'); if(!n) return; const [r,g,b]=scaled(); api('preset',{add:{n:n,kind:'rgb',r:r,g:g,b:b}}); }
async function quitApp(){ if(!confirm('Disconnect from the lanterns and close the app?')) return; await api('quit'); document.body.innerHTML='<h1>Closed. You can shut this tab.</h1>'; }
async function poll(){ const s=await api('state'); if(s){S=s;render();} setTimeout(poll,1000); }
drawWheel(); showCur(); poll();
</script></body></html>
"""


# -------------------------------------------------------------------- http --
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_a):
        pass  # no per-request lines on stderr: the page address carries the access token

    def _auth(self):
        q = parse_qs(urlparse(self.path).query)
        ok = secrets.compare_digest(q.get("t", [""])[0], TOKEN)
        if not ok:
            self.send_response(403)
            self.end_headers()
        return ok

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path
        if not self._auth():
            return
        if path == "/":
            body = HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif path == "/api/state":
            self._json(APP.snapshot())
        elif path == "/api/scan":
            run_async(APP.fleet.scan(6))
            self._json({"ok": True})
        elif path == "/api/quit":
            run_async(APP.fleet.close()).result(timeout=15)
            self._json({"ok": True})
            threading.Thread(target=lambda: (time.sleep(0.5), os._exit(0)), daemon=True).start()
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        if not self._auth():
            return
        path = urlparse(self.path).path
        n = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(n) or b"{}")
        try:
            if path == "/api/set":
                APP.apply(body.get("targets", "all"), body, body.get("what", body.get("kind")))
            elif path == "/api/label":
                if "mac" in body:
                    APP.cfg["labels"][body["mac"].upper()] = body.get("label", "").strip()
                elif "scene" in body:
                    APP.cfg["scenes"][str(int(body["scene"]))] = body.get("label", "").strip()
                save_cfg(APP.cfg)
            elif path == "/api/preset":
                if "add" in body:
                    a = body["add"]
                    APP.cfg["presets"] = [p for p in APP.cfg["presets"] if p["n"] != a["n"]] + [a]
                if "del" in body:
                    APP.cfg["presets"] = [p for p in APP.cfg["presets"] if p["n"] != body["del"]]
                save_cfg(APP.cfg)
            else:
                return self._json({"error": "not found"}, 404)
            self._json({"ok": True})
        except Exception as e:  # noqa: BLE001
            logging.getLogger("sklight").exception("request failed")
            self._json({"error": str(e)}, 500)


def ble_thread(ready):
    async def main():
        await APP.fleet.start(8)
        ready.set()
        while True:
            await asyncio.sleep(3600)

    asyncio.run(main())


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=0, help="fixed port (default: pick a free one)")
    ap.add_argument("--no-browser", action="store_true", help="print the URL instead of opening a browser")
    a = ap.parse_args()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[logging.FileHandler(LOG_PATH, encoding="utf-8"), logging.StreamHandler(sys.stdout)],
    )
    log = logging.getLogger("sklight")

    ready = threading.Event()
    threading.Thread(target=ble_thread, args=(ready,), daemon=True).start()
    if not ready.wait(10):
        log.error("Bluetooth loop did not start - is Bluetooth on?")
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    url = f"http://127.0.0.1:{srv.server_address[1]}/?t={TOKEN}"
    log.info("UI at %s  (log: %s)", url, LOG_PATH)
    print(f"\n  SKLight UI:  {url}\n  Close this window or press Ctrl-C to quit.\n")
    if not a.no_browser:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass  # Ctrl-C is the normal way to stop the UI
    finally:
        try:
            run_async(APP.fleet.close()).result(timeout=10)
        except Exception as e:  # noqa: BLE001
            logging.getLogger("sklight").debug("closing the lantern sessions at exit failed: %s", e)


if __name__ == "__main__":
    main()

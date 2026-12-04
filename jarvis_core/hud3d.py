"""Optional 3D HUD for Jarvis, served locally on localhost only.

The existing Tkinter arc-reactor HUD remains the default lightweight fallback.
This module adds a browser-based 3D view (WebGL via Three.js) when available.
If Three.js cannot load, the page falls back to a 2D canvas and says so
honestly.  No telemetry leaves this PC; the browser talks only to 127.0.0.1.
"""
from __future__ import annotations

import json
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import core

DEFAULT_PORT = 8767
_SERVER = None
_LOCK = threading.RLock()


def _state() -> dict:
    state = "idle"
    try:
        if core._event_set("stop_flag"):
            state = "error"
        elif core._event_set("main_busy"):
            state = "thinking"
        elif core._event_set("speaking"):
            state = "speaking"
        elif core._event_set("is_awake"):
            state = "listening"
    except Exception:
        pass
    mission = ""
    try:
        from . import agent
        mission = agent.active_mission_text()
    except Exception:
        pass
    sensors = {}
    try:
        from . import sensors as pc_sensors
        for row in pc_sensors.read_all():
            if row.get("available") and row.get("key") in ("cpu", "memory", "disk"):
                sensors[row["key"]] = row.get("value")
    except Exception:
        pass
    robotics = ""
    try:
        from . import robotics
        robotics = robotics.controller().status_text()
    except Exception:
        pass
    return {
        "ok": True,
        "state": state,
        "time": core.now_str(),
        "mission": mission,
        "sensors": sensors,
        "robotics": robotics,
        "simulated": "SIMULATED" in robotics.upper(),
    }


_HTML = r"""<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>J.A.R.V.I.S. 3D HUD</title>
<style>
body{margin:0;background:#02070b;color:#bff7ff;font-family:Consolas,Segoe UI,sans-serif;overflow:hidden}
#overlay{position:fixed;left:16px;top:16px;z-index:5;background:rgba(0,20,30,.55);padding:12px 14px;border:1px solid #0af3;backdrop-filter:blur(4px);max-width:420px}
h1{margin:0 0 6px;font-size:20px;letter-spacing:.08em} .muted{color:#7fb6c2;font-size:12px}
#status{margin-top:8px;font-size:14px} #meta{margin-top:8px;font-size:12px;white-space:pre-wrap;color:#9fd}
#fallback{position:fixed;right:16px;bottom:16px;z-index:5;font-size:12px;color:#ffda7a;background:rgba(30,20,0,.55);padding:8px 10px;border:1px solid #fa3;display:none}
canvas{display:block}
</style></head><body>
<div id="overlay"><h1>J.A.R.V.I.S. // 3D HUD</h1>
<div class="muted">Localhost only. No cloud telemetry. Existing Tkinter HUD remains available.</div>
<div id="status">STATE: ...</div><div id="meta"></div></div>
<div id="fallback"></div>
<canvas id="c"></canvas>
<script>
const S={state:'idle',time:'',mission:'',sensors:{},robotics:'',simulated:false};
const COLORS={idle:0x00e5ff,listening:0x00ffd0,thinking:0xffc107,speaking:0xeafcff,error:0xff5252};
async function poll(){try{const r=await fetch('/state.json',{cache:'no-store'}); if(r.ok) Object.assign(S,await r.json());}catch(e){} 
 document.getElementById('status').textContent='STATE: '+String(S.state||'idle').toUpperCase();
 const m=[]; if(S.time) m.push(S.time); if(S.mission) m.push('Mission: '+S.mission);
 const sen=S.sensors||{}; ['cpu','memory','disk'].forEach(k=>{if(sen[k]!=null) m.push(k.toUpperCase()+': '+sen[k]+'%');});
 if(S.robotics) m.push((S.simulated?'SIMULATED ':'')+'Robotics: '+S.robotics);
 document.getElementById('meta').textContent=m.join('\n'); }
setInterval(poll,1000); poll();
function fallback2D(reason){document.getElementById('fallback').style.display='block';document.getElementById('fallback').textContent='2D fallback: '+reason; const cv=document.getElementById('c'); const ctx=cv.getContext('2d'); let t=0; function resize(){cv.width=innerWidth; cv.height=innerHeight;} addEventListener('resize',resize); resize(); function draw(){t+=0.02; ctx.fillStyle='#02070b'; ctx.fillRect(0,0,cv.width,cv.height); const cx=cv.width*0.62, cy=cv.height*0.52; const col=['#00e5ff','#00ffd0','#ffc107','#eafcff','#ff5252'][['idle','listening','thinking','speaking','error'].indexOf(S.state)]||'#00e5ff'; for(let i=0;i<5;i++){ctx.beginPath(); ctx.strokeStyle=col; ctx.globalAlpha=0.15+i*0.1; ctx.lineWidth=2; ctx.arc(cx,cy,60+i*28,t*i*0.3,t*i*0.3+Math.PI*1.3); ctx.stroke();} ctx.globalAlpha=1; ctx.beginPath(); ctx.fillStyle=col; ctx.arc(cx,cy,34+Math.sin(t*2)*4,0,Math.PI*2); ctx.fill(); requestAnimationFrame(draw);} draw();}
function start3D(){if(!window.THREE){fallback2D('Three.js unavailable; showing lightweight 2D HUD.'); return;} try{
 const scene=new THREE.Scene(); scene.fog=new THREE.FogExp2(0x02070b,0.03);
 const camera=new THREE.PerspectiveCamera(55,innerWidth/innerHeight,0.1,100); camera.position.set(0,1.2,5.2);
 const renderer=new THREE.WebGLRenderer({canvas:document.getElementById('c'),antialias:true,alpha:false}); renderer.setSize(innerWidth,innerHeight); renderer.setPixelRatio(Math.min(devicePixelRatio,2));
 scene.add(new THREE.AmbientLight(0x88ccff,0.8)); const p=new THREE.PointLight(0x00e5ff,2,30); p.position.set(0,2,2); scene.add(p);
 const coreMat=new THREE.MeshStandardMaterial({color:0x00e5ff,emissive:0x003344,metalness:0.4,roughness:0.2});
 const coreMesh=new THREE.Mesh(new THREE.SphereGeometry(0.7,48,48),coreMat); scene.add(coreMesh);
 const rings=[]; for(let i=0;i<4;i++){const r=new THREE.Mesh(new THREE.TorusGeometry(1.1+i*0.35,0.03,16,120),new THREE.MeshBasicMaterial({color:0x00e5ff,transparent:true,opacity:0.55-i*0.08})); r.rotation.x=Math.PI/2+i*0.25; scene.add(r); rings.push(r);} 
 const grid=new THREE.GridHelper(20,20,0x003344,0x001722); grid.position.y=-1.8; scene.add(grid);
 let drag=false,px=0,py=0,rx=0.4,ry=0; addEventListener('mousedown',e=>{drag=true;px=e.clientX;py=e.clientY;}); addEventListener('mouseup',()=>drag=false); addEventListener('mousemove',e=>{if(!drag)return; ry+=(e.clientX-px)*0.005; rx+=(e.clientY-py)*0.005; rx=Math.max(-1.2,Math.min(1.2,rx)); px=e.clientX; py=e.clientY;});
 addEventListener('wheel',e=>{camera.position.z=Math.max(3,Math.min(9,camera.position.z+e.deltaY*0.003));});
 addEventListener('resize',()=>{camera.aspect=innerWidth/innerHeight; camera.updateProjectionMatrix(); renderer.setSize(innerWidth,innerHeight);});
 let t=0; function anim(){requestAnimationFrame(anim); t+=0.01; const c=new THREE.Color(COLORS[S.state]||0x00e5ff); coreMat.color.lerp(c,0.05); coreMat.emissive.lerp(c.clone().multiplyScalar(0.25),0.05); p.color.lerp(c,0.05);
 coreMesh.scale.setScalar(1+Math.sin(t*2)*0.04); rings.forEach((r,i)=>{r.rotation.z+=0.004*(i+1); r.rotation.x+=0.001*(i%2?1:-1); r.material.color.lerp(c,0.03);});
 scene.rotation.y=ry+t*0.08; scene.rotation.x=rx; renderer.render(scene,camera);} anim();
} catch(e){ fallback2D('WebGL failed: '+e); }
}
const s=document.createElement('script'); s.src='https://unpkg.com/three@0.160.0/build/three.min.js'; s.onload=start3D; s.onerror=()=>fallback2D('Three.js could not be loaded; showing lightweight 2D HUD.'); document.head.appendChild(s);
</script></body></html>"""


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        core.log("hud3d: " + (fmt % args))

    def do_GET(self):  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/state.json":
            body = json.dumps(_state()).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
        elif path in ("/", "/index.html"):
            body = _HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
        else:
            body = b"not found"
            self.send_response(404)
            self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def status() -> dict:
    with _LOCK:
        running = _SERVER is not None
        port = _SERVER.server_address[1] if running else DEFAULT_PORT
    return {"running": running, "port": port,
            "url": f"http://127.0.0.1:{port}/"}


def start(open_browser: bool = False) -> str:
    global _SERVER
    with _LOCK:
        if _SERVER is not None:
            url = status()["url"]
            if open_browser:
                webbrowser.open(url)
            return f"3D HUD already running at {url} (localhost only)."
        try:
            server = ThreadingHTTPServer(("127.0.0.1", DEFAULT_PORT), _Handler)
        except Exception as exc:
            return f"Could not start 3D HUD on 127.0.0.1:{DEFAULT_PORT}: {core.truncate(str(exc), 160)}"
        _SERVER = server
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.25},
                         daemon=True, name="jarvis-hud3d").start()
    url = status()["url"]
    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    return ("3D HUD running at " + url +
            " (localhost only). It uses WebGL when Three.js loads; otherwise it "
            "falls back to a 2D canvas. The Tkinter HUD still works.")


def stop() -> str:
    global _SERVER
    with _LOCK:
        server = _SERVER
        _SERVER = None
    if server is None:
        return "3D HUD is not running."
    try:
        server.shutdown()
        server.server_close()
    except Exception as exc:
        return f"Could not stop 3D HUD cleanly: {core.truncate(str(exc), 160)}"
    return "3D HUD stopped."


def hud3d_operation(action: str = "status") -> str:
    a = (action or "status").strip().lower()
    if a in ("start", "open", "on", "show"):
        return start(open_browser=True)
    if a in ("stop", "off", "close"):
        return stop()
    if a in ("status", "info"):
        s = status()
        return (f"3D HUD {'running' if s['running'] else 'stopped'} at {s['url']}."
                " Tkinter HUD remains the lightweight fallback.")
    return "Unknown 3D HUD action. Use open, stop or status."

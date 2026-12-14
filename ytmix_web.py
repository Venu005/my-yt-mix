#!/usr/bin/env python3
"""ytmix web — a phone-friendly page for downloading YouTube Mixes.

Run on your Mac:   python3 ytmix_web.py
Then open the printed "Phone:" link on your phone (same Wi-Fi).

Only the standard library + yt-dlp + ffmpeg are needed.
Files are kept on the Mac in ~/Music/YouTube Mixes and can be pulled to the
phone one by one or as a single .zip.
"""
import argparse
import html
import json
import os
import secrets
import socket
import subprocess
import threading
import time
import uuid
import zipfile
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

OUT_ROOT = Path.home() / "Music" / "YouTube Mixes"
TOKEN = ""            # set in main(); guards the page from others on the Wi-Fi
JOBS: dict[str, dict] = {}
BROWSERS = ("", "brave", "chrome", "safari", "firefox", "edge")
LOCK = threading.Lock()


# ---------------------------------------------------------------- downloading
def normalise(url: str, cookies: str) -> tuple[str, str]:
    """Return (url to fetch, note for the user)."""
    q = parse_qs(urlparse(url).query)
    lst, vid = q.get("list", [""])[0], q.get("v", [""])[0]
    if not lst:
        raise ValueError("That link has no playlist in it (no 'list=' part). "
                         "Open the Mix, tap a song in it, and copy that link.")
    if lst.startswith("RD") and len(lst) == 13 and not vid:
        vid = lst[2:]
    if lst.startswith("RDMM") and not cookies:
        # "My Mix" is personal and needs a login; use the song's own Mix instead.
        if not vid:
            raise ValueError("This is your personal My Mix. Turn on "
                             "'Use my YouTube account' so it can open it.")
        return (f"https://www.youtube.com/watch?v={vid}&list=RD{vid}",
                "This was your personal My Mix, which needs your login. Showing this "
                "song's Mix instead; turn on 'Use my YouTube account' to get your own.")
    return (f"https://www.youtube.com/watch?v={vid}&list={lst}" if vid else url), ""


def list_mix(url: str, limit: int, cookies: str) -> dict:
    cmd = ["yt-dlp", url, "--flat-playlist", "--yes-playlist", "--lazy-playlist",
           "--playlist-items", f"1:{limit}",
           "--print", "%(playlist_title|Mix)s\t%(id)s\t%(duration|0)s\t%(channel,uploader|)s\t%(title)s"]
    if cookies:
        cmd += ["--cookies-from-browser", cookies]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    songs, title, seen = [], "Mix", set()
    for line in r.stdout.splitlines():
        parts = line.split("\t", 4)
        if len(parts) < 5 or parts[1] in seen:
            continue
        seen.add(parts[1])
        title = parts[0]
        dur = int(float(parts[2])) if parts[2].replace(".", "").isdigit() else 0
        songs.append({"id": parts[1], "duration": dur, "channel": parts[3], "title": parts[4]})
    if len(songs) <= 1:
        err = next((l for l in r.stderr.splitlines() if "ERROR" in l or "Unable" in l), "")
        raise ValueError("Couldn't read a mix from that link. " + err[:200])
    return {"title": title, "songs": songs}


def run_job(job: dict) -> None:
    folder = "".join(c for c in job["title"] if c not in '/\\:*?"<>|').strip() or "Mix"
    cmd = [
        "yt-dlp", *[f"https://www.youtube.com/watch?v={i}" for i in job["ids"]],
        "--no-playlist", "--ignore-errors", "--no-overwrites",
        "--embed-metadata", "--embed-thumbnail",
        "-o", str(OUT_ROOT / folder / "%(title)s.%(ext)s"),
        "--print", "before_dl:START\t%(id)s\t%(title)s",
        "--print", "after_move:DONE\t%(filepath)s",
        "--progress", "--newline",
        "--progress-template", "download:PROG\t%(progress._percent_str)s",
    ]
    if job["video"]:
        cmd += ["-f", "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b",
                "--merge-output-format", "mp4"]
    else:
        cmd += ["-x", "--audio-format", "mp3", "--audio-quality", "0"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, bufsize=1)
    job["proc"] = proc
    for line in proc.stdout:
        line = line.rstrip("\n")
        parts = line.split("\t")
        with LOCK:
            if parts[0] == "START" and len(parts) >= 3:
                job["current"] = parts[2]
                job["percent"] = "0%"
            elif parts[0] == "PROG" and len(parts) >= 2:
                job["percent"] = parts[1].strip()
            elif parts[0] == "DONE" and len(parts) >= 2:
                job["files"].append(parts[1])
                job["current"], job["percent"] = "", ""
            elif line.startswith("ERROR"):
                job["errors"].append(line[:300])
    proc.wait()
    with LOCK:
        if job["state"] != "cancelled":
            job["state"] = "done"
        job["current"], job["percent"] = "", ""


# ---------------------------------------------------------------- web
PAGE = r"""<!doctype html>
<html lang="en"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="theme-color" content="#111">
<title>Mix Downloader</title>
<style>
 :root{color-scheme:light dark;--bg:#f4f4f5;--card:#fff;--ink:#111;--mute:#71717a;--acc:#e11d48;--line:#e4e4e7}
 @media (prefers-color-scheme:dark){:root{--bg:#09090b;--card:#18181b;--ink:#fafafa;--mute:#a1a1aa;--line:#27272a}}
 *{box-sizing:border-box}
 body{margin:0;font:16px/1.4 -apple-system,system-ui,sans-serif;background:var(--bg);color:var(--ink);
      padding:max(16px,env(safe-area-inset-top)) 16px 110px}
 main{max-width:620px;margin:auto}
 h1{font-size:22px;margin:4px 0 16px} h2{font-size:18px;margin:0}
 .card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px;margin-bottom:14px}
 label.l{display:block;font-size:13px;color:var(--mute);margin:0 0 6px}
 input[type=url],input[type=number],select{width:100%;font:inherit;padding:12px;border-radius:10px;
      border:1px solid var(--line);background:var(--bg);color:var(--ink)}
 .row{display:flex;gap:10px;margin-top:12px;align-items:end}.row>div{flex:1}
 button{width:100%;font:600 16px/1 inherit;padding:14px;border:0;border-radius:10px;margin-top:14px;
      background:var(--acc);color:#fff;cursor:pointer}
 button.ghost{background:transparent;color:var(--acc);border:1px solid var(--acc)}
 button.small{width:auto;padding:8px 12px;margin:0;font-size:14px}
 button:disabled{opacity:.5}
 .err{color:var(--acc);font-size:14px;margin-top:8px;white-space:pre-wrap}
 .note{font-size:14px;background:color-mix(in srgb,var(--acc) 10%,transparent);border-radius:10px;padding:10px;margin-top:10px}
 .bar{height:6px;background:var(--line);border-radius:3px;overflow:hidden;margin:8px 0}
 .bar i{display:block;height:100%;background:var(--acc);width:0;transition:width .3s}
 .mute{color:var(--mute);font-size:13px}
 .yt{display:flex;gap:10px;align-items:center;padding:12px;border-radius:10px;background:var(--bg);margin-top:12px}
 .yt .t{flex:1;font-size:14px}
 .sw{position:relative;width:46px;height:28px;flex:none}
 .sw input{opacity:0;width:0;height:0}
 .sw span{position:absolute;inset:0;background:var(--line);border-radius:14px;transition:.2s}
 .sw span:before{content:"";position:absolute;width:22px;height:22px;left:3px;top:3px;background:#fff;border-radius:50%;transition:.2s}
 .sw input:checked+span{background:var(--acc)} .sw input:checked+span:before{transform:translateX(18px)}
 .head{display:flex;gap:8px;align-items:center;justify-content:space-between;flex-wrap:wrap}
 a{color:var(--acc)}
 ul{list-style:none;padding:0;margin:10px 0 0}
 li{padding:8px 0;border-top:1px solid var(--line);display:flex;gap:10px;align-items:center}
 li label{display:flex;gap:10px;align-items:center;flex:1;min-width:0;cursor:pointer}
 li input[type=checkbox]{width:22px;height:22px;accent-color:var(--acc);flex:none}
 li img{width:72px;height:40px;object-fit:cover;border-radius:6px;flex:none;background:var(--line)}
 .tt{min-width:0;flex:1}
 .tt b{display:block;font-weight:500;font-size:14px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
 li a.play{font-size:20px;text-decoration:none;flex:none;padding:4px}
 li a.save{font-weight:600;text-decoration:none;font-size:14px;flex:none}
 li span.f{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:14px}
 a.btn{display:block;text-align:center;text-decoration:none;font-weight:600;padding:14px;border-radius:10px;
      background:var(--acc);color:#fff;margin-top:12px}
 .dock{position:fixed;left:0;right:0;bottom:0;background:var(--card);border-top:1px solid var(--line);
      padding:10px 16px max(10px,env(safe-area-inset-bottom));display:none}
 .dock .in{max-width:620px;margin:auto;display:flex;gap:10px;align-items:center}
 .dock select{width:auto} .dock button{margin:0;flex:1}
</style></head><body><main>
<h1>🎵 YouTube Mix Downloader</h1>
<div class="card">
 <label class="l" for="url">Paste a Mix link</label>
 <input id="url" type="url" inputmode="url" placeholder="https://www.youtube.com/watch?v=…&list=RD…" autocomplete="off">
 <div class="yt">
  <div class="t"><b>Use my YouTube account</b><div class="mute">Uses the YouTube login in a browser on the Mac. Needed for your personal “My Mix”.</div></div>
  <label class="sw"><input type="checkbox" id="acct"><span></span></label>
 </div>
 <div class="row" id="brow" style="display:none"><div><label class="l" for="ck">Browser you're signed in to YouTube with (on the Mac)</label>
  <select id="ck"><option>brave</option><option>chrome</option><option>safari</option><option>firefox</option><option>edge</option></select></div></div>
 <div class="row"><div><label class="l" for="n">How many songs to show</label><input id="n" type="number" min="1" max="200" value="25"></div></div>
 <button id="show">Show songs</button>
 <div id="err" class="err"></div>
</div>
<div id="pick"></div>
<div id="jobs"></div>
</main>
<div class="dock" id="dock"><div class="in">
 <select id="fmt"><option value="mp3">MP3</option><option value="mp4">MP4</option></select>
 <button id="dl">Download</button>
</div></div>
<script>
const $=s=>document.querySelector(s);
const api=(p,o)=>fetch(p,o).then(async r=>{const j=await r.json();if(!r.ok)throw new Error(j.error||r.status);return j});
const esc=s=>String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const mmss=s=>s?`${Math.floor(s/60)}:${String(s%60).padStart(2,'0')}`:'';
// remember the account setting
$('#acct').checked=localStorage.acct==='1'; $('#ck').value=localStorage.ck||'brave';
const syncAcct=()=>{$('#brow').style.display=$('#acct').checked?'':'none';localStorage.acct=$('#acct').checked?'1':'0';localStorage.ck=$('#ck').value};
$('#acct').onchange=syncAcct; $('#ck').onchange=syncAcct; syncAcct();
$('#url').addEventListener('focus',async()=>{
  if($('#url').value)return;
  try{const t=await navigator.clipboard.readText(); if(/youtu/.test(t)) $('#url').value=t.trim();}catch(e){}
});
let mix=null;
$('#show').onclick=async()=>{
  $('#err').textContent='';$('#show').disabled=true;$('#show').textContent='Loading songs…';
  try{
    mix=await api('api/list',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({url:$('#url').value.trim(),limit:+$('#n').value||25,cookies:$('#acct').checked?$('#ck').value:''})});
    drawPick();
  }catch(e){$('#err').textContent=e.message}
  $('#show').disabled=false;$('#show').textContent='Show songs';
};
function drawPick(){
  if(!mix){$('#pick').innerHTML='';$('#dock').style.display='none';return}
  $('#pick').innerHTML=`<div class="card">
    <div class="head"><h2>${esc(mix.title)}</h2>
      <a href="${esc(mix.url)}" target="_blank" rel="noopener">Open in YouTube ↗</a></div>
    ${mix.note?`<div class="note">${esc(mix.note)}</div>`:''}
    <div class="head" style="margin-top:10px"><span class="mute">${mix.songs.length} songs · tap to pick, ▶ to preview</span>
      <span><button class="small ghost" id="all">All</button> <button class="small ghost" id="none">None</button></span></div>
    <ul>${mix.songs.map(s=>`<li><label><input type="checkbox" value="${esc(s.id)}" checked>
      <img loading="lazy" src="https://i.ytimg.com/vi/${esc(s.id)}/mqdefault.jpg" alt="">
      <span class="tt"><b>${esc(s.title)}</b><span class="mute">${esc(s.channel)}${s.duration?' · '+mmss(s.duration):''}</span></span></label>
      <a class="play" href="https://www.youtube.com/watch?v=${esc(s.id)}" target="_blank" rel="noopener" title="Play on YouTube">▶</a></li>`).join('')}</ul></div>`;
  $('#all').onclick=()=>{document.querySelectorAll('#pick input').forEach(c=>c.checked=true);count()};
  $('#none').onclick=()=>{document.querySelectorAll('#pick input').forEach(c=>c.checked=false);count()};
  $('#pick').onchange=count; $('#dock').style.display='block'; count();
}
const chosen=()=>[...document.querySelectorAll('#pick input:checked')].map(c=>c.value);
function count(){const n=chosen().length;$('#dl').disabled=!n;$('#dl').textContent=n?`Download ${n} song${n>1?'s':''}`:'Pick some songs'}
$('#dl').onclick=async()=>{
  $('#dl').disabled=true;
  try{
    await api('api/jobs',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({ids:chosen(),title:mix.title,video:$('#fmt').value==='mp4'})});
    mix=null;drawPick();refresh();window.scrollTo({top:0,behavior:'smooth'});
  }catch(e){alert(e.message);count()}
};
async function refresh(){
  let jobs; try{jobs=await api('api/jobs')}catch(e){return}
  $('#jobs').innerHTML=jobs.map(j=>{
    const pct=parseFloat(j.percent)||0, running=j.state==='running';
    const files=j.files.map((f,i)=>`<li><span class="f">${esc(f)}</span><a class="save" href="file/${j.id}/${i}">Save</a></li>`).join('');
    return `<div class="card">
      <div><b>${esc(j.title)}</b></div>
      <div class="mute">${running?'Downloading…':j.state==='done'?'Finished':'Stopped'} · ${j.files.length}/${j.ids.length} ${j.video?'videos':'songs'}</div>
      ${running?`<div class="mute">${esc(j.current||'Starting…')}</div><div class="bar"><i style="width:${pct}%"></i></div>`:''}
      ${j.errors.length?`<div class="err">${j.errors.length} couldn't be downloaded (unavailable)</div>`:''}
      ${j.files.length?`<a class="btn" href="zip/${j.id}">Save all as .zip</a><ul>${files}</ul>`:''}
      ${running?`<button class="ghost" onclick="api('api/jobs/${j.id}/cancel',{method:'POST'}).then(refresh)">Stop</button>`:''}
    </div>`}).join('');
}
refresh(); setInterval(refresh,1500);
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):  # keep the terminal quiet
        pass

    # --- helpers
    def _authed(self) -> bool:
        q = parse_qs(urlparse(self.path).query)
        if q.get("k", [""])[0] == TOKEN:
            return True
        c = SimpleCookie(self.headers.get("Cookie", ""))
        return "k" in c and secrets.compare_digest(c["k"].value, TOKEN)

    def _send(self, code, body: bytes, ctype="application/json", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj).encode())

    def _file(self, path: Path, name: str, ctype: str):
        size = path.stat().st_size
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(size))
        self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quote(name)}")
        self.end_headers()
        with open(path, "rb") as f:
            while chunk := f.read(1 << 20):
                self.wfile.write(chunk)

    def _job(self, jid):
        with LOCK:
            return JOBS.get(jid)

    # --- routes
    def do_GET(self):
        if not self._authed():
            return self._send(403, b"Open the full link shown on the Mac (it has ?k=...)", "text/plain")
        path = urlparse(self.path).path.strip("/").split("/")
        if path == [""]:
            return self._send(200, PAGE.encode(), "text/html; charset=utf-8",
                              {"Set-Cookie": f"k={TOKEN}; Path=/; Max-Age=31536000; SameSite=Lax"})
        if path == ["api", "jobs"]:
            with LOCK:
                out = [{k: (([Path(f).name for f in v]) if k == "files" else v)
                        for k, v in j.items() if k != "proc"}
                       for j in sorted(JOBS.values(), key=lambda j: -j["created"])]
            return self._json(out)
        if len(path) == 3 and path[0] == "file":
            job = self._job(path[1])
            try:
                f = Path(job["files"][int(path[2])])
            except (TypeError, ValueError, IndexError):
                return self._json({"error": "not found"}, 404)
            ctype = "video/mp4" if f.suffix == ".mp4" else "audio/mpeg"
            return self._file(f, f.name, ctype)
        if len(path) == 2 and path[0] == "zip":
            job = self._job(path[1])
            if not job or not job["files"]:
                return self._json({"error": "not found"}, 404)
            zpath = OUT_ROOT / ".zips" / f"{job['id']}-{len(job['files'])}.zip"
            zpath.parent.mkdir(parents=True, exist_ok=True)
            if not zpath.exists():
                with zipfile.ZipFile(zpath, "w", zipfile.ZIP_STORED) as z:
                    for f in list(job["files"]):
                        z.write(f, Path(f).name)
            title = Path(job["files"][0]).parent.name or "mix"
            return self._file(zpath, f"{title}.zip", "application/zip")
        self._json({"error": "not found"}, 404)

    def do_POST(self):
        if not self._authed():
            return self._json({"error": "forbidden"}, 403)
        path = urlparse(self.path).path.strip("/").split("/")
        try:
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        except ValueError:
            return self._json({"error": "Bad request"}, 400)
        if path == ["api", "list"]:
            cookies = str(data.get("cookies", ""))
            if cookies not in BROWSERS:
                cookies = ""
            try:
                url, note = normalise(str(data.get("url", "")).strip(), cookies)
                limit = max(1, min(200, int(data.get("limit", 25))))
                mix = list_mix(url, limit, cookies)
            except subprocess.TimeoutExpired:
                return self._json({"error": "YouTube took too long. Try again."}, 504)
            except ValueError as e:
                msg = str(e)
                if cookies and ("cookie" in msg.lower() or "Operation not permitted" in msg):
                    msg += f"\n(Couldn't read the {cookies} login on the Mac.)"
                return self._json({"error": msg}, 400)
            return self._json({**mix, "url": url, "note": note})
        if path == ["api", "jobs"]:
            ids = [i for i in data.get("ids", []) if isinstance(i, str)
                   and len(i) == 11 and all(c.isalnum() or c in "-_" for c in i)]
            if not ids:
                return self._json({"error": "Pick at least one song."}, 400)
            job = {"id": uuid.uuid4().hex[:8], "ids": ids[:200],
                   "title": str(data.get("title") or "Mix")[:120],
                   "video": bool(data.get("video")),
                   "state": "running", "current": "", "percent": "", "files": [],
                   "errors": [], "created": time.time()}
            with LOCK:
                JOBS[job["id"]] = job
            threading.Thread(target=run_job, args=(job,), daemon=True).start()
            return self._json({"id": job["id"]})
        if len(path) == 4 and path[:2] == ["api", "jobs"] and path[3] == "cancel":
            job = self._job(path[2])
            if job and job.get("proc") and job["state"] == "running":
                job["state"] = "cancelled"
                job["proc"].terminate()
            return self._json({"ok": True})
        self._json({"error": "not found"}, 404)


def lan_ip() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))  # no packet is sent; just picks the Wi-Fi interface
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def tailscale_ip() -> str:
    """The Mac's Tailscale address (100.64.0.0/10), if Tailscale is connected."""
    try:
        out = subprocess.run(["ifconfig"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    for word in out.split():
        parts = word.split(".")
        if len(parts) == 4 and parts[0] == "100" and all(x.isdigit() for x in parts) \
                and 64 <= int(parts[1]) <= 127:
            return word
    return ""


def main():
    global TOKEN, OUT_ROOT
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("-o", "--out", default=str(OUT_ROOT))
    a = p.parse_args()
    OUT_ROOT = Path(a.out).expanduser()
    OUT_ROOT.mkdir(parents=True, exist_ok=True)

    tok_file = OUT_ROOT / ".web-token"
    if not tok_file.exists():
        tok_file.write_text(secrets.token_urlsafe(12))
        os.chmod(tok_file, 0o600)
    TOKEN = tok_file.read_text().strip()

    srv = ThreadingHTTPServer(("0.0.0.0", a.port), Handler)
    print(f"Saving to: {OUT_ROOT}")
    print(f"Mac:   http://localhost:{a.port}/?k={TOKEN}")
    print(f"Phone: http://{lan_ip()}:{a.port}/?k={TOKEN}   (same Wi-Fi)")
    ts = tailscale_ip()
    print(f"Anywhere: http://{ts}:{a.port}/?k={TOKEN}   (Tailscale)" if ts else
          "Anywhere: connect Tailscale on this Mac to get a link that works away from home")
    print("Ctrl+C to stop.", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""AutoCut - aplikasi berbasis browser.

Menjalankan server lokal di http://127.0.0.1:8765 dan membuka browser.
Semua pengaturan disimpan ke config.yaml (atau file lain lewat --config).
Server ini juga akan menjadi "mesin" untuk panel Premiere (Tahap 2).
"""
import os
import sys

# Dijalankan lewat pythonw (AutoCut.vbs, tanpa jendela hitam): tidak ada konsol, jadi semua
# pesan & error ditulis ke autocut_app.log di folder AutoCut.
HIDDEN = sys.stdout is None or "--hidden" in sys.argv
_log = None
if sys.stdout is None or sys.stderr is None:
    _logp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "autocut_app.log")
    try:                                   # jangan sampai log tumbuh tanpa batas
        if os.path.getsize(_logp) > 2_000_000:
            os.remove(_logp)
    except OSError:
        pass
    _log = open(_logp, "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stdout or _log
    sys.stderr = sys.stderr or _log

import argparse  # noqa: E402
import collections
import copy
import json
import re
import subprocess
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from autocut_lib import __version__  # noqa: E402
from autocut_lib.config import DEFAULTS, _merge  # noqa: E402

NO_WINDOW = 0x08000000 if os.name == "nt" else 0
IDLE_EXIT_SEC = 15 * 60      # mode tanpa jendela: keluar sendiri kalau browser ditutup selama ini
LAST_SEEN = time.time()
SERVER = None


def quit_server(delay=0.3):
    """Hentikan proses yang berjalan lalu matikan server (pengganti menutup jendela hitam)."""
    def _go():
        time.sleep(delay)
        try:
            JOB.stop()
        except Exception:
            pass
        if SERVER is not None:
            SERVER.shutdown()
    threading.Thread(target=_go, daemon=True).start()
CONFIG_PATH = os.path.join(HERE, "config.yaml")


class Job:
    def __init__(self):
        self.lock = threading.Lock()
        self.proc = None
        self.lines = []
        self.status = "idle"      # idle | running | done | error | stopped
        self.result = {}
        self.started = 0

    def start(self, extra_args):
        with self.lock:
            if self.status == "running":
                return False
            self.lines, self.result, self.status, self.started = [], {}, "running", time.time()
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
        py = sys.executable
        if py.lower().endswith("pythonw.exe"):
            py = py[:-5] + ".exe"
        cmd = [py, os.path.join(HERE, "autocut.py"), "-c", CONFIG_PATH] + extra_args
        print("Menjalankan:", " ".join(cmd), flush=True)
        try:
            self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=HERE,
                                         env=env, text=True, encoding="utf-8", errors="replace",
                                         creationflags=NO_WINDOW)
        except Exception:
            with self.lock:
                self.status = "error"
            raise
        threading.Thread(target=self._read, daemon=True).start()
        return True

    def _read(self):
        for line in self.proc.stdout:
            line = line.rstrip("\n")
            with self.lock:
                self.lines.append(line)
                s = line.strip()
                if s.startswith("XML     :"):
                    self.result["xml"] = s.split(":", 1)[1].strip()
                elif s.startswith("Laporan :"):
                    self.result["report"] = s.split(":", 1)[1].strip()
                elif s.startswith("TOTAL estimasi:"):
                    self.result["cost"] = s.split(":", 1)[1].strip()
        code = self.proc.wait()
        with self.lock:
            if self.status == "stopped":
                return
            self.status = "done" if code == 0 else "error"

    def stop(self):
        with self.lock:
            if self.proc and self.status == "running":
                self.status = "stopped"
                self.lines.append("[dihentikan oleh pengguna]")
                self.proc.kill()

    def snapshot(self, since):
        with self.lock:
            return {"status": self.status, "lines": self.lines[since:], "total": len(self.lines),
                    "result": self.result, "elapsed": round(time.time() - self.started) if self.started else 0}


JOB = Job()
PROJ_DIR = os.path.join(HERE, "projects")
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".mxf", ".mkv", ".avi", ".mts"}
PROJECT_KEYS = ("vo", "script", "storyboard", "footage_dirs", "footage_dir", "output_dir", "sequence_name", "topic", "template")
SEQ_KEYS = ("preset", "framing", "orientation_match", "fps", "width", "height", "min_shot", "max_shot",
            "markers", "include_broll_audio", "allow_reuse", "min_usability")


def _slug(name):
    s = "".join(ch.lower() if ch.isalnum() else "-" for ch in name).strip("-")
    while "--" in s:
        s = s.replace("--", "-")
    return s[:60] or "proyek"


def list_projects():
    out = []
    if os.path.isdir(PROJ_DIR):
        for fn in os.listdir(PROJ_DIR):
            if fn.endswith(".json"):
                try:
                    with open(os.path.join(PROJ_DIR, fn), "r", encoding="utf-8") as f:
                        d = json.load(f)
                    out.append({"slug": fn[:-5], "name": d.get("name", fn[:-5]), "template": d.get("project", {}).get("template", ""),
                                "updated": d.get("updated", 0), "vo": d.get("project", {}).get("vo", "")})
                except Exception:
                    pass
    return sorted(out, key=lambda x: -x["updated"])


def save_project(name, cfg=None):
    cfg = cfg or load_cfg()
    os.makedirs(PROJ_DIR, exist_ok=True)
    slug = _slug(name)
    snap = {"name": name, "updated": time.time(),
            "project": {k: cfg["project"].get(k) for k in PROJECT_KEYS},
            "sequence": {k: cfg["sequence"].get(k) for k in SEQ_KEYS}}
    with open(os.path.join(PROJ_DIR, slug + ".json"), "w", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False, indent=2)
    return slug


def open_project(slug):
    with open(os.path.join(PROJ_DIR, slug + ".json"), "r", encoding="utf-8") as f:
        snap = json.load(f)
    return save_cfg({"project": snap["project"], "sequence": snap["sequence"], "active_project": slug}), snap


def scan_folder(folder):
    """Cari VO, naskah, folder footage & folder hasil dari satu folder proyek."""
    folder = (folder or "").strip().strip('"')
    res = {"folder": folder, "vo": "", "script": "", "storyboard": "", "footage_dirs": [], "output_dir": "", "name": "", "notes": []}
    if not os.path.isdir(folder):
        res["notes"].append("Folder tidak ditemukan")
        return res
    res["name"] = os.path.basename(folder.rstrip("/\\"))
    audios, texts, vid_dirs, boards = [], [], collections.Counter(), []
    for dp, dn, fns in os.walk(folder):
        dn[:] = [d for d in dn if not d.startswith((".", "_autocut")) and "auto-save" not in d.lower()
                 and d.lower() not in ("autocut", "autocut_output")]
        depth = os.path.relpath(dp, folder).count(os.sep)
        if depth > 3:
            continue
        for fn in fns:
            ext = os.path.splitext(fn)[1].lower()
            full = os.path.join(dp, fn)
            if ext in AUDIO_EXT:
                audios.append(full)
            elif ext == ".txt" and os.path.getsize(full) < 200000:
                texts.append(full)
            elif ext == ".json" and os.path.getsize(full) < 500000 and fn not in ("plan.json", "beats.json", "transcript.json"):
                try:
                    with open(full, "r", encoding="utf-8-sig") as fh:
                        if isinstance(json.load(fh).get("storyboard"), list):
                            boards.append(full)
                except Exception:
                    pass
            elif ext in VIDEO_EXT:
                vid_dirs[dp] += 1

    def vo_score(p):
        n = os.path.basename(p).lower()
        sc = 0
        for kw, w in (("vo", 5), ("voice", 5), ("elevenlabs", 6), ("narasi", 5), ("full", 2), ("final", 2)):
            if kw in n:
                sc += w
        for kw in ("music", "musik", "bgm", "sfx", "swoosh", "whoosh", "loop", "beat"):
            if kw in n:
                sc -= 20
        return sc + min(os.path.getsize(p) / 1e6, 10) * 0.3   # file VO biasanya lebih panjang
    if audios:
        audios.sort(key=vo_score, reverse=True)
        res["vo"] = audios[0].replace("\\", "/")
        if len(audios) > 1:
            res["notes"].append(f"{len(audios)} file audio ditemukan, dipilih: {os.path.basename(audios[0])}")
    if boards:
        boards.sort(key=lambda p: -os.path.getmtime(p))
        res["storyboard"] = boards[0].replace("\\", "/")
        res["notes"].append(f"storyboard ditemukan: {os.path.basename(boards[0])} -> Mode Shorts")
    if texts:
        texts.sort(key=lambda p: (("naskah" in p.lower() or "script" in p.lower()) * -10, -os.path.getsize(p)))
        res["script"] = texts[0].replace("\\", "/")
    # folder footage: folder terdalam yang berisi video, gabungkan anak ke induk bersama kalau banyak
    dirs = sorted(vid_dirs)
    roots = []
    for d in dirs:
        if not any(d.startswith(r + os.sep) for r in roots):
            roots.append(d)
    # beberapa subfolder kamera (mis. Footage/Lumix, Footage/DJI) -> pakai induknya (Footage)
    by_parent = collections.defaultdict(list)
    for r in roots:
        by_parent[os.path.dirname(r)].append(r)
    merged = []
    for parent, kids in by_parent.items():
        if len(kids) >= 2 and os.path.abspath(parent) != os.path.abspath(folder):
            merged.append(parent)
        else:
            merged += kids
    roots = sorted(set(merged))
    res["footage_dirs"] = [d.replace("\\", "/") for d in roots]
    if not roots:
        res["notes"].append("Tidak ada file video di folder ini")
    res["output_dir"] = os.path.join(folder, "autocut").replace("\\", "/")
    return res


def new_project(body):
    cfg = load_cfg()
    name = (body.get("name") or "").strip()
    scan = scan_folder(body.get("folder", "")) if body.get("folder") else {"vo": "", "script": "", "storyboard": "", "footage_dirs": [], "output_dir": "", "name": ""}
    name = name or scan.get("name") or "Proyek baru"
    pinned = cfg.get("defaults", {}).get("footage_dirs", []) or []
    dirs = list(dict.fromkeys(scan["footage_dirs"] + pinned))
    tid = body.get("template") or ""
    preset = body.get("preset") or ("v1080" if tid == "shorts" or scan.get("storyboard") else cfg["sequence"].get("preset", "h1080"))
    data = {"project": {"vo": scan["vo"], "script": scan["script"], "storyboard": scan.get("storyboard", "") if body.get("template") in ("shorts", "") or scan.get("storyboard") else "", "footage_dirs": dirs,
                        "footage_dir": dirs[0] if dirs else "", "output_dir": scan["output_dir"],
                        "sequence_name": f"{name} - AutoCut", "topic": body.get("topic") or name, "template": tid},
            "sequence": {"preset": preset}}
    save_cfg(data)
    cfg = load_cfg()
    slug = save_project(name, cfg)
    save_cfg({"active_project": slug})
    return slug, scan


def load_cfg():
    cfg = copy.deepcopy(DEFAULTS)
    if os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH, "r", encoding="utf-8-sig") as f:
            text = f.read()
        import re
        text = re.sub(r'(:[ \t]*)"{2,}([^"\n]+?)"+[ \t]*$', r'\1"\2"', text, flags=re.M)
        text = re.sub(r'"([^"\n]*)"', lambda m: '"' + m.group(1).replace("\\", "/") + '"', text)
        try:
            _merge(cfg, yaml.safe_load(text) or {})
        except yaml.YAMLError:
            pass
    return cfg


def save_cfg(data):
    cfg = load_cfg()
    _merge(cfg, data)
    for k in ("vo", "script", "storyboard", "footage_dir", "output_dir"):
        if cfg["project"].get(k):
            cfg["project"][k] = str(cfg["project"][k]).strip().strip('"').replace("\\", "/")
    if "style" in data:
        for k in ("youtube", "video_dirs", "prproj_dirs"):
            if k in data["style"]:
                cfg["style"][k] = [str(x).strip().strip('"').replace("\\", "/") for x in data["style"][k] if str(x).strip()]
    if "project" in data and "footage_dirs" in data["project"]:
        cfg["project"]["footage_dirs"] = [str(d).strip().strip('"').replace("\\", "/")
                                          for d in data["project"]["footage_dirs"] if str(d).strip()]
        cfg["project"]["footage_dir"] = cfg["project"]["footage_dirs"][0] if cfg["project"]["footage_dirs"] else ""
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        f.write("# Dibuat oleh AutoCut App. Boleh diedit manual.\n")
        yaml.safe_dump(cfg, f, allow_unicode=True, sort_keys=False)
    return cfg


def browse(kind, initial=""):
    """Buka dialog pilih file/folder bawaan Windows (lewat tkinter)."""
    try:
        import tkinter as tk
        from tkinter import filedialog
    except Exception:
        return {"error": "tkinter tidak tersedia, ketik path secara manual"}
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    root.update()
    init_dir = initial if os.path.isdir(initial) else (os.path.dirname(initial) if initial else "")
    try:
        if kind == "folder":
            p = filedialog.askdirectory(parent=root, initialdir=init_dir or None, title="Pilih folder")
        elif kind == "json":
            p = filedialog.askopenfilename(parent=root, initialdir=init_dir or None, title="Pilih storyboard.json",
                                           filetypes=[("Storyboard JSON", "*.json"), ("Semua", "*.*")])
        elif kind == "prproj":
            p = filedialog.askopenfilename(parent=root, initialdir=init_dir or None, title="Pilih project Premiere hasil editan",
                                           filetypes=[("Project Premiere", "*.prproj"), ("Semua", "*.*")])
        elif kind == "audio":
            p = filedialog.askopenfilename(parent=root, initialdir=init_dir or None, title="Pilih file VO",
                                           filetypes=[("Audio", "*.mp3 *.wav *.m4a *.aac *.flac *.ogg"), ("Semua", "*.*")])
        else:
            p = filedialog.askopenfilename(parent=root, initialdir=init_dir or None, title="Pilih naskah",
                                           filetypes=[("Teks", "*.txt"), ("Semua", "*.*")])
    finally:
        root.destroy()
    return {"path": p or ""}


def open_path(p):
    if not p or not os.path.exists(p):
        return False
    if os.name == "nt":
        os.startfile(p)  # noqa
    elif sys.platform == "darwin":
        subprocess.Popen(["open", p])
    else:
        subprocess.Popen(["xdg-open", p])
    return True


def style_info(cfg):
    try:
        from autocut_lib.learn import load_style
        style, learned = load_style(cfg)
    except Exception:
        return {}
    vids = (learned or {}).get("videos", {})
    try:
        from autocut_lib.learn import load_usability
        um = load_usability(cfg).d
    except Exception:
        um = {}
    return {"videos_ok": sum(1 for v in vids.values() if v.get("status") == "ok"),
            "videos_err": sum(1 for v in vids.values() if v.get("status") == "error"),
            "shorts": sum(1 for v in vids.values() if v.get("status") == "ok" and v.get("orient") == "v"),
            "projects": sum(1 for v in vids.values() if v.get("status") == "ok" and v.get("source") == "prproj"),
            "edits": [v.get("stats") for v in vids.values() if v.get("status") == "ok" and v.get("source") == "koreksi" and v.get("stats")],
            "corrections": sum(len(c) for c in (learned or {}).get("corrections", {}).values()),
            "examples": (style or {}).get("n_examples", 0), "rules": (style or {}).get("rules", []),
            "tempo": (style or {}).get("tempo", {}),
            "usability": {"auc": um.get("auc"), "n_pos": um.get("n_pos"), "n_neg": um.get("n_neg"),
                          "insights": um.get("insights")} if um.get("w") else None}


def _out_root():
    from autocut_lib.config import load_config
    try:
        return load_config(CONFIG_PATH, need_project=False)["project"].get("output_dir") or ""
    except SystemExit:
        return ""


def revisi_info():
    from urllib.parse import quote
    from autocut_lib import revisi
    root = _out_root()
    if not root or not os.path.exists(os.path.join(root, revisi.STATE)):
        return {"available": False, "root": root}
    try:
        from autocut_lib.config import load_config
        c = load_config(CONFIG_PATH, need_project=False)
        r = revisi.info(root, lambda p: "/api/thumb?p=" + quote(p), c)
        r["preview_auto"] = bool((c.get("preview") or {}).get("auto"))
        for v in r.get("versions") or []:
            pv = os.path.join(root, "preview.mp4") if v["rev"] == 1 else \
                os.path.join(root, revisi.REV_DIR, f"rev{v['rev']}", "preview.mp4")
            v["preview"] = ("/api/video?p=" + quote(pv) + f"&t={int(os.path.getmtime(pv))}") if os.path.exists(pv) else None
        return r
    except revisi.RevisiError as e:
        return {"available": False, "root": root, "error": str(e)}


def thumb_bytes(p):
    """Hanya gambar thumbnail AutoCut (cache index footage / folder hasil)."""
    p = os.path.abspath(p or "")
    if os.path.splitext(p)[1].lower() not in (".jpg", ".jpeg", ".png") or not os.path.isfile(p):
        return None
    parts = [x.lower() for x in p.replace("\\", "/").split("/")]
    root = _out_root()
    if "_autocut_index" not in parts and not (root and os.path.normcase(p).startswith(os.path.normcase(os.path.abspath(root)))):
        return None
    with open(p, "rb") as f:
        return f.read()


def preview_file(p):
    """Hanya preview.mp4 buatan AutoCut di dalam folder hasil proyek ini."""
    p = os.path.abspath(p or "")
    root = _out_root()
    if os.path.basename(p).lower() != "preview.mp4" or not os.path.isfile(p) or not root:
        return None
    if not os.path.normcase(p).startswith(os.path.normcase(os.path.abspath(root)) + os.sep):
        return None
    return p


def footage_info(folder):
    idx = os.path.join(folder or "", "_autocut_index", "index.json")
    info = {"exists": os.path.isdir(folder or ""), "indexed": 0, "moments": 0, "h": 0, "v": 0, "sq": 0}
    if os.path.exists(idx):
        try:
            from autocut_lib.indexer import orientation
            with open(idx, "r", encoding="utf-8") as f:
                clips = json.load(f).get("clips", {})
            info["indexed"] = len(clips)
            info["moments"] = sum(len(c.get("moments", [])) for c in clips.values())
            for c in clips.values():
                info[orientation(c.get("width"), c.get("height"))] += 1
        except Exception:
            pass
    return info


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype + ("; charset=utf-8" if "json" in ctype or "html" in ctype else ""))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _video(self, p):
        """Kirim MP4 dengan dukungan Range (supaya bisa di-seek di <video>)."""
        if not p:
            return self._send(404, {"error": "not found"})
        size = os.path.getsize(p)
        a, b = 0, size - 1
        rng = self.headers.get("Range") or ""
        m = re.match(r"bytes=(\d*)-(\d*)", rng)
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                a = int(m.group(1))
                b = int(m.group(2)) if m.group(2) else size - 1
            else:
                a = max(0, size - int(m.group(2)))
            b = min(b, size - 1)
            if a > b:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {a}-{b}/{size}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(b - a + 1))
        self.end_headers()
        try:
            with open(p, "rb") as f:
                f.seek(a)
                left = b - a + 1
                while left > 0:
                    chunk = f.read(min(1 << 20, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (ConnectionError, OSError):
            pass                                   # pemutar menutup koneksi saat seek: wajar

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n).decode("utf-8") or "{}") if n else {}

    def _local_only(self):
        # tolak request dari situs lain (CSRF): hanya halaman kita sendiri
        origin = (self.headers.get("Origin") or "").lower()
        ok_hosts = ("127.0.0.1", "localhost", "[::1]")
        from urllib.parse import urlparse as _u
        if origin and origin != "null" and _u(origin).hostname not in ok_hosts and not origin.startswith("uxp://"):
            self._send(403, {"error": "forbidden"})
            return False
        return True

    def do_GET(self):
        global LAST_SEEN
        LAST_SEEN = time.time()
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path == "/api/ping":
            return self._send(200, {"ok": True, "version": __version__, "running": JOB.status == "running",
                                    "hidden": HIDDEN})
        if u.path in ("/", "/index.html"):
            with open(os.path.join(HERE, "web", "index.html"), "rb") as f:
                return self._send(200, f.read(), "text/html")
        if u.path == "/api/config":
            cfg = load_cfg()
            return self._send(200, {"config": cfg, "version": __version__, "config_path": CONFIG_PATH,
                                    "footage": footage_info(cfg["project"].get("footage_dir")),
                                    "style": style_info(cfg)})
        if u.path == "/api/projects":
            return self._send(200, {"projects": list_projects(), "active": load_cfg().get("active_project", "")})
        if u.path == "/api/templates":
            from autocut_lib.templates import load_templates
            return self._send(200, {"templates": load_templates(load_cfg())})
        if u.path == "/api/style":
            return self._send(200, style_info(load_cfg()))
        if u.path == "/api/footage":
            return self._send(200, footage_info(q.get("dir", [""])[0]))
        if u.path == "/api/revisi":
            return self._send(200, revisi_info())
        if u.path == "/api/thumb":
            data = thumb_bytes(q.get("p", [""])[0])
            if data is None:
                return self._send(404, {"error": "not found"})
            return self._send(200, data, "image/png" if data[:4] == b"\x89PNG" else "image/jpeg")
        if u.path == "/api/job":
            return self._send(200, JOB.snapshot(int(q.get("since", ["0"])[0])))
        if u.path == "/api/video":
            return self._video(preview_file(q.get("p", [""])[0]))
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        global LAST_SEEN
        LAST_SEEN = time.time()
        try:
            self._post()
        except Exception as e:
            import traceback
            tb = traceback.format_exc()
            print(tb, flush=True)
            self._send(500, {"error": f"{e.__class__.__name__}: {e}", "trace": tb})

    def _post(self):
        if not self._local_only():
            return
        u = urlparse(self.path)
        body = self._body()
        if u.path == "/api/config":
            cfg = save_cfg(body)
            act = cfg.get("active_project")
            if act and os.path.exists(os.path.join(PROJ_DIR, act + ".json")):
                name = next((p["name"] for p in list_projects() if p["slug"] == act), act)
                save_project(name, cfg)
            return self._send(200, {"ok": True, "config": cfg})
        if u.path == "/api/storyboard":
            try:
                from autocut_lib.storyboard import load_storyboard
                sb = load_storyboard(str(body.get("path", "")).strip().strip('"'))
                return self._send(200, {"ok": True, "rows": len(sb["rows"]), "w": sb["width"], "h": sb["height"],
                                        "must": sum(1 for r in sb["rows"] if r["must_have"]),
                                        "shot": [sb["shot_min"], sb["shot_max"]], "hook": sb["hook_sec"]})
            except SystemExit as e:
                return self._send(200, {"ok": False, "error": str(e)})
        if u.path == "/api/scan":
            return self._send(200, scan_folder(body.get("folder", "")))
        if u.path == "/api/project/new":
            slug, scan = new_project(body)
            return self._send(200, {"ok": True, "slug": slug, "scan": scan, "config": load_cfg()})
        if u.path == "/api/project/save":
            if body.get("config"):
                save_cfg(body["config"])
            name = (body.get("name") or "").strip()
            if not name:
                act = load_cfg().get("active_project")
                name = next((p["name"] for p in list_projects() if p["slug"] == act), "") or "Proyek"
            slug = save_project(name)
            save_cfg({"active_project": slug})
            return self._send(200, {"ok": True, "slug": slug})
        if u.path == "/api/project/open":
            cfg, snap = open_project(body["slug"])
            return self._send(200, {"ok": True, "config": cfg, "name": snap.get("name")})
        if u.path == "/api/project/delete":
            fp = os.path.join(PROJ_DIR, _slug(body.get("slug", "")) + ".json")
            if os.path.exists(fp):
                os.remove(fp)
            if load_cfg().get("active_project") == body.get("slug"):
                save_cfg({"active_project": ""})
            return self._send(200, {"ok": True})
        if u.path == "/api/pin":
            cfg = load_cfg()
            pins = list(cfg.get("defaults", {}).get("footage_dirs", []) or [])
            d = str(body.get("dir", "")).strip().replace("\\", "/")
            if body.get("on") and d and d not in pins:
                pins.append(d)
            if not body.get("on"):
                pins = [x for x in pins if x != d]
            save_cfg({"defaults": {"footage_dirs": pins}})
            return self._send(200, {"ok": True, "pins": pins})
        if u.path == "/api/browse":
            return self._send(200, browse(body.get("kind", "file"), body.get("initial", "")))
        if u.path == "/api/run":
            if body.get("config"):
                save_cfg(body["config"])
            args = []
            if body.get("reindex"):
                args.append("--reindex")
            if body.get("retranscribe"):
                args.append("--retranscribe")
            if body.get("step") in ("index", "transcribe", "learn", "test_ai"):
                args += ["--step", body["step"]]
            if body.get("step") == "learn_edit":
                args += ["--step", "learn_edit", "--prproj", str(body.get("prproj", "")).strip().strip('"')]
            ok = JOB.start(args)
            return self._send(200 if ok else 409, {"ok": ok})
        if u.path == "/api/revisi/propose":
            text = str(body.get("text", "")).strip()
            if not text:
                return self._send(400, {"error": "pesan kosong"})
            ok = JOB.start(["--revise", text])
            return self._send(200 if ok else 409, {"ok": ok})
        if u.path == "/api/revisi/apply":
            ok = JOB.start(["--revise-apply"])
            return self._send(200 if ok else 409, {"ok": ok})
        if u.path == "/api/revisi/revert":
            ok = JOB.start(["--revert", str(int(body.get("rev", 0)))])
            return self._send(200 if ok else 409, {"ok": ok})
        if u.path == "/api/preview/auto":
            save_cfg({"preview": {"auto": bool(body.get("on"))}})
            return self._send(200, {"ok": True})
        if u.path == "/api/preview":
            rev = int(body.get("rev") or 0)
            ok = JOB.start(["--preview", str(rev)] if rev > 0 else ["--preview"])
            return self._send(200 if ok else 409, {"ok": ok})
        if u.path == "/api/revisi/unban":
            from autocut_lib import revisi
            from autocut_lib.config import load_config
            return self._send(200, {"ok": revisi.unblock_clip(load_config(CONFIG_PATH, need_project=False),
                                                              str(body.get("key", "")))})
        if u.path == "/api/revisi/learn":
            save_cfg({"revisi": {"learn": bool(body.get("on"))}})
            return self._send(200, {"ok": True})
        if u.path == "/api/revisi/default":
            from autocut_lib import revisi
            from autocut_lib.config import load_config
            c = load_config(CONFIG_PATH, need_project=False)
            hit = next((x for x in revisi.suggestions(c) if x["kind"] == body.get("kind")), None)
            if hit and body.get("accept"):
                save_cfg(hit["config"])
            revisi.clear_pref(c, str(body.get("kind", "")))
            return self._send(200, {"ok": bool(hit)})
        if u.path == "/api/revisi/cancel":
            from autocut_lib import revisi
            return self._send(200, {"ok": revisi.cancel(_out_root())})
        if u.path == "/api/quit":
            quit_server()
            return self._send(200, {"ok": True})
        if u.path == "/api/stop":
            JOB.stop()
            return self._send(200, {"ok": True})
        if u.path == "/api/open":
            return self._send(200, {"ok": open_path(body.get("path", ""))})
        return self._send(404, {"error": "not found"})


def _existing(port):
    """Info server AutoCut yang sudah berjalan di port ini (atau None)."""
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=2) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception:
        return None


def _ask_quit(port):
    import urllib.request
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/quit", data=b"{}", method="POST",
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=3).read()
        return True
    except Exception:
        return False


def _watchdog():
    """Mode tanpa jendela: matikan server kalau tidak ada tab AutoCut yang terbuka & tidak ada proses."""
    while True:
        time.sleep(min(30, IDLE_EXIT_SEC / 3))
        if JOB.status != "running" and time.time() - LAST_SEEN > IDLE_EXIT_SEC:
            print("Tidak ada tab AutoCut yang terbuka, server dimatikan.", flush=True)
            quit_server(0)
            return


def main():
    global CONFIG_PATH, SERVER
    ap = argparse.ArgumentParser()
    ap.add_argument("-c", "--config", default=CONFIG_PATH)
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--hidden", action="store_true", help="tanpa jendela (dipakai AutoCut.vbs)")
    a = ap.parse_args()
    CONFIG_PATH = os.path.abspath(a.config)
    url = f"http://127.0.0.1:{a.port}"
    srv = None
    for attempt in range(2):
        try:
            srv = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
            break
        except OSError:
            info = _existing(a.port)
            if attempt == 0 and info and info.get("version") != __version__ and not info.get("running"):
                # versi lama masih berjalan di belakang -> matikan, lalu jalankan versi ini
                print(f"Menutup AutoCut v{info.get('version')} yang masih berjalan...", flush=True)
                _ask_quit(a.port)
                for _ in range(20):
                    time.sleep(0.25)
                    if _existing(a.port) is None:
                        break
                continue
            print(f"AutoCut sepertinya sudah berjalan. Membuka {url}", flush=True)
            webbrowser.open(url)
            return
    if srv is None:
        return
    SERVER = srv
    if _log is not None:
        print("\n" + time.strftime("%Y-%m-%d %H:%M:%S"))
    print(f"=== AutoCut App v{__version__} ===")
    print(f"Buka di browser: {url}")
    if HIDDEN:
        print("Berjalan tanpa jendela. Untuk keluar: tombol Keluar di aplikasi.", flush=True)
        threading.Thread(target=_watchdog, daemon=True).start()
    else:
        print("Biarkan jendela ini terbuka selama memakai AutoCut. Tutup jendela ini (atau tombol Keluar) untuk keluar.")
    if not a.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    print("AutoCut ditutup.", flush=True)


if __name__ == "__main__":
    main()

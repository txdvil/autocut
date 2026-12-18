"""Render grafis (SPEC-grafis bagian 4): template HTML -> video transparan (ProRes 4444 + alpha) untuk Premiere.

Tiap tipe grafis adalah halaman web kecil (autocut_lib/grafik/<tipe>.html) dengan fungsi render(t).
Chrome/Edge headless (tanpa paket tambahan, lewat DevTools Protocol) membuka halaman, memutar waktu frame demi
frame, mengambil screenshot berlatar transparan, lalu FFmpeg merangkainya menjadi .mov ProRes 4444.
Bagian diam setelah animasi masuk dirender sekali lalu diulang oleh FFmpeg (filter loop), jadi grafis yang
menetap lama (chapter) tetap cepat dirender.

Spesifikasi meminta cairo; diganti browser karena pycairo tidak terpasang di PC user dan browser memberi
antialias + tipografi (kerning, font sistem) tanpa paket tambahan.

Coba cepat: python -m autocut_lib.motion --demo D:/tes_grafik --size 1080x1920 --fps 25
"""
import base64
import json
import math
import os
import shutil
import socket
import struct
import subprocess
import tempfile
import time
import urllib.request
from urllib.parse import quote, urlparse

from .util import log, warn

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATE_DIR = os.path.join(HERE, "grafik")
NTSC = {23.976: "24000/1001", 29.97: "30000/1001", 59.94: "60000/1001", 47.952: "48000/1001"}
_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
PREVIEW_FRAME = 6          # PNG pratinjau = frame ke-6 setelah muncul (harus sudah terbaca penuh)

BROWSER_PATHS = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    "/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
]


class MotionError(RuntimeError):
    pass


def find_browser(path=""):
    if path and os.path.exists(path):
        return path
    for p in BROWSER_PATHS:
        if os.path.exists(p):
            return p
    for name in ("chrome", "msedge", "google-chrome", "chromium"):
        p = shutil.which(name)
        if p:
            return p
    return None


# ------------------------------------------------------------------ WebSocket minimal (stdlib)
class _WS:
    def __init__(self, url, timeout=60):
        u = urlparse(url)
        self.sock = socket.create_connection((u.hostname, u.port or 80), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (f"GET {u.path} HTTP/1.1\r\nHost: {u.hostname}:{u.port}\r\nUpgrade: websocket\r\n"
               f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
        self.sock.sendall(req.encode())
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise MotionError("Browser menutup koneksi DevTools")
            head += chunk
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            raise MotionError("Handshake DevTools gagal: " + head.split(b"\r\n", 1)[0].decode(errors="replace"))
        self.buf = bytearray(head.split(b"\r\n\r\n", 1)[1])

    def _frame(self, opcode, payload):
        n = len(payload)
        hdr = bytearray([0x80 | opcode])
        if n < 126:
            hdr.append(0x80 | n)
        elif n < 65536:
            hdr += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            hdr += bytes([0x80 | 127]) + struct.pack(">Q", n)
        mask = os.urandom(4)
        m = int.from_bytes((mask * (n // 4 + 1))[:n], "big") if n else 0
        body = (int.from_bytes(payload, "big") ^ m).to_bytes(n, "big") if n else b""
        self.sock.sendall(bytes(hdr) + mask + body)

    def send(self, text):
        self._frame(0x1, text.encode("utf-8"))

    def _read(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(max(65536, n - len(self.buf)))
            if not chunk:
                raise MotionError("Koneksi DevTools terputus")
            self.buf += chunk
        out = bytes(self.buf[:n])
        del self.buf[:n]
        return out

    def recv(self):
        data = bytearray()
        while True:
            b0, b1 = self._read(2)
            fin, op, n = b0 & 0x80, b0 & 0x0F, b1 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._read(8))[0]
            if b1 & 0x80:
                mask = self._read(4)
                payload = bytes(c ^ mask[i % 4] for i, c in enumerate(self._read(n)))
            else:
                payload = self._read(n)
            if op == 0x9:
                self._frame(0xA, payload)
                continue
            if op == 0x8:
                raise MotionError("Browser menutup koneksi DevTools")
            if op in (0x0, 0x1, 0x2):
                data += payload
                if fin:
                    return data.decode("utf-8")

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


class Browser:
    """Chrome/Edge headless yang dikendalikan lewat Chrome DevTools Protocol."""

    def __init__(self, exe):
        self.udd = tempfile.mkdtemp(prefix="autocut_chrome_")
        args = [exe, "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={self.udd}",
                "--no-first-run", "--no-default-browser-check", "--disable-extensions", "--mute-audio",
                "--hide-scrollbars", "--allow-file-access-from-files", "--disable-background-timer-throttling",
                "--disable-renderer-backgrounding", "--force-color-profile=srgb", "about:blank"]
        self.proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     creationflags=_NO_WINDOW)
        port_file = os.path.join(self.udd, "DevToolsActivePort")
        t0 = time.time()
        while not (os.path.exists(port_file) and open(port_file).read().strip()):
            if self.proc.poll() is not None or time.time() - t0 > 30:
                self.close()
                raise MotionError(f"Browser tidak bisa dijalankan dalam mode headless: {exe}")
            time.sleep(0.1)
        port = int(open(port_file).read().split()[0])
        ws_url = None
        for _ in range(50):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=5) as r:
                    pages = [p for p in json.load(r) if p.get("type") == "page"]
                if pages:
                    ws_url = pages[0]["webSocketDebuggerUrl"]
                    break
            except OSError:
                pass
            time.sleep(0.1)
        if not ws_url:
            self.close()
            raise MotionError("Tab browser headless tidak ditemukan")
        self.ws = _WS(ws_url)
        self.n = 0

    def call(self, method, params=None):
        self.n += 1
        mid = self.n
        self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == mid:
                if "error" in msg:
                    raise MotionError(f"{method}: {msg['error'].get('message')}")
                return msg.get("result", {})

    def eval(self, expr, await_promise=False):
        r = self.call("Runtime.evaluate", {"expression": expr, "awaitPromise": await_promise,
                                           "returnByValue": True})
        if r.get("exceptionDetails"):
            d = r["exceptionDetails"]
            raise MotionError("Error di template: " + str((d.get("exception") or {}).get("description")
                                                          or d.get("text")))
        return (r.get("result") or {}).get("value")

    def close(self):
        try:
            if getattr(self, "ws", None):
                self.ws.close()
        finally:
            if self.proc.poll() is None:
                self.proc.terminate()
                try:
                    self.proc.wait(5)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
            for _ in range(10):
                shutil.rmtree(self.udd, ignore_errors=True)
                if not os.path.exists(self.udd):
                    break
                time.sleep(0.2)


# ------------------------------------------------------------------ font
FONT_DIRS = [os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"),
             os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Windows\Fonts"),
             os.path.expanduser("~/.fonts"), os.path.expanduser("~/Library/Fonts"), "/usr/share/fonts"]
FALLBACK = {"display": "Impact", "text": "Segoe UI"}


def font_installed(name):
    key = name.lower().replace(" ", "")
    for d in FONT_DIRS:
        if not os.path.isdir(d):
            continue
        for _, _, files in os.walk(d):
            if any(f.lower().replace(" ", "").replace("-", "").startswith(key) for f in files):
                return True
    return False


def style(gcfg):
    return {"accent": gcfg.get("accent") or "#FF8A3D",
            "display": gcfg.get("font_display") or "Anton",
            "text": gcfg.get("font_text") or "Inter",
            "keyword": gcfg.get("font_keyword") or "Archivo Black",
            "keyword_color": gcfg.get("keyword_color") or "#FFE81A",
            "danger": gcfg.get("danger_color") or "#E8262B",
            "cta_handle": gcfg.get("cta_handle") or "",
            "danger_echo": bool(gcfg.get("danger_echo"))}


# ------------------------------------------------------------------ halaman template
def safe_box(w, h, vertical, css_w, css_h):
    """Area aman (px CSS). Shorts: 140 px kanan & 480 px bawah tidak dipakai; posisi top di y 260-760.
    Video panjang: margin 5%."""
    k = css_h / h if h else 1.0
    if vertical:
        return {"x0": 140 * k, "x1": css_w - 140 * k, "y0": 260 * k, "y1": css_h - 480 * k,
                "top": [260 * k, 760 * k]}
    mx, my = css_w * 0.05, css_h * 0.05
    return {"x0": mx, "x1": css_w - mx, "y0": my, "y1": css_h - my, "top": [my, css_h * 0.4]}


def build_html(item, css_w, css_h, w, h, fps, gcfg):
    tp = item["type"]
    fp = os.path.join(TEMPLATE_DIR, f"{tp}.html")
    if not os.path.exists(fp):
        have = ", ".join(sorted(x[:-5] for x in os.listdir(TEMPLATE_DIR) if x.endswith(".html") and x[0] != "_"))
        raise MotionError(f"Tipe grafis '{tp}' belum bisa dirender (tersedia: {have})")
    body = open(fp, encoding="utf-8").read()
    base = open(os.path.join(TEMPLATE_DIR, "_base.html"), encoding="utf-8").read()
    vertical = h > w
    to_at = None
    if item.get("trigger_at") is not None:
        to_at = max(0.0, item["trigger_at"] - item["start"])
    cfg_js = json.dumps({"W": css_w, "H": css_h, "DUR": item["dur"], "FPS": fps, "DATA": item.get("data") or {},
                         "POS": item.get("position") or "top", "VERTICAL": vertical, "TO_AT": to_at,
                         "SAFE": safe_box(w, h, vertical, css_w, css_h), "STYLE": style(gcfg)}, ensure_ascii=False)
    st = style(gcfg)
    return (base.replace("/*ACCENT*/", st["accent"])
                .replace("/*DISPLAY*/", st["display"]).replace("/*TEXT*/", st["text"])
                .replace("/*CONFIG*/", cfg_js.replace("</", "<\\/"))
                .replace("<!--TEMPLATE-->", body))


def _rate(fps):
    for k, v in NTSC.items():
        if abs(fps - k) < 0.01:
            return v
    return str(int(round(fps)))


def css_size(w, h):
    """Ukuran desain CSS: sisi pendek = 1080 px, lalu diskalakan ke resolusi sequence."""
    dpr = min(w, h) / 1080.0
    return int(round(w / dpr)), int(round(h / dpr)), dpr


def render_one(br, item, w, h, fps, out, png, gcfg, ffmpeg):
    """Render satu grafis ke `out` (.mov) + PNG frame ke-6. Hasil: jumlah frame yang benar-benar di-screenshot."""
    css_w, css_h, dpr = css_size(w, h)
    tmp_html = out + ".html"
    with open(tmp_html, "w", encoding="utf-8") as f:
        f.write(build_html(item, css_w, css_h, w, h, fps, gcfg))
    try:
        br.call("Emulation.setDeviceMetricsOverride",
                {"width": css_w, "height": css_h, "deviceScaleFactor": dpr, "mobile": False})
        br.call("Emulation.setDefaultBackgroundColorOverride", {"color": {"r": 0, "g": 0, "b": 0, "a": 0}})
        br.call("Page.navigate", {"url": "file:///" + quote(os.path.abspath(tmp_html).replace("\\", "/"),
                                                             safe="/:")})
        t0 = time.time()
        while not br.eval("document.readyState === 'complete' && typeof window.__seek === 'function'"):
            if time.time() - t0 > 20:
                raise MotionError(f"Template '{item['type']}' tidak siap. {br.eval('window.__error || \"\"')}")
            time.sleep(0.05)
        info = br.eval("Promise.all([document.fonts.ready, window.__ready_p]).then(() => window.__setup())",
                       await_promise=True) or {}
        err = br.eval("window.__error || ''")
        if err:
            raise MotionError(f"Error di template '{item['type']}': {err}")
        total = item["end_frame"] - item["start_frame"]
        # frame pratinjau = frame ke-6 setelah grafis (from_to: nilai `to`) muncul
        pv = min(total, int(round(float(info.get("preview") or 0) * fps)) + PREVIEW_FRAME) - 1
        # frame bergerak: sampai animasi masuk selesai (minimal sampai frame pratinjau), sisanya diam
        moving = min(total, max(pv + 1, int(float(info.get("anim") or 0) * fps) + 2))
        # animasi keluar (hanya chapter: fade 0,2 dtk) dirender di akhir; di antaranya frame diam diulang FFmpeg
        ex = min(total - moving, int(math.ceil(float(info.get("exit") or 0) * fps - 1e-6)))
        still = total - moving - ex
        frames = list(range(moving)) + list(range(total - ex, total))
        changes = info.get("changes", [])
        if changes:
            frames = sorted(set(frames) | {i for i in changes if 0 <= i < total})
            still = 0
        part = out + ".part.mov"
        vf = f"scale={w}:{h}:flags=lanczos,format=yuva444p10le"
        if still > 0:
            vf = f"loop=loop={still}:size=1:start={moving - 1}," + vf
        cmd = [ffmpeg, "-loglevel", "error", "-y", "-f", "image2pipe", "-framerate", _rate(fps), "-c:v", "png",
               "-i", "-", "-vf", vf, "-c:v", "prores_ks", "-profile:v", "4", "-pix_fmt", "yuva444p10le",
               "-vendor", "apl0", "-an", part]
        ff = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=_NO_WINDOW)
        try:
            for n, i in enumerate(frames):
                br.eval(f"window.__seek({i / fps:.6f})", await_promise=True)
                data = base64.b64decode(br.call("Page.captureScreenshot", {"format": "png"})["data"])
                end = (frames[n + 1] if n + 1 < len(frames) else total) if changes else i + 1
                for _ in range(i, end):
                    ff.stdin.write(data)
                if i == pv:
                    with open(png, "wb") as f:
                        f.write(data)
            ff.stdin.close()
        except Exception:
            ff.kill()
            raise
        err = ff.stderr.read().decode(errors="replace")
        if ff.wait() != 0:
            raise MotionError("FFmpeg gagal membuat ProRes 4444: " + err.strip()[-500:])
        os.replace(part, out)
        return len(frames) if changes else moving
    finally:
        if not gcfg.get("keep_html"):
            try:
                os.remove(tmp_html)
            except OSError:
                pass


def render_graphics(cfg, items, w, h, fps, out_dir):
    """Render semua grafis yang tidak dibatalkan. Mengisi item['file'] & item['png'] (path) dan item['clip']
    (nama file). Gagal total (browser/FFmpeg tidak ada) -> MotionError; pemanggil lanjut tanpa grafis."""
    from .media import ffmpeg as ffmpeg_path
    gcfg = cfg.get("graphics") or {}
    todo = [x for x in items if x["status"] != "dibatalkan"]
    if not todo:
        return []
    exe = find_browser(gcfg.get("browser") or "")
    if not exe:
        raise MotionError("Chrome/Edge tidak ditemukan (dibutuhkan untuk render grafis). Isi graphics.browser "
                          "dengan path chrome.exe / msedge.exe")
    st = style(gcfg)
    for role in ("display", "text"):
        if not font_installed(st[role]):
            warn(f"Font {st[role]} belum terpasang -> sementara pakai {FALLBACK[role]}. Pasang {st[role]} "
                 "(Google Fonts, gratis) supaya sesuai spesifikasi.")
    if any(x["type"] == "keyword" for x in todo) and not font_installed(st["keyword"]):
        warn(f"Font judul {st['keyword']} belum terpasang -> sementara pakai Arial Black (Google Fonts, gratis)")
    gdir = os.path.join(out_dir, "graphics")
    os.makedirs(gdir, exist_ok=True)
    ff = ffmpeg_path()
    br = Browser(exe)
    done = []
    try:
        for n, x in enumerate(todo, 1):
            name = f"G{n:02d}_{x['type']}"
            mov, png = os.path.join(gdir, name + ".mov"), os.path.join(gdir, name + ".png")
            t0 = time.time()
            try:
                shot = render_one(br, x, w, h, fps, mov, png, gcfg, ff)
            except MotionError as e:
                warn(f"Grafis {x['row']} ({x['type']}) gagal dirender: {e}")
                x["render_error"] = str(e)
                continue
            x["clip"], x["file"], x["png"] = name + ".mov", mov, png
            log(f"    {name}.mov  {x['end_frame'] - x['start_frame']} frame ({shot} dirender)  "
                f"{time.time() - t0:.1f} dtk")
            done.append(x)
    finally:
        br.close()
    return done


# ------------------------------------------------------------------ demo
DEMO = [
    {"type": "big_number", "data": {"value": "10.000", "unit": "mAh", "label": "BATERAI"}},
    {"type": "counter", "data": {"value": 37.27, "format": "duration", "label": "TOTAL"}},
    {"type": "from_to", "data": {"from": "61%/jam", "to": "26%/jam", "label": "SAMBIL DIPAKAI"}, "trigger_at": 0.3},
    {"type": "box", "data": {"text": "KADANG TIDAK RESPONSIF"}},
    {"type": "pop_text", "data": {"text": "BERGUNA atau *GIMMICK?*"}},
    {"type": "chapter", "data": {"name": "Performa", "index": 4, "total": 7, "title_card": True}, "dur": 4.0},
    {"type": "spec_card", "data": {"title": "Redmi Note 17 Pro Max",
                                   "lines": ["Snapdragon 6 Gen 5", "6,83\" AMOLED 1,5K 120Hz"]}},
    {"type": "compare_labels", "data": {"items": [{"value": "229,5 g", "sub": "Redmi Note 17 Pro Max", "x": 0.3},
                                                  {"value": "205 g", "sub": "Pembanding", "x": 0.7}], "highlight": 0}},
    {"type": "bar_chart", "data": {"title": "AnTuTu v11", "unit": "poin", "bars": [
        {"name": "Redmi Note 17 Pro Max", "value": 1052340, "highlight": True}, {"name": "Poco X8", "value": 987000},
        {"name": "Galaxy A57", "value": 812450}]}, "dur": 3.0},
    {"type": "highlight", "data": {"x": 0.62, "y": 0.35, "r": 0.12, "label": "LAYAR *2,01 INCI*", "dim": 0.5}},
    {"type": "battery_hud", "dur": 3.0, "data": {"log": [
        {"activity": "Mulai", "elapsed_sec": 0, "percent": 100},
        {"activity": "Gaming", "elapsed_sec": 3600, "at_sec": 1.0, "percent": 72},
        {"activity": "YouTube", "elapsed_sec": 9000, "at_sec": 2.0, "percent": 18}]}},
    {"type": "line_chart", "dur": 3.0, "data": {"title": "Daya baterai", "log": [
        {"activity": "Mulai", "elapsed_sec": 0, "percent": {"Redmi": 100, "Poco": 100}},
        {"activity": "Gaming", "elapsed_sec": 3600, "percent": {"Redmi": 82, "Poco": 76}},
        {"activity": "YouTube", "elapsed_sec": 9000, "percent": {"Redmi": 61, "Poco": 50}},
        {"activity": "Kamera", "elapsed_sec": 12600, "percent": {"Redmi": 44, "Poco": 29}}]}},
    {"type": "source_card", "data": {"image": "__demo__", "marks": [{"x": 0.1, "y": 0.42, "w": 0.5, "h": 0.08}],
                                     "stamp": "AccuBattery"}},
]


def demo(out_dir, w, h, fps, position="top"):
    from .media import ffmpeg as ffmpeg_path
    os.makedirs(out_dir, exist_ok=True)
    img = os.path.abspath(os.path.join(out_dir, "demo_sumber.png"))
    subprocess.run([ffmpeg_path(), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=1080x1350", "-frames:v", "1",
                    img], check=True, creationflags=_NO_WINDOW)
    items = []
    for d in DEMO:
        dur = d.get("dur", 2.0)
        if d["type"] == "source_card":
            d = {**d, "data": {**d["data"], "image_path": img}}
        x = {"row": "demo", "status": "ok", "start": 0.0, "dur": dur, "start_frame": 0,
             "end_frame": int(dur * fps), "position": position, **d}
        items.append(x)
    cfg = {"graphics": {"enabled": True, "keep_html": True}}
    for x in render_graphics(cfg, items, w, h, fps, out_dir):
        print(x["file"])


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", required=True)
    ap.add_argument("--size", default="1080x1920")
    ap.add_argument("--fps", type=float, default=25)
    ap.add_argument("--position", default="top")
    a = ap.parse_args()
    ww, hh = (int(v) for v in a.size.lower().split("x"))
    demo(a.demo, ww, hh, a.fps, a.position)

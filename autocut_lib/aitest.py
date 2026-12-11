"""Tes koneksi AI: teks (pemilih shot) dan gambar/vision (analisis footage).

Dipakai oleh tombol "Tes koneksi AI" di aplikasi dan oleh tes_ai.py / "Tes AI.bat".
Gunanya terutama untuk router pihak ketiga (mis. Classai): apakah endpoint, key, nama model,
dan INPUT GAMBAR benar-benar jalan sebelum dipakai untuk indexing footage.
"""
import os
import random
import subprocess
import tempfile
import time

from . import media, providers
from .util import extract_json

COLORS = {"merah": (220, 30, 30), "biru": (30, 60, 220), "hijau": (30, 170, 60), "kuning": (240, 220, 20)}
ALIAS = {"merah": ("merah", "red"), "biru": ("biru", "blue"), "hijau": ("hijau", "green"),
         "kuning": ("kuning", "yellow")}


def _make_image(path, left, right):
    """Gambar uji 640x360: setengah kiri warna A, setengah kanan warna B (JPEG via FFmpeg)."""
    w, h = 640, 360
    row = bytes(COLORS[left]) * (w // 2) + bytes(COLORS[right]) * (w // 2)
    raw = row * h
    cmd = [media.ffmpeg(), "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{w}x{h}", "-i", "-", "-frames:v", "1", "-q:v", "3", path]
    subprocess.run(cmd, input=raw, check=True)


def _who(spec, keys):
    p = (spec.get("provider") or "").lower()
    url = ""
    if p == "anthropic":
        url = keys.get("anthropic_url") or "api.anthropic.com (resmi)"
    elif p == "openai":
        url = keys.get("openai_url") or "api.openai.com (resmi)"
    return f"{p} / {spec.get('model')}" + (f" @ {url}" if url else "")


def _first_video(cfg):
    for d in cfg["project"].get("footage_dirs") or []:
        if not os.path.isdir(d):
            continue
        for root, dirs, files in os.walk(d):
            dirs[:] = [x for x in dirs if not x.startswith("_autocut")]
            for f in sorted(files):
                if f.lower().endswith((".mp4", ".mov", ".mxf", ".mts", ".m4v", ".mkv", ".avi")):
                    return os.path.join(root, f)
    return None


def run_test(cfg, log=print, video=None):
    """Kembalikan dict {"text": bool|None, "vision": bool|None}. Semua langkah dicatat lewat log()."""
    keys = cfg["api_keys"]
    res = {"text": None, "vision": None}

    # 1. teks -> AI pemilih shot
    spec = cfg["ai"]["planner"]
    log(f"[1/3] Tes teks, AI pemilih shot: {_who(spec, keys)}")
    a, b = random.randint(11, 49), random.randint(11, 49)
    t0 = time.time()
    try:
        prov = providers.make(spec, keys)
        ans = prov.chat("Jawab hanya dengan JSON.", f'Berapa {a} + {b}? Jawab: {{"hasil": <angka>}}', max_tokens=50)
        ok = int(extract_json(ans).get("hasil")) == a + b
        res["text"] = ok
        log(f"      {'OK' if ok else 'SALAH'} ({time.time() - t0:.1f} dtk): {ans.strip()[:120]}")
    except Exception as e:
        res["text"] = False
        log(f"      GAGAL: {e}")

    # 2. vision -> AI analisis footage, gambar uji dengan warna acak (tidak bisa ditebak)
    spec = cfg["ai"]["caption"]
    log(f"[2/3] Tes gambar (vision), AI analisis footage: {_who(spec, keys)}")
    left, right = random.sample(list(COLORS), 2)
    tmp = tempfile.mkdtemp(prefix="autocut_tes_")
    img = os.path.join(tmp, "uji.jpg")
    try:
        _make_image(img, left, right)
        prov = providers.make(spec, keys)
        t0 = time.time()
        ans = prov.chat("Kamu melihat gambar. Jawab hanya dengan JSON.",
                        'Gambar ini terbagi dua warna polos. Apa warna setengah KIRI dan setengah KANAN? '
                        'Jawab dalam bahasa Indonesia: {"kiri": "...", "kanan": "..."}',
                        images=[img], max_tokens=80)
        d = extract_json(ans)
        kiri, kanan = str(d.get("kiri", "")).lower(), str(d.get("kanan", "")).lower()
        ok = any(x in kiri for x in ALIAS[left]) and any(x in kanan for x in ALIAS[right])
        res["vision"] = ok
        log(f"      seharusnya kiri={left}, kanan={right}; jawaban AI: kiri={kiri or '-'}, kanan={kanan or '-'} "
            f"({time.time() - t0:.1f} dtk)")
        log("      OK: model bisa melihat gambar." if ok else
            "      SALAH: model tidak benar-benar melihat gambar (atau router membuang gambarnya). "
            "Jangan pakai untuk analisis footage.")
    except Exception as e:
        res["vision"] = False
        log(f"      GAGAL: {e}")

    # 3. (info) satu frame footage asli, dideskripsikan AI -> dicek mata sendiri
    video = video or _first_video(cfg)
    if res["vision"] and video:
        log(f"[3/3] Contoh deskripsi 1 frame footage: {os.path.basename(video)}")
        try:
            jpg = os.path.join(tmp, "frame.jpg")
            dur = media.probe(video).get("duration") or 4
            media.extract_frame(video, min(2.0, dur / 2), jpg, width=int(cfg["index"].get("frame_width", 640)))
            ans = prov.chat("Jawab hanya dengan JSON.",
                            'Deskripsikan isi frame video ini dalam 1 kalimat bahasa Indonesia: {"desc": "..."}',
                            images=[jpg], max_tokens=150)
            log(f"      {extract_json(ans).get('desc', ans)[:300]}")
        except Exception as e:
            log(f"      (dilewati: {e})")
    else:
        log("[3/3] Contoh frame footage dilewati" + ("" if res["vision"] else " (tes gambar belum lolos)") + ".")

    for line in providers.USAGE.report(cfg.get("prices", {}))[0]:
        log(line)
    good = res["text"] and res["vision"]
    log("HASIL: " + ("semua lolos, AI siap dipakai." if good else
                     "ada yang gagal, lihat catatan di atas."))
    return res

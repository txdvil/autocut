"""Posisi horizontal subjek (HP/produk utama) di frame, 0 = kiri, 0.5 = tengah, 1 = kanan.

Dihitung HANYA untuk shot yang terpilih (1 panggilan vision per shot) dan di-cache per folder footage
(<folder>/_autocut_index/subjects.json), jadi katalog lama tidak perlu dibuat ulang.
"""
import hashlib
import json
import os
import tempfile

from . import providers
from .media import extract_frame
from .util import extract_json, log, read_json, warn, write_json

PROMPT = """TASK:SUBJECT
META:{meta}
Lihat frame ini. Di mana posisi HORIZONTAL objek utama (HP / produk / layar yang jadi fokus)?
Jawab angka 0 sampai 1: 0 = paling kiri, 0.5 = tengah, 1 = paling kanan (titik tengah objek).
Jawab JSON: {{"x": 0.5}}"""


def _cache_path(folder):
    return os.path.join(folder, "_autocut_index", "subjects.json")


def label(x):
    if x is None:
        return "center"
    return "left" if x < 0.4 else ("right" if x > 0.6 else "center")


def subject_positions(cfg, shots, clipmap, seq_w, seq_h):
    """Isi shot['subject_x'] & shot['crop_x'] untuk shot yang perlu di-crop horizontal."""
    prov = None
    caches = {}
    asked = 0
    tmpdir = tempfile.mkdtemp(prefix="autocut_subj_")
    for s in shots:
        c = clipmap[s["clip"]]
        cw, ch = c.get("width") or 0, c.get("height") or 0
        if not cw or not ch or cw / ch <= seq_w / seq_h + 0.02:
            s["subject_x"], s["crop_x"] = 0.5, "center"       # tidak ada crop horizontal
            continue
        folder = c.get("folder") or os.path.dirname(c["path"])
        cache = caches.setdefault(folder, read_json(_cache_path(folder), {}) or {})
        t = (s["src_in"] + s["src_out"]) / 2
        key = f"{os.path.relpath(c['path'], folder)}@{round(t * 2) / 2:.1f}"
        if key not in cache:
            jpg = os.path.join(tmpdir, hashlib.md5(key.encode()).hexdigest() + ".jpg")
            if not extract_frame(c["path"], t, jpg, 640):
                s["subject_x"], s["crop_x"] = 0.5, "center"
                continue
            prov = prov or providers.make(cfg["ai"]["caption"], cfg["api_keys"])
            try:
                meta = json.dumps({"clip": os.path.basename(c["path"]), "t": t})
                x = float(extract_json(prov.chat("Jawab hanya JSON.", PROMPT.format(meta=meta), [jpg], max_tokens=60)).get("x", 0.5))
                cache[key] = max(0.0, min(1.0, x))
                asked += 1
            except Exception as e:
                warn(f"posisi subjek gagal untuk {os.path.basename(c['path'])}: {e}")
                cache[key] = 0.5
        s["subject_x"] = round(cache[key], 3)
        s["crop_x"] = label(cache[key])
    for folder, cache in caches.items():
        write_json(_cache_path(folder), cache)
    if asked:
        log(f"    Posisi subjek: {asked} frame dianalisis AI (sisanya dari cache)")
    return shots

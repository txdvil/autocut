"""K2: posisi & sudut judul keyword menyesuaikan B-roll (graphics.keyword_auto_place, default mati).

Untuk tiap judul keyword: ambil frame B-roll di tengah waktu tampilnya, di-crop seperti tampil di sequence
(posisi subjek Shorts), lalu AI vision (`ai.caption`) memilih area paling kosong (top | center | bottom) dan sudut
teks yang sejajar tepi produk kalau jelas miring. Judul yang posisinya ditulis di storyboard tidak diubah.
Cache: <output>/keyword_layout.json (kunci = klip + detik + teks).
"""
import json
import os
import subprocess
import tempfile

from . import providers
from .media import _NO_WINDOW, ffmpeg
from .util import extract_json, log, read_json, warn, write_json

PROMPT = """TASK:KEYWORD_PLACE
META:{meta}
Frame ini potongan B-roll video {orient} persis seperti tampil di layar. Di atasnya akan ditaruh teks judul
besar berwarna kuning: "{text}".
1. Pilih area yang PALING KOSONG supaya teks tidak menutupi produk/HP, layar yang sedang dibahas, atau wajah:
   "top" (sepertiga atas), "center" (tengah), "bottom" (sepertiga bawah), atau "left" / "right" (pita tegak
   di sisi kiri/kanan, untuk teks vertikal di samping HP yang berdiri).
2. Kalau di dekat area itu ada tepi produk/HP yang jelas MIRING, beri sudut teks (derajat, -90 sampai 90,
   positif = searah jarum jam) supaya teks sejajar tepi itu, mis. HP berdiri tegak di sisi kiri -> teks vertikal
   di sampingnya (-90 atau 90). Kalau tidak ada tepi miring yang jelas, 0.
Jawab JSON: {{"area": "top", "angle": 0, "why": "alasan singkat"}}"""
AREAS = ("top", "center", "bottom", "left", "right")


def _frame(path, t, out, cw, ch, W, H, sx):
    """Frame detik t, di-crop ke rasio sequence (geser horizontal ke subjek), lebar 360."""
    vf = "scale=360:-2"
    if cw and ch and cw / ch > W / H + 0.02:
        w = ch * W / H
        x = min(max(sx * cw - w / 2, 0), cw - w)
        vf = f"crop={int(w)}:{int(ch)}:{int(x)}:0," + vf
    r = subprocess.run([ffmpeg(), "-v", "error", "-y", "-ss", f"{max(0.0, t):.3f}", "-i", path, "-frames:v", "1",
                        "-vf", vf, out], capture_output=True, creationflags=_NO_WINDOW)
    return r.returncode == 0 and os.path.exists(out)


def shot_at(shots, t):
    return next((s for s in shots if s["rec_in"] - 1e-6 <= t < s["rec_out"]), None)


def place(cfg, items, shots, clipmap, W, H, out_dir):
    """Isi position/data.angle judul keyword yang belum punya position dari storyboard. Hasil: jumlah diubah."""
    todo = [x for x in items if x["type"] == "keyword" and x["status"] != "dibatalkan" and not x.get("pos_fixed")]
    if not todo:
        return 0
    cpath = os.path.join(out_dir, "keyword_layout.json")
    cache = read_json(cpath, {}) or {}
    prov, asked, n = None, 0, 0
    tmp = tempfile.mkdtemp(prefix="autocut_kw_")
    for x in todo:
        mid = x["start"] + (x.get("dur") or 2.0) / 2
        s = shot_at(shots, mid)
        if not s:
            continue
        c = clipmap[s["clip"]]
        ts = s["src_in"] + (mid - s["rec_in"])
        text = " / ".join(v for v in ((x.get("data") or {}).get("text"), (x.get("data") or {}).get("sub")) if v)
        key = f"{c['path']}@{ts:.1f}|{text}"
        if key not in cache:
            jpg = os.path.join(tmp, f"kw{asked}.jpg")
            if not _frame(c["path"], ts, jpg, c.get("width"), c.get("height"), W, H, s.get("subject_x") or 0.5):
                continue
            prov = prov or providers.make(cfg["ai"]["caption"], cfg["api_keys"])
            try:
                meta = json.dumps({"clip": os.path.basename(c["path"]), "t": round(ts, 1)})
                ans = extract_json(prov.chat("Jawab hanya JSON.", PROMPT.format(
                    meta=meta, text=text, orient="vertikal 9:16" if H > W else "horizontal 16:9"), [jpg],
                    max_tokens=120)) or {}
                asked += 1
            except Exception as e:
                warn(f"posisi judul {x['row']} gagal dianalisis: {e}")
                continue
            area = str(ans.get("area") or "top").lower()
            try:
                ang = max(-90.0, min(90.0, float(ans.get("angle") or 0)))
            except (TypeError, ValueError):
                ang = 0.0
            cache[key] = {"area": area if area in AREAS else "top", "angle": round(ang),
                          "why": str(ans.get("why") or "")[:160]}
        r = cache[key]
        x["position"] = r["area"]
        x.setdefault("data", {})
        if not x["data"].get("angle_fixed"):
            x["data"]["angle"] = r["angle"] if abs(r["angle"]) >= 15 else 0
            if r["area"] in ("left", "right") and abs(x["data"]["angle"]) < 60:
                x["data"]["angle"] = -90 if r["area"] == "left" else 90     # pita samping = teks vertikal
            elif abs(x["data"]["angle"]) > 45 and r["area"] not in ("left", "right"):
                x["position"] = "left" if x["data"]["angle"] < 0 else "right"   # teks tegak butuh pita samping
        x["note"] = (x.get("note") + "; " if x.get("note") else "") + \
            f"posisi {r['area']}" + (f", miring {r['angle']}°" if x["data"]["angle"] else "") + \
            (f" (AI: {r['why']})" if r.get("why") else "")
        n += 1
    write_json(cpath, cache)
    if n:
        log(f"    Posisi judul keyword: {n} disesuaikan dengan B-roll ({asked} frame dianalisis AI)")
    return n


LABEL_PROMPT = """TASK:LABEL_PLACE
META:{meta}
Frame ini potongan B-roll video {orient} persis seperti tampil di layar. Di atas objek-objek ini akan ditaruh label
nama: {names}.
Untuk TIAP nama, temukan objeknya (HP / produk / bagian yang dimaksud) di frame. Beri titik TENGAH horizontal objek
(x) dan TEPI ATAS objek (y), angka 0-1 terhadap frame (0 = kiri/atas). Kalau ada beberapa HP mirip tanpa tanda,
urutkan sesuai urutan nama dari kiri ke kanan. Objek tidak terlihat -> "found": false.
Jawab JSON: {{"items": [{{"text": "nama", "x": 0.3, "y": 0.4, "found": true}}]}}"""


def place_labels(cfg, items, shots, clipmap, W, H, out_dir):
    """Isi x/y tiap label dari AI vision (frame tengah tampilnya). Item yang x/y-nya ditulis tidak diubah."""
    todo = [x for x in items if x["type"] == "label" and x["status"] != "dibatalkan"
            and any("x" not in it or "y" not in it for it in (x.get("data") or {}).get("items") or [])]
    if not todo:
        return 0
    cpath = os.path.join(out_dir, "label_layout.json")
    cache = read_json(cpath, {}) or {}
    prov, asked, n = None, 0, 0
    tmp = tempfile.mkdtemp(prefix="autocut_lb_")
    for x in todo:
        mid = x["start"] + (x.get("dur") or 2.0) / 2
        s = shot_at(shots, mid)
        if not s:
            continue
        c = clipmap[s["clip"]]
        ts = s["src_in"] + (mid - s["rec_in"])
        names = [it["text"] for it in x["data"]["items"]]
        key = f"{c['path']}@{ts:.1f}|{' / '.join(names)}"
        if key not in cache:
            jpg = os.path.join(tmp, f"lb{asked}.jpg")
            if not _frame(c["path"], ts, jpg, c.get("width"), c.get("height"), W, H, s.get("subject_x") or 0.5):
                continue
            prov = prov or providers.make(cfg["ai"]["caption"], cfg["api_keys"])
            try:
                meta = json.dumps({"clip": os.path.basename(c["path"]), "t": round(ts, 1), "n": len(names)})
                ans = extract_json(prov.chat("Jawab hanya JSON.", LABEL_PROMPT.format(
                    meta=meta, names=", ".join(f'"{v}"' for v in names),
                    orient="vertikal 9:16" if H > W else "horizontal 16:9"), [jpg], max_tokens=300)) or {}
                asked += 1
            except Exception as e:
                warn(f"posisi label {x['row']} gagal dianalisis: {e}")
                continue
            got = []
            for i, it in enumerate((ans.get("items") or [])[:len(names)]):
                try:
                    got.append(None if it.get("found") is False else
                               {"x": round(max(0.0, min(1.0, float(it["x"]))), 3),
                                "y": round(max(0.0, min(1.0, float(it["y"]))), 3)})
                except (TypeError, ValueError, KeyError, AttributeError):
                    got.append(None)
            cache[key] = got
        got = cache[key]
        miss = []
        for i, it in enumerate(x["data"]["items"]):
            if "x" in it and "y" in it:
                continue
            pos = got[i] if i < len(got) else None
            if pos:
                it.setdefault("x", pos["x"])
                it.setdefault("y", pos["y"])
            else:
                miss.append(it["text"])
        x["note"] = (x.get("note") + "; " if x.get("note") else "") + "posisi label dari B-roll" + \
            (f" (tidak terlihat: {', '.join(miss)} -> posisi rata)" if miss else "")
        n += 1
    write_json(cpath, cache)
    if n:
        log(f"    Posisi label: {n} grafis ditaruh di atas objeknya ({asked} frame dianalisis AI)")
    return n

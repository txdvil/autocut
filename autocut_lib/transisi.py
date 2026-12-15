"""Transisi video dari folder aset user (opsi `transitions`, default mati).

Folder aset: satu subfolder per jenis (glitch, light_leaks, shape, ...), isinya video ber-alpha (ProRes 4444,
QuickTime Animation/PNG). Tiap file diukur SEKALI (cache `_autocut_transisi.json` di folder aset):
durasi, fps, ukuran, dan seberapa penuh alpha menutup layar per frame. Titik potong klip diletakkan di tengah
rentang "menutup penuh" (>= 97%), atau di puncak tutupan kalau tidak pernah penuh (film burn = aksen).

Tidak ada pilihan acak. Titik transisi:
- Shorts (storyboard): pergantian baris storyboard (batas cut antarbaris), jarak minimal `min_gap`.
- Video panjang: cut yang jatuh di akhir kalimat (kata sebelumnya berakhir . ! ?) atau di jeda VO >= `pause_sec`;
  akhir kalimat lalu jeda terpanjang didahulukan, jarak minimal `min_gap`.
- Tidak di titik yang jendela transisinya bertabrakan dengan grafis yang sedang tampil.
Jenis transisi: field `transition` di storyboard (jenis, nama file, atau false) > aturan `categories`
(hook / bagian baru / kontras / teknis / default; urutan = preferensi, jenis yang sama tidak berurutan).
File: yang muat di jendela, durasi terlihat paling dekat ke target, paling jarang dipakai, lalu nama.

Frekuensi (`frequency`): jarang | sedang (default, perilaku awal) | sering | setiap_cut. "sering" dan
"setiap_cut" juga memakai cut DI DALAM baris / di tengah kalimat (batas baris & akhir kalimat tetap didahulukan)
dan target durasi lebih pendek supaya muat di antara cut yang rapat. `max_ratio` (0-1) membatasi jumlah
transisi terhadap jumlah cut. `min_gap` / `target_sec` yang ditulis di config selalu menang atas preset.
"""
import os
import re
import subprocess

from .media import _NO_WINDOW, ffmpeg, ffprobe, probe
from .util import log, read_json, warn, write_json

CACHE = "_autocut_transisi.json"
EXTS = (".mov", ".mp4", ".mxf", ".webm", ".avi", ".mkv")
FULL = 97          # % tutupan yang dianggap "menutup penuh"
EDGE = 2           # % tutupan minimal untuk dianggap mulai/selesai terlihat

# frequency -> (min_gap Shorts, min_gap panjang, target Shorts, target panjang, semua cut ikut kandidat)
FREQ = {
    "jarang": (8.0, 30.0, 1.0, 1.5, False),
    "sedang": (4.0, 12.0, 1.0, 1.5, False),
    "sering": (2.5, 6.0, 0.8, 1.1, True),
    "setiap_cut": (0.0, 0.0, 0.6, 0.8, True),
}

DEFAULTS = {
    "enabled": False,
    "folder": "",                # folder aset, mis. ".../Aset/transisi"
    "frequency": "sedang",       # jarang | sedang | sering | setiap_cut (lihat FREQ)
    "max_ratio": None,           # maks bagian cut yang diberi transisi (0-1), mis. 0.3
    "min_gap": None,             # detik antartransisi (default dari frequency; sedang: Shorts 4, panjang 12)
    "pause_sec": 0.35,           # video panjang: jeda VO minimal di titik potong (selain akhir kalimat)
    "target_sec": None,          # durasi terlihat ideal (default: Shorts 1,0, panjang 1,5)
    "categories": {
        "hook": ["glitch"],                                   # cut pertama setelah hook (Shorts)
        "section": ["light_leaks", "fluid_liquid"],           # bagian baru (chapter / jeda VO panjang)
        "contrast": ["shape", "glitch"],                      # tapi / namun / kekurangannya ...
        "tech": ["futuristic_leak", "glitch"],                # angka+satuan, chipset, benchmark, gaming ...
        "default": ["light_leaks", "futuristic_leak", "shape"],
    },
}

_CONTRAST = re.compile(r"\b(tapi|tetapi|namun|sayangnya|kekurangan\w*|minus\w*|sebaliknya|bedanya|masalahnya|"
                       r"sisi lain|kelemahan\w*)\b", re.I)
_TECH = re.compile(r"\b(\d+([.,]\d+)?\s?(mah|ghz|hz|fps|gb|tb|mp|w|watt|nits|inci|inch)|chipset|prosesor|snapdragon|"
                   r"dimensity|helio|benchmark|antutu|geekbench|gaming|game|performa|fps|refresh|kamera)\b", re.I)


def tcfg(cfg):
    t = {**DEFAULTS, **(cfg.get("transitions") or {})}
    t["categories"] = {**DEFAULTS["categories"], **((cfg.get("transitions") or {}).get("categories") or {})}
    return t


# ---------------------------------------------------------------- profil aset
def _has_alpha(path):
    r = subprocess.run([ffprobe(), "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=pix_fmt", "-of", "csv=p=0", path], capture_output=True, text=True,
                       creationflags=_NO_WINDOW)
    pf = r.stdout.strip().lower()
    return bool(re.match(r"^(argb|rgba|abgr|bgra|ya|yuva|gbrap|pal8)", pf))


def _coverage(path):
    """Persen tutupan alpha per frame (0-100); daftar kosong kalau file tidak punya alpha."""
    info = probe(path)
    if not _has_alpha(path):
        return info, []
    r = subprocess.run([ffmpeg(), "-nostdin", "-v", "error", "-i", path, "-vf",
                        "scale=96:54,format=rgba,alphaextract,signalstats,"
                        "metadata=print:key=lavfi.signalstats.YAVG:file=-", "-f", "null", "-"],
                       capture_output=True, text=True, creationflags=_NO_WINDOW)
    vals = [float(m) / 2.55 for m in re.findall(r"YAVG=([0-9.]+)", r.stdout + r.stderr)]
    return info, [round(v, 1) for v in vals]


def profile(path, info, cov):
    fps = float(info.get("fps") or 30.0)
    n = len(cov)
    peak = max(cov) if cov else 0.0
    full = [i for i, v in enumerate(cov) if v >= FULL]
    if full:
        # rentang penuh pertama yang tidak terputus
        a = b = full[0]
        while b + 1 < n and cov[b + 1] >= FULL:
            b += 1
        align = (a + b) // 2
    else:
        a = b = align = cov.index(peak) if cov else 0
    vis = [i for i, v in enumerate(cov) if v >= EDGE]
    fin = vis[0] if vis else 0
    fout = (vis[-1] + 1) if vis else n
    fin, fout = min(fin, align), max(fout, align + 1)
    return {"fps": fps, "frames": n, "duration": round(info.get("duration") or n / fps, 4),
            "width": info.get("width"), "height": info.get("height"), "peak": round(peak, 1),
            "full": peak >= FULL, "full_from": a, "full_to": b, "align": align, "in": fin, "out": fout}


def load_assets(folder, force=False):
    """{jenis: [profil, ...]} dari subfolder `folder`. File tanpa alpha dilewati (warn)."""
    if not folder or not os.path.isdir(folder):
        raise SystemExit(f"[X] Folder transisi tidak ditemukan: {folder}")
    cache_path = os.path.join(folder, CACHE)
    cache = {} if force else (read_json(cache_path, {}) or {})
    out, todo = {}, []
    for cat in sorted(os.listdir(folder)):
        d = os.path.join(folder, cat)
        if not os.path.isdir(d) or cat.startswith(("_", ".")):
            continue
        for dp, _, files in os.walk(d):
            for fn in sorted(files):
                if os.path.splitext(fn)[1].lower() in EXTS and not fn.startswith("._"):
                    todo.append((cat, os.path.join(dp, fn)))
    measured = 0
    for cat, path in todo:
        rel = os.path.relpath(path, folder).replace("\\", "/")
        stamp = [os.path.getsize(path), int(os.path.getmtime(path))]
        c = cache.get(rel)
        if not c or c.get("stamp") != stamp:
            info, cov = _coverage(path)
            if not cov or max(cov) < 30:
                c = {"stamp": stamp, "skip": "tanpa alpha / tidak menutup layar"}
            else:
                c = {"stamp": stamp, **profile(path, info, cov)}
            cache[rel] = c
            measured += 1
        if c.get("skip"):
            continue
        out.setdefault(cat, []).append({**c, "category": cat, "rel": rel, "path": path,
                                        "name": os.path.splitext(os.path.basename(path))[0]})
    for rel in [k for k in cache if not os.path.exists(os.path.join(folder, k))]:
        del cache[rel]
    if measured:
        write_json(cache_path, cache)
    skipped = sum(1 for c in cache.values() if c.get("skip"))
    log(f"    Aset transisi: {sum(len(v) for v in out.values())} file, {len(out)} jenis "
        f"({', '.join(f'{k} {len(v)}' for k, v in out.items())})"
        + (f", {measured} baru diukur" if measured else "") + (f", {skipped} dilewati" if skipped else ""))
    return out


def window(a):
    """(detik sebelum titik potong, detik sesudahnya) yang terlihat."""
    return (a["align"] - a["in"]) / a["fps"], (a["out"] - a["align"]) / a["fps"]


# ---------------------------------------------------------------- titik & pilihan
def _cuts(shots):
    """Batas antar shot yang berurutan dan berbeda klip/bagian: [(waktu, indeks shot sesudahnya)]."""
    out = []
    for i in range(1, len(shots)):
        a, b = shots[i - 1], shots[i]
        if abs(a["rec_out"] - b["rec_in"]) < 0.02:
            out.append((b["rec_in"], i))
    return out


def _pause_at(words, t):
    """Jeda VO (detik) di sekitar waktu t: selisih kata yang berakhir sebelum t dan kata sesudahnya."""
    before = [w for w in words if w["e"] <= t + 0.15]
    after = [w for w in words if w["s"] >= t - 0.15]
    if not before or not after:
        return 9.0
    return max(0.0, after[0]["s"] - before[-1]["e"])


def _sentence_end(words, t):
    before = [w for w in words if w["e"] <= t + 0.15]
    return bool(before) and bool(re.search(r"[.!?…]$", before[-1]["w"].strip()))


def _text_after(words, t, n=10):
    return " ".join(w["w"] for w in words if w["s"] >= t - 0.15)[:200] if n else ""


def _busy(graphics, t0, t1):
    for g in graphics or []:
        if g.get("status") == "dibatalkan" or g.get("persistent"):
            continue
        if g["start"] < t1 and t0 < g["start"] + g["dur"]:
            return g
    return None


def plan(cfg, shots, beats, transcript, sb=None, graphics=None, vertical=False, assets=None):
    """Daftar transisi: [{time, category, file, rel, start, end, src_in, reason, row}]."""
    T = tcfg(cfg)
    assets = assets if assets is not None else load_assets(T["folder"])
    if not assets:
        warn("Folder transisi tidak berisi video ber-alpha -> transisi dilewati")
        return []
    shorts = sb is not None
    freq = str(T.get("frequency") or "sedang").lower().replace(" ", "_")
    if freq not in FREQ:
        warn(f"transitions.frequency '{freq}' tidak dikenal (jarang/sedang/sering/setiap_cut) -> sedang")
        freq = "sedang"
    gs, gl, ts, tl, all_cuts = FREQ[freq]
    min_gap = float(T["min_gap"] if T["min_gap"] is not None else (gs if shorts else gl))
    target = float(T["target_sec"] if T["target_sec"] is not None else (ts if shorts else tl))
    words = transcript.get("words") or []
    vo_end = transcript.get("duration") or (words[-1]["e"] if words else 0)
    beat_of = {b["id"]: b for b in beats}
    explicit = (sb or {}).get("transition_src") or {}
    chapter_rows = {g["row"] for g in graphics or [] if g.get("type") == "chapter" and g.get("status") != "dibatalkan"}

    # kandidat titik
    cand = []
    cuts = _cuts(shots)
    for t, i in cuts:
        if t < 1.0 or t > vo_end - 0.8:
            continue
        if shorts:
            prev_row = beat_of.get(shots[i - 1]["beat"], {}).get("storyboard")
            row = beat_of.get(shots[i]["beat"], {}).get("storyboard")
            if not row:
                continue
            if row == prev_row:
                if not all_cuts or explicit.get(row) is False:
                    continue
                cand.append({"time": t, "row": row, "pause": _pause_at(words, t), "boundary": False})
                continue
            if explicit.get(row) is False:
                continue
            cand.append({"time": t, "row": row, "pause": _pause_at(words, t), "boundary": True})
        else:
            p = _pause_at(words, t)
            end = _sentence_end(words, t)
            if end or p >= float(T["pause_sec"]) or all_cuts:
                cand.append({"time": t, "row": None, "pause": p, "end": end})
    if shorts:
        order = sorted(cand, key=lambda c: (not (c["boundary"] and c["row"] in explicit), not c["boundary"],
                                            c["time"]))
    else:
        order = sorted(cand, key=lambda c: (not c["end"], -c["pause"], c["time"]))
    limit = None
    if T.get("max_ratio") not in (None, ""):
        limit = max(0, int(round(float(T["max_ratio"]) * len(cuts))))
    hook_row = None
    if shorts and sb.get("rows"):
        hook_row = sb["rows"][1]["id"] if len(sb["rows"]) > 1 else None

    chosen, used, last_cat = [], {}, None
    pool_names = sorted(assets)
    for c in order:
        is_ex = c.get("boundary", True) and c["row"] in explicit
        if limit is not None and len(chosen) >= limit and not is_ex:
            continue
        if any(abs(c["time"] - x["time"]) < min_gap for x in chosen) and not is_ex:
            continue
        txt = _text_after(words, c["time"])
        # jenis
        want, reason, force_file = None, "", None
        bnd = c.get("boundary", True)
        ex = explicit.get(c["row"]) if (c["row"] and bnd) else None
        if isinstance(ex, dict):
            ex = ex.get("type") or ex.get("file")
        if isinstance(ex, str) and ex.strip():
            ex = ex.strip()
            if ex in assets:
                want, reason = [ex], "storyboard"
            else:
                hit = [a for v in assets.values() for a in v if ex.lower() in (a["name"].lower(), a["rel"].lower())]
                if hit:
                    force_file, reason = hit[0], "storyboard (file)"
                else:
                    warn(f"Transisi {c['row']}: '{ex}' tidak ada di folder aset -> pakai aturan")
        if not want and not force_file:
            if shorts and bnd and c["row"] == hook_row:
                key = "hook"
            elif (bnd and c["row"] in chapter_rows) or (not shorts and c["pause"] >= 0.8):
                key = "section"
            elif _CONTRAST.search(txt[:80]):
                key = "contrast"
            elif _TECH.search(txt[:80]):
                key = "tech"
            else:
                key = "default"
            want = [k for k in T["categories"].get(key, []) if k in assets] or \
                [k for k in T["categories"]["default"] if k in assets] or pool_names
            if len(want) > 1 and want[0] == last_cat:
                want = want[1:] + want[:1]
            reason = {"hook": "setelah hook", "section": "bagian baru", "contrast": "VO kontras",
                      "tech": "VO teknis", "default": "umum"}[key] + ("" if bnd else ", cut dalam baris")
        # ruang yang tersedia di sekitar titik (tidak menabrak transisi lain)
        lo = max([x["end"] for x in chosen if x["time"] < c["time"]] + [0.0])
        hi = min([x["start"] for x in chosen if x["time"] > c["time"]] + [vo_end])
        best = None
        cands = [force_file] if force_file else [a for k in want for a in assets[k]]
        for rank, a in enumerate(cands):
            pre, post = window(a)
            t0, t1 = c["time"] - pre, c["time"] + post
            if t0 < lo or t1 > hi:
                continue
            g = _busy(graphics, t0, t1)
            if g and not force_file:
                continue
            cat_rank = want.index(a["category"]) if (not force_file and a["category"] in want) else 0
            score = (cat_rank, used.get(a["rel"], 0), round(abs((pre + post) - target), 2), a["rel"])
            if best is None or score < best[0]:
                best = (score, a, t0, t1)
        if best is None:
            continue
        _, a, t0, t1 = best
        used[a["rel"]] = used.get(a["rel"], 0) + 1
        last_cat = a["category"]
        chosen.append({"time": round(c["time"], 3), "row": c["row"], "category": a["category"], "file": a["path"],
                       "rel": a["rel"], "start": round(t0, 3), "end": round(t1, 3),
                       "src_in": round(a["in"] / a["fps"], 4), "asset": a,
                       "reason": reason + ("" if shorts else (", akhir kalimat" if c.get("end") else "")
                                           + f", jeda VO {c['pause']:.2f} dtk"),
                       "full": a["full"]})
    chosen.sort(key=lambda x: x["time"])
    for x in chosen:
        log(f"    {x['time']:6.2f} dtk  {x['category']:16s} {os.path.basename(x['file'])}  ({x['reason']})")
    log(f"    {len(chosen)} transisi dipasang dari {len(cand)} titik kandidat ({len(cuts)} cut, frekuensi {freq}"
        + (f", maks {limit}" if limit is not None else "") + ")")
    return chosen

"""Sound effect dari folder aset user (opsi `sfx`, default mati). Tahap 2: SFX untuk transisi.

Folder SFX: satu subfolder per jenis (whoosh, glitch, riser, impact, pop, click, tick, shutter, ...). Hanya
subfolder yang disebut di peta `sfx.transitions` yang dipakai, jadi pack lain (mis. meme) tidak pernah dipasang
otomatis. Tiap file diukur SEKALI (cache `_autocut_sfx.json` di folder SFX): durasi, puncak (detik dengan
energi terbesar), awal terdengar, akhir terdengar, dan level puncak (dBFS).

Pemilihan tidak acak: jenis SFX mengikuti jenis transisi (urutan di peta = preferensi), lalu file yang
bentuknya paling cocok dengan jendela transisi (bagian sebelum puncak ~ bagian transisi sebelum titik potong,
bagian sesudah puncak ~ sesudahnya), paling jarang dipakai, lalu nama. Puncak SFX diletakkan TEPAT di titik
potong. Volume: puncak file dinormalkan ke `level_db`.
"""
import os
import subprocess

import numpy as np

from .media import _NO_WINDOW, ffmpeg, probe
from .util import log, read_json, warn, write_json

CACHE = "_autocut_sfx.json"
EXTS = (".wav", ".mp3", ".aif", ".aiff", ".flac", ".m4a", ".ogg")
SR = 8000
WIN = 0.01          # jendela energi 10 ms
FLOOR_DB = 30       # "terdengar" = di atas (puncak - 30 dB)

DEFAULTS = {
    "enabled": False,
    "folder": "",                  # mis. ".../Aset/sfx"
    "level_db": -12.0,             # puncak SFX transisi (dBFS) setelah dinormalkan
    "transitions": {               # jenis transisi -> subfolder SFX (urutan = preferensi)
        "glitch": ["glitch", "whoosh"],
        "shape": ["impact", "whoosh"],
        "light_leaks": ["riser", "whoosh"],
        "futuristic_leak": ["riser", "whoosh"],
        "fluid_liquid": ["whoosh"],
        "film_burn": ["shutter", "whoosh"],
        "*": ["whoosh"],
    },
}


def scfg(cfg):
    user = cfg.get("sfx") or {}
    s = {**DEFAULTS, **user}
    s["transitions"] = {**DEFAULTS["transitions"], **(user.get("transitions") or {})}
    return s


def measure(path):
    """Profil bunyi: durasi, onset, puncak, akhir (detik) dan level puncak (dBFS)."""
    r = subprocess.run([ffmpeg(), "-nostdin", "-v", "error", "-i", path, "-ac", "1", "-ar", str(SR), "-f", "f32le",
                        "-"], capture_output=True, creationflags=_NO_WINDOW)
    x = np.frombuffer(r.stdout, dtype=np.float32)
    if x.size < SR * WIN * 2:
        return None
    n = int(SR * WIN)
    m = x[: x.size // n * n].reshape(-1, n)
    rms = np.sqrt((m.astype(np.float64) ** 2).mean(axis=1)) + 1e-9
    db = 20 * np.log10(rms)
    pk = int(db.argmax())
    loud = np.where(db >= db[pk] - FLOOR_DB)[0]
    peak_db = float(20 * np.log10(np.abs(x).max() + 1e-9))
    return {"duration": round(x.size / SR, 3), "onset": round(loud[0] * WIN, 3), "peak": round(pk * WIN, 3),
            "end": round((loud[-1] + 1) * WIN, 3), "peak_db": round(peak_db, 1)}


def load(folder, wanted_dirs, force=False):
    """{subfolder: [profil]} hanya untuk subfolder di `wanted_dirs`."""
    if not folder or not os.path.isdir(folder):
        raise SystemExit(f"[X] Folder SFX tidak ditemukan: {folder}")
    cache_path = os.path.join(folder, CACHE)
    cache = {} if force else (read_json(cache_path, {}) or {})
    out, measured = {}, 0
    for sub in sorted(os.listdir(folder)):
        d = os.path.join(folder, sub)
        if sub not in wanted_dirs or not os.path.isdir(d):
            continue
        for dp, _, files in os.walk(d):
            for fn in sorted(files):
                if os.path.splitext(fn)[1].lower() not in EXTS or fn.startswith("._"):
                    continue
                path = os.path.join(dp, fn)
                rel = os.path.relpath(path, folder).replace("\\", "/")
                stamp = [os.path.getsize(path), int(os.path.getmtime(path))]
                c = cache.get(rel)
                if not c or c.get("stamp") != stamp:
                    prof = measure(path)
                    info = probe(path) if prof else {}
                    c = {"stamp": stamp, **(prof or {"skip": "tidak bisa dibaca / terlalu pendek"}),
                         "sample_rate": info.get("sample_rate") or 48000, "channels": info.get("channels") or 2}
                    cache[rel] = c
                    measured += 1
                if c.get("skip"):
                    continue
                if c["duration"] > 8:
                    continue                     # kompilasi / musik, bukan satu SFX
                out.setdefault(sub, []).append({**c, "kind": sub, "rel": rel, "path": path,
                                                "name": os.path.splitext(fn)[0]})
    for rel in [k for k in cache if not os.path.exists(os.path.join(folder, k))]:
        del cache[rel]
    if measured:
        write_json(cache_path, cache)
    log(f"    Aset SFX: {sum(len(v) for v in out.values())} file "
        f"({', '.join(f'{k} {len(v)}' for k, v in out.items()) or 'tidak ada subfolder yang dipetakan'})"
        + (f", {measured} baru diukur" if measured else ""))
    return out


def for_transitions(cfg, transitions):
    """Isi x['sfx'] tiap transisi: {file, rel, kind, start, end, src_in, gain_db, reason}."""
    S = scfg(cfg)
    m = S["transitions"]
    dirs = {d for v in m.values() for d in v}
    lib = load(S["folder"], dirs)
    if not lib:
        warn("Folder SFX tidak punya subfolder yang dipetakan (mis. whoosh) -> SFX transisi dilewati")
        return 0
    used, n = {}, 0
    for x in transitions:
        a = x.get("asset") or {}
        pre_t = (a.get("align", 0) - a.get("in", 0)) / a.get("fps", 30) if a else 0.5
        post_t = (a.get("out", 0) - a.get("align", 0)) / a.get("fps", 30) if a else 0.5
        kinds = [k for k in (m.get(x["category"]) or m.get("*") or []) if k in lib]
        best = None
        for rank, k in enumerate(kinds):
            for s in lib[k]:
                pre, post = s["peak"] - s["onset"], s["end"] - s["peak"]
                if x["time"] - s["peak"] < 0:
                    continue
                fit = abs(pre - pre_t) + 0.5 * abs(post - post_t)
                score = (rank, used.get(s["rel"], 0), round(fit, 2), s["rel"])
                if best is None or score < best[0]:
                    best = (score, s)
        if best is None:
            continue
        s = best[1]
        used[s["rel"]] = used.get(s["rel"], 0) + 1
        gain = max(-30.0, min(6.0, float(S["level_db"]) - s["peak_db"]))
        start = x["time"] - s["peak"] + s["onset"]
        x["sfx"] = {"file": s["path"], "rel": s["rel"], "kind": s["kind"], "start": round(start, 3),
                    "end": round(x["time"] - s["peak"] + s["end"], 3), "src_in": s["onset"],
                    "gain_db": round(gain, 1), "info": s,
                    "reason": f"{s['kind']} untuk {x['category']}; puncak di titik potong; "
                              f"sebelum puncak {s['peak'] - s['onset']:.2f} dtk vs transisi {pre_t:.2f} dtk"}
        n += 1
        log(f"    SFX {x['time']:6.2f} dtk  {s['rel']}  ({gain:+.1f} dB)")
    log(f"    {n} SFX transisi dipasang")
    return n


def tracks(items):
    """Bagi klip SFX ke track sesedikit mungkin tanpa tumpang tindih: [[sfx, ...], ...]."""
    lanes = []
    for s in sorted(items, key=lambda s: s["start"]):
        for lane in lanes:
            if lane[-1]["end"] <= s["start"] + 1e-6:
                lane.append(s)
                break
        else:
            lanes.append([s])
    return lanes

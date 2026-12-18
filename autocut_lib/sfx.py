"""Sound effect dari folder aset user (opsi `sfx`, default mati). Tahap 2: transisi. Tahap 3: motion graphic
+ nada & energi VO.

Folder SFX: satu subfolder per jenis (whoosh, glitch, riser, impact, pop, click, tick, shutter, ...). Hanya
subfolder yang disebut di peta `sfx.transitions` yang dipakai, jadi pack lain (mis. meme) tidak pernah dipasang
otomatis. Tiap file diukur SEKALI (cache `_autocut_sfx.json` di folder SFX): durasi, puncak (detik dengan
energi terbesar), awal terdengar, akhir terdengar, dan level puncak (dBFS).

Pemilihan tidak acak: jenis SFX mengikuti jenis transisi (urutan di peta = preferensi), lalu file yang
bentuknya paling cocok dengan jendela transisi (bagian sebelum puncak ~ bagian transisi sebelum titik potong,
bagian sesudah puncak ~ sesudahnya), paling jarang dipakai, lalu nama. Puncak SFX diletakkan TEPAT di titik
potong. Volume: puncak file dinormalkan ke `level_db`.

Tahap 3 (grafis): jenis SFX per tipe grafis (`sfx.graphics`), puncak bunyi di MOMEN KUNCI animasinya
(`KEY`: pop selesai membesar, lingkaran highlight selesai tergambar, angka `to` from_to, batang selesai tumbuh,
...), bagian sebelum puncak ~ waktu dari grafis muncul sampai momen kunci. Nada VO tiap titik dinilai AI
(`ai.planner`, satu panggilan teks: antusias/kagum/netral/serius/kecewa/lucu; `sfx.tone`) dan energi VO diukur
kode (RMS VO di sekitar titik vs median VO). Nada: subfolder `sfx.tone_folders` (mis. `kecewa`, `lucu`
yang Anda isi sendiri) didahulukan kalau ada, dan volume digeser (`TONE_DB`). Energi: ±3 dB.
"""
import json
import re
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
    "level_db_graphics": -15.0,    # puncak SFX grafis (lebih pelan dari transisi)
    "tone": True,                  # nilai nada VO dengan AI (1 panggilan teks per video)
    "graphics": {                  # tipe grafis -> subfolder SFX (urutan = preferensi)
        "pop_text": ["pop", "click"], "big_number": ["pop", "impact"], "counter": ["tick", "pop"],
        "keyword": ["pop", "click"], "keyword:zoom_blur": ["pop", "swish", "click"],
        "keyword:slide_cross": ["swish", "whoosh", "pop"], "keyword:danger": ["impact", "boom", "pop"],
        "keyword:scramble": ["glitch", "tick", "click"], "cta": ["click", "pop"], "label": ["pop", "click"], "photo_cards": ["swish", "whoosh", "pop"],
        "window": ["pop", "whoosh", "click"], "keyword:stack": ["swish", "whoosh", "pop"],
        "from_to": ["swipe", "whoosh", "pop"], "box": ["click", "pop"], "spec_card": ["click", "pop"],
        "compare_labels": ["click", "pop"], "bar_chart": ["riser", "click"], "highlight": ["draw", "ding", "click"],
        "chapter": ["impact", "whoosh"], "source_card": ["shutter", "click"], "line_chart": ["riser", "click"],
        "battery_hud": [], "*": ["pop", "click"],
    },
    "tone_folders": {              # nada VO -> subfolder yang didahulukan (kalau ada isinya)
        "kecewa": ["kecewa"], "lucu": ["lucu"], "kagum": ["kagum"], "antusias": [], "serius": [], "netral": [],
    },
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


TONES = ("antusias", "kagum", "netral", "serius", "kecewa", "lucu")
TONE_DB = {"antusias": 2.0, "kagum": 1.0, "netral": -2.0, "serius": 0.0, "kecewa": -1.0, "lucu": 0.0}
# detik dari grafis muncul sampai momen kunci animasinya (dari template grafik/*.html)
KEY = {"pop_text": 0.1, "big_number": 0.1, "counter": 0.0, "from_to": 0.3, "box": 0.1, "spec_card": 0.1,
       "compare_labels": 0.1, "bar_chart": 0.4, "highlight": 0.25, "chapter": 0.0, "source_card": 0.0,
       "line_chart": 0.1, "cta": 0.7, "label": 0.06, "photo_cards": 0.1, "window": 0.1}
KEY_ANIM = {"pop": 0.0, "zoom_blur": 0.17, "slide_cross": 0.4, "scramble": 0.0, "stack": 0.06}


def key_offset(g):
    """Detik dari grafis muncul sampai momen kunci animasinya."""
    if g.get("type") == "keyword":
        d = g.get("data") or {}
        if d.get("anim") == "scramble" and d.get("from"):
            return 0.35                       # kata awal tampil dulu, acak huruf mulai di 0,35 dtk
        return KEY_ANIM.get(d.get("anim") or "pop", 0.0)
    if g.get("type") == "cta":
        return float((g.get("data") or {}).get("click") or 0.7)
    return KEY.get(g.get("type"), 0.1)


def repeats(g):
    """Bunyi tambahan (detik setelah bunyi pertama): stack = 1 bunyi per kartu berikutnya."""
    d = g.get("data") or {}
    if g.get("type") == "label":
        n, step = len(d.get("items") or []), float(d.get("step", 0.12))
    elif g.get("type") == "photo_cards":
        from .grafis import card_step
        n, step = len(d.get("image_paths") or d.get("images") or []), card_step(d, g.get("dur"))
    elif g.get("type") == "keyword" and d.get("anim") == "stack":
        from .grafis import STACK_STEP
        n = len(d.get("items") or [d.get("text"), d.get("sub")])
        step = float(d.get("step", STACK_STEP))
    else:
        return []
    return [round(i * step, 3) for i in range(1, n) if i * step < (g.get("dur") or 9) - 0.1]


def expand(items):
    """Klip SFX untuk XML/preview: tiap s['repeat'] jadi salinan yang digeser."""
    out = []
    for s in items:
        out.append(s)
        for off in s.get("repeat") or []:
            out.append({**s, "start": round(s["start"] + off, 3), "end": round(s["end"] + off, 3),
                        "key": round(s.get("key", s["start"]) + off, 3), "repeat": []})
    return out


def graphic_kinds(m, g):
    """Subfolder SFX untuk grafis: keyword:danger / keyword:<anim> didahulukan, lalu tipe, lalu "*"."""
    if g.get("type") == "keyword":
        d = g.get("data") or {}
        for k in ([f"keyword:danger"] if d.get("color") == "danger" else []) + [f"keyword:{d.get('anim') or 'pop'}"]:
            if m.get(k):
                return m[k]
    return m.get(g["type"], m.get("*", []))


def scfg(cfg):
    user = cfg.get("sfx") or {}
    s = {**DEFAULTS, **user}
    for k in ("transitions", "graphics", "tone_folders"):
        s[k] = {**DEFAULTS[k], **(user.get(k) or {})}
    return s


# ---------------------------------------------------------------- nada & energi VO
TONE_PROMPT = """TASK:VO_TONE
Kamu editor video review gadget. Untuk tiap potongan narasi VO di bawah, tentukan NADA bicaranya saat itu:
antusias (semangat, kejutan positif), kagum (terkesan, hasil bagus), netral (informasi biasa), serius
(peringatan, hal penting), kecewa (kekurangan, hasil buruk), lucu (bercanda, sindiran ringan).
POINTS_JSON:{points}
END_POINTS
Jawab JSON: {{"tones": {{"<id>": "<nada>", ...}}}}"""


def vo_tone(cfg, points):
    """points [{id, text}] -> {id: nada}. AI planner; gagal -> semua netral."""
    if not points:
        return {}
    from . import providers
    from .util import extract_json
    try:
        prov = providers.make(cfg["ai"]["planner"], cfg["api_keys"])
        data = extract_json(prov.chat("Jawab hanya JSON.", TONE_PROMPT.format(
            points=json.dumps(points, ensure_ascii=False)), max_tokens=40 * len(points) + 100))
        got = data.get("tones") or {}
    except Exception as e:
        warn(f"nada VO tidak bisa dinilai AI ({e}) -> netral")
        got = {}
    return {p["id"]: (str(got.get(p["id"], "")).strip().lower() if str(got.get(p["id"], "")).strip().lower()
                      in TONES else "netral") for p in points}


def mock_tone(prompt):
    pts = json.loads(prompt.split("POINTS_JSON:", 1)[1].split("\nEND_POINTS", 1)[0])
    out = {}
    for p in pts:
        t = p["text"].lower()
        out[p["id"]] = ("kecewa" if re.search(r"kekurangan|sayangnya|tidak responsif|redup|minus", t) else
                        "antusias" if "!" in p["text"] or re.search(r"langsung|keren|wow|gila", t) else "netral")
    return json.dumps({"tones": out})


class VoEnergy:
    """Energi VO (dB relatif median VO yang tidak senyap) di sekitar waktu t."""

    def __init__(self, path):
        self.db = None
        try:
            r = subprocess.run([ffmpeg(), "-nostdin", "-v", "error", "-i", path, "-ac", "1", "-ar", str(SR), "-f",
                                "f32le", "-"], capture_output=True, creationflags=_NO_WINDOW)
            x = np.frombuffer(r.stdout, dtype=np.float32)
            n = int(SR * 0.05)
            m = x[: x.size // n * n].reshape(-1, n).astype(np.float64)
            db = 20 * np.log10(np.sqrt((m ** 2).mean(axis=1)) + 1e-9)
            voiced = db[db > db.max() - 35]
            if db.max() > -60 and voiced.size:
                self.db, self.med = db, float(np.median(voiced))
        except Exception:
            self.db = None

    def at(self, t, half=0.5):
        if self.db is None:
            return None
        a, b = max(0, int((t - half) / 0.05)), int((t + half) / 0.05) + 1
        seg = self.db[a:b]
        return None if not seg.size else round(float(seg.max()) - self.med, 1)


def _words_text(words, t0, t1):
    return " ".join(w["w"] for w in words if t0 - 0.05 <= w["s"] < t1)[:240]


def _gain(base, peak_db, tone, energy):
    g = float(base) - peak_db + TONE_DB.get(tone or "netral", 0.0)
    if energy is not None:
        g += max(-3.0, min(2.0, energy * 0.5))
    return round(max(-30.0, min(6.0, g)), 1)


def assess(cfg, transcript, transitions, graphics):
    """Isi x['tone'] dan x['energy'] untuk transisi & grafis (1 panggilan AI)."""
    S = scfg(cfg)
    words = transcript.get("words") or []
    pts, objs = [], {}
    for i, x in enumerate(transitions or []):
        pts.append({"id": f"T{i + 1}", "text": _words_text(words, x["time"] - 2.0, x["time"] + 3.0)})
        objs[f"T{i + 1}"] = x
    for i, g in enumerate(graphics or []):
        if g.get("status") == "dibatalkan":
            continue
        pts.append({"id": f"G{i + 1}", "text": _words_text(words, g.get("row_start", g["start"]),
                                                          g.get("row_end", g["start"] + g["dur"]))})
        objs[f"G{i + 1}"] = g
    tones = vo_tone(cfg, [p for p in pts if p["text"]]) if S["tone"] else {}
    en = VoEnergy(cfg["project"]["vo"])
    for k, x in objs.items():
        x["tone"] = tones.get(k, "netral")
        t = x["time"] if "time" in x else x["start"] + key_offset(x)
        x["energy"] = en.at(t)
    if tones:
        log("    Nada VO: " + ", ".join(f"{k} {v}" for k, v in tones.items()))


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


def kinds_of(sub, wanted):
    """Jenis yang dilayani subfolder: namanya sama, atau MENGANDUNG nama jenis (mis. `popclicktick` -> pop,
    click, tick; `whoosh pack` -> whoosh)."""
    name = sub.lower()
    return [k for k in sorted(wanted) if k and (k == name or k in name)]


def load(folder, wanted_dirs, force=False):
    """{jenis: [profil]} hanya untuk subfolder yang melayani jenis di `wanted_dirs` (lihat kinds_of)."""
    if not folder or not os.path.isdir(folder):
        raise SystemExit(f"[X] Folder SFX tidak ditemukan: {folder}")
    cache_path = os.path.join(folder, CACHE)
    cache = {} if force else (read_json(cache_path, {}) or {})
    out, measured = {}, 0
    for sub in sorted(os.listdir(folder)):
        d = os.path.join(folder, sub)
        kinds = kinds_of(sub, wanted_dirs)
        if not kinds or not os.path.isdir(d):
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
                for k in kinds:
                    out.setdefault(k, []).append({**c, "kind": k, "rel": rel, "path": path,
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
    dirs = {d for v in m.values() for d in v} | {d for v in S["tone_folders"].values() for d in v}
    lib = load(S["folder"], dirs)
    if not lib:
        warn("Folder SFX tidak punya subfolder yang dipetakan (mis. whoosh) -> SFX transisi dilewati")
        return 0
    used, n = {}, 0
    for x in transitions:
        a = x.get("asset") or {}
        pre_t = (a.get("align", 0) - a.get("in", 0)) / a.get("fps", 30) if a else 0.5
        post_t = (a.get("out", 0) - a.get("align", 0)) / a.get("fps", 30) if a else 0.5
        tone_dirs = S["tone_folders"].get(x.get("tone") or "", [])
        kinds = [k for k in list(tone_dirs) + list(m.get(x["category"]) or m.get("*") or []) if k in lib]
        kinds = list(dict.fromkeys(kinds))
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
        gain = _gain(S["level_db"], s["peak_db"], x.get("tone"), x.get("energy"))
        start = x["time"] - s["peak"] + s["onset"]
        x["sfx"] = {"file": s["path"], "rel": s["rel"], "kind": s["kind"], "start": round(start, 3),
                    "end": round(x["time"] - s["peak"] + s["end"], 3), "src_in": s["onset"],
                    "gain_db": round(gain, 1), "info": s,
                    "reason": f"{s['kind']} untuk {x['category']}; puncak di titik potong; "
                              f"sebelum puncak {s['peak'] - s['onset']:.2f} dtk vs transisi {pre_t:.2f} dtk"
                              + _tone_note(x)}
        n += 1
        log(f"    SFX {x['time']:6.2f} dtk  {s['rel']}  ({gain:+.1f} dB)")
    log(f"    {n} SFX transisi dipasang")
    return n


def _tone_note(x):
    if not x.get("tone"):
        return ""
    e = x.get("energy")
    return f"; VO {x['tone']}" + (f", energi {e:+.0f} dB" if e is not None else "")


def for_graphics(cfg, graphics):
    """Isi g['sfx'] untuk grafis yang dirender: puncak bunyi di momen kunci animasinya."""
    S = scfg(cfg)
    m = S["graphics"]
    dirs = {d for v in m.values() for d in v} | {d for v in S["tone_folders"].values() for d in v}
    lib = load(S["folder"], dirs)
    used, n = {}, 0
    for g in sorted(graphics or [], key=lambda g: g["start"]):
        if g.get("status") == "dibatalkan" or not g.get("file"):
            continue
        base = graphic_kinds(m, g)
        if not base:
            continue
        key_off = key_offset(g)
        key_t = g["start"] + key_off
        tone_dirs = S["tone_folders"].get(g.get("tone") or "", [])
        kinds = list(dict.fromkeys(k for k in list(tone_dirs) + list(base) if k in lib))
        best = None
        for rank, k in enumerate(kinds):
            for s in lib[k]:
                pre, post = s["peak"] - s["onset"], s["end"] - s["peak"]
                if key_t - pre < 0 or pre + post > 3.0:
                    continue
                # bunyi tidak boleh mulai jauh sebelum grafis muncul, dan sebaiknya tidak lebih lama dari grafisnya
                fit = abs(pre - key_off) + 0.3 * max(0.0, (pre + post) - g["dur"])
                score = (rank, used.get(s["rel"], 0), round(fit, 2), s["rel"])
                if best is None or score < best[0]:
                    best = (score, s)
        if best is None:
            continue
        s = best[1]
        used[s["rel"]] = used.get(s["rel"], 0) + 1
        gain = _gain(S["level_db_graphics"], s["peak_db"], g.get("tone"), g.get("energy"))
        g["sfx"] = {"file": s["path"], "rel": s["rel"], "kind": s["kind"], "start": round(key_t - s["peak"] + s["onset"], 3),
                    "end": round(key_t - s["peak"] + s["end"], 3), "src_in": s["onset"], "gain_db": gain,
                    "info": s, "key": round(key_t, 3), **({"repeat": repeats(g)} if repeats(g) else {}),
                    "reason": f"{s['kind']} untuk {g['type']}; puncak di momen kunci (+{key_off:.2f} dtk)"
                              + _tone_note(g)}
        n += 1
        log(f"    SFX {key_t:6.2f} dtk  {g['row']:4s} {g['type']:14s} {s['rel']}  ({gain:+.1f} dB)")
    log(f"    {n} SFX grafis dipasang")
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

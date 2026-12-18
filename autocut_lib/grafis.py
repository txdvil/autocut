"""Skema `graphic` di storyboard (docs/autocut-spec/SPEC-grafis-autocut.md bagian 1 & 3).

Satu baris storyboard punya nol atau satu `graphic`:
    {"type": "from_to", "trigger_word": "dua puluh enam", "duration_sec": 2.5,
     "data": {"from": "61%/jam", "to": "26%/jam", "label": "SAMBIL DIPAKAI"}, "position": "top"}

Modul ini hanya memvalidasi dan menormalkan. Waktu muncul (langkah 3) dan render (langkah 4) menyusul.
"""
import json
import math
import os
import re

# tipe -> (fase, field data yang wajib ada kalau tidak memakai data_ref)
TYPES = {
    "big_number": (1, ["value"]),
    "counter": (1, ["value"]),
    "from_to": (1, ["from", "to"]),
    "box": (1, ["text"]),
    "pop_text": (1, ["text"]),
    "keyword": (1, ["text"]),
    "cta": (1, []),
    "label": (1, ["items"]),
    "photo_cards": (1, []),
    "window": (1, ["image"]),
    "spec_card": (2, ["title", "lines"]),
    "compare_labels": (2, ["items"]),
    "bar_chart": (2, ["bars"]),
    "chapter": (2, ["name"]),
    "highlight": (2, ["x", "y"]),
    "source_card": (2, ["image"]),
    "battery_hud": (3, ["log"]),
    "line_chart": (3, ["log"]),
}
POSITIONS = ("top", "center", "bottom")
KW_ANIMS = ("pop", "zoom_blur", "slide_cross", "scramble", "stack")
STACK_STEP = 0.3        # detik antar kartu animasi stack (bisa diganti data.step)
# kata yang membuat judul keyword berwarna "danger" (merah) saat dikonversi dari onscreen_text
DANGER_WORDS = ("kekurangan", "minus", "sayangnya", "buruk", "jelek", "lemot", "lambat", "panas", "lag", "boros",
                "mahal", "kecewa", "gagal", "rusak", "parah", "mimpi buruk", "kebanting", "kalah")


def keyword_defaults(data):
    """Lengkapi data keyword: anim otomatis (2 baris -> slide_cross, kata pendek berangka -> zoom_blur, lain
    -> pop), color accent. Deterministik (tidak acak)."""
    d = dict(data)
    if not d.get("anim"):
        t = str(d.get("text") or "")
        d["anim"] = ("slide_cross" if d.get("sub") else
                     "zoom_blur" if len(t) <= 10 and re.search(r"\d", t) else "pop")
    d.setdefault("color", "accent")
    return d
COUNTER_FORMATS = ("number", "duration", "percent")
_NUM = re.compile(r"(Rp\.?\s?)?(\d+(?:[.,]\d+)*)\s*([A-Za-z%\"]+)?", re.I)


def _num01(v):
    try:
        return 0.0 <= float(v) <= 1.0
    except (TypeError, ValueError):
        return False


def _finite_number(value):
    return type(value) in (int, float) and abs(value) <= 2**53 and math.isfinite(value)


def _battery_errors(tp, log):
    minimum = 2 if tp == "line_chart" else 1
    if not isinstance(log, list) or len(log) < minimum:
        return f"{tp}.log perlu minimal {minimum} entri"
    previous, previous_cue, devices = -1, -1, None
    for i, entry in enumerate(log, 1):
        if not isinstance(entry, dict):
            return f"{tp}.log entri {i} harus objek"
        activity, elapsed, percent = (entry.get(k) for k in ("activity", "elapsed_sec", "percent"))
        if not isinstance(activity, str) or not activity.strip():
            return f"{tp}.log entri {i}: activity wajib diisi"
        if not _finite_number(elapsed) or elapsed < 0 or elapsed <= previous:
            return f"{tp}.log entri {i}: elapsed_sec harus nonnegatif dan berurutan naik"
        if tp == "battery_hud":
            cue = entry.get("at_sec", elapsed)
            if not _finite_number(cue) or cue < 0 or cue <= previous_cue:
                return f"{tp}.log entri {i}: waktu tayang at_sec (default elapsed_sec) harus nonnegatif dan berurutan naik"
            previous_cue = cue
        entries = percent if isinstance(percent, dict) else {"": percent}
        if (not entries or (isinstance(percent, dict) and any(not str(k).strip() for k in entries))
                or any(not _finite_number(v) or not 0 <= v <= 100 for v in entries.values())):
            return f"{tp}.log entri {i}: percent harus angka 0–100 atau objek perangkat berisi angka 0–100"
        if devices is not None and entries.keys() != devices:
            return f"{tp}.log entri {i}: daftar perangkat harus konsisten"
        devices, previous = entries.keys(), elapsed
    return None


def validate(rid, g):
    """Periksa satu `graphic`. Hasil: (graphic_bersih, [pesan_error])."""
    errs = []
    if not isinstance(g, dict):
        return None, [f"{rid}: graphic harus berupa objek {{...}}"]
    tp = str(g.get("type") or "").strip().lower()
    if tp not in TYPES:
        return None, [f"{rid}: graphic.type \"{g.get('type')}\" tidak dikenal (pilihan: {', '.join(TYPES)})"]
    out = {"type": tp}
    tw = str(g.get("trigger_word") or "").strip()
    if tw:
        out["trigger_word"] = tw
    if g.get("duration_sec") not in (None, ""):
        try:
            d = float(g["duration_sec"])
            if not 0 < d <= 30:
                raise ValueError
            out["duration_sec"] = d
        except (TypeError, ValueError):
            errs.append(f"{rid}: graphic.duration_sec harus angka detik (0-30)")
    ref = str(g.get("data_ref") or "").strip()
    data = g.get("data")
    if ref:
        if "#" not in ref:
            errs.append(f"{rid}: graphic.data_ref harus berbentuk file.json#jalur.titik, mis. tests.json#battery.sot")
        out["data_ref"] = ref
    if data is None and not ref:
        if TYPES[tp][1]:
            errs.append(f"{rid}: graphic.data wajib diisi untuk tipe {tp} (atau pakai data_ref)")
        data = {}
    if data is not None and not isinstance(data, dict):
        errs.append(f"{rid}: graphic.data harus berupa objek {{...}}")
        data = {}
    if data is not None and not ref:
        miss = [k for k in TYPES[tp][1] if data.get(k) in (None, "", [])]
        if miss:
            errs.append(f"{rid}: graphic.data tipe {tp} belum punya {', '.join(miss)}")
    data = dict(data or {})
    if tp == "counter":
        fmt = str(data.get("format") or "number").lower()
        if fmt not in COUNTER_FORMATS:
            errs.append(f"{rid}: counter.format harus {' | '.join(COUNTER_FORMATS)}")
        data["format"] = fmt
        if not ref:
            try:
                float(str(data.get("value")).replace(",", "."))
            except (TypeError, ValueError):
                errs.append(f"{rid}: counter.value harus angka, mis. 37.27")
    if tp == "keyword":
        data = keyword_defaults(data)
        if data["anim"] not in KW_ANIMS:
            errs.append(f"{rid}: keyword.anim harus {' | '.join(KW_ANIMS)}")
        if data["anim"] == "stack":
            it = data.get("items")
            if it is None and not data.get("sub"):
                errs.append(f"{rid}: keyword stack butuh items (2-5 teks) atau sub")
            elif it is not None and (not isinstance(it, list) or not 2 <= len(it) <= 5
                                     or not all(isinstance(x, (str, int, float)) and str(x).strip() for x in it)):
                errs.append(f"{rid}: keyword.items harus daftar 2-5 teks")
            try:
                if not 0.1 <= float(data.get("step", STACK_STEP)) <= 1.0:
                    raise ValueError
            except (TypeError, ValueError):
                errs.append(f"{rid}: keyword.step harus 0.1-1.0 detik")
        if data.get("from") is not None and not str(data["from"]).strip():
            errs.append(f"{rid}: keyword.from kosong")
        c = str(data.get("color"))
        if c not in ("accent", "danger") and not re.fullmatch(r"#[0-9a-fA-F]{6}", c):
            errs.append(f"{rid}: keyword.color harus accent | danger | #RRGGBB")
        if data.get("angle") not in (None, ""):
            try:
                a = float(data["angle"])
                if not -90 <= a <= 90:
                    raise ValueError
                data["angle"], data["angle_fixed"] = a, True
            except (TypeError, ValueError):
                errs.append(f"{rid}: keyword.angle harus derajat -90..90")
    if tp == "spec_card" and isinstance(data.get("lines"), list) and len(data["lines"]) > 2:
        errs.append(f"{rid}: spec_card maksimal 2 baris")
    if tp == "bar_chart" and isinstance(data.get("bars"), list) and len(data["bars"]) > 6:
        errs.append(f"{rid}: bar_chart maksimal 6 batang")
    if tp == "highlight" and not ref:
        bad = [k for k in ("x", "y", "r", "dim") if k in data and not _num01(data[k])]
        if bad:
            errs.append(f"{rid}: highlight {', '.join(bad)} harus 0-1 (ternormalisasi terhadap frame)")
    if tp == "photo_cards" and not ref:
        if not data.get("images") and not data.get("folder"):
            errs.append(f"{rid}: photo_cards butuh images (2-6 file) atau folder")
        elif data.get("images") is not None and (not isinstance(data["images"], list) or not 2 <= len(data["images"]) <= 6):
            errs.append(f"{rid}: photo_cards.images harus daftar 2-6 file gambar")
    if tp == "label" and not ref and data.get("items") not in (None, "", []):
        it = data["items"]
        if not isinstance(it, list) or not 1 <= len(it) <= 4 or any(
                not (isinstance(x, str) and x.strip()) and not (isinstance(x, dict) and str(x.get("text") or "").strip()
                                                               and all(_num01(x[k]) for k in ("x", "y") if k in x))
                for x in it):
            errs.append(f"{rid}: label.items harus 1-4 teks atau {{text, x 0-1, y 0-1}}")
        else:
            data["items"] = [{"text": x.strip()} if isinstance(x, str) else dict(x) for x in it]
    if tp == "compare_labels" and not ref and data.get("items") not in (None, "", []):
        it = data["items"]
        if not isinstance(it, list) or not 2 <= len(it) <= 4 or any(
                not isinstance(x, dict) or x.get("value") in (None, "") or not _num01(x.get("x")) for x in it):
            errs.append(f"{rid}: compare_labels.items harus 2-4 objek {{value, sub, x 0-1}}")
        elif data.get("highlight") not in (None, "") and not (isinstance(data["highlight"], int)
                                                              and 0 <= data["highlight"] < len(it)):
            errs.append(f"{rid}: compare_labels.highlight harus nomor item (mulai 0)")
    if tp == "bar_chart" and not ref and isinstance(data.get("bars"), list):
        for b in data["bars"]:
            try:
                float(str(b.get("value")).replace(",", ".")) if isinstance(b, dict) and b.get("name") else 1 / 0
            except (TypeError, ValueError, ZeroDivisionError):
                errs.append(f"{rid}: bar_chart.bars harus [{{name, value angka, highlight}}]")
                break
    if tp == "source_card" and not ref and data.get("marks") not in (None, []):
        if not isinstance(data["marks"], list) or any(
                not isinstance(m, dict) or not all(_num01(m.get(k)) for k in ("x", "y", "w", "h"))
                for m in data["marks"]):
            errs.append(f"{rid}: source_card.marks harus [{{x, y, w, h}}] 0-1 terhadap gambar")
    if tp in ("battery_hud", "line_chart") and not ref and "log" in data:
        error = _battery_errors(tp, data["log"])
        if error:
            errs.append(f"{rid}: {error}")
        elif tp == "battery_hud" and isinstance(data["log"][0]["percent"], dict) and "device" in data:
            if not isinstance(data["device"], str) or data["device"] not in data["log"][0]["percent"]:
                errs.append(f"{rid}: battery_hud.device tidak ditemukan di log")
    out["data"] = data
    pos = g.get("position")
    if pos not in (None, ""):
        if isinstance(pos, str) and pos.lower() in POSITIONS:
            out["position"] = pos.lower()
        elif isinstance(pos, dict) and _num01(pos.get("x")) and _num01(pos.get("y")):
            out["position"] = {"x": float(pos["x"]), "y": float(pos["y"])}
        else:
            errs.append(f"{rid}: graphic.position harus top | center | bottom atau {{\"x\": 0-1, \"y\": 0-1}}")
    return out, errs


def from_onscreen_text(text, style="classic"):
    """Kompatibilitas storyboard lama: onscreen_text -> big_number (kalau ada angka) atau pop_text.
    style "keyword" (graphics.onscreen_style): judul keyword; "A / B" -> text A + sub B; kata negatif -> danger."""
    text = str(text or "").strip()
    if not text:
        return None
    if style == "keyword":
        clean = text.replace("*", "")
        m = re.match(r"(?i)\s*(follow|ikuti|subscribe|subs)\b\s*(@\S+)?", clean)
        vs = [p.strip() for p in re.split(r"(?i)\s+(?:vs\.?|versus)\s+", clean) if p.strip()]
        if 2 <= len(vs) <= 4:                             # "itel vs Redmi" = label nama di atas tiap objek (K4b)
            return {"type": "label", "data": {"items": [{"text": v} for v in vs]}, "converted": True}
        if m:                                             # "Follow @akun" = tombol ajakan + kursor klik (K4a)
            data = {"text": "SUBSCRIBE" if m.group(1).lower().startswith("sub") else "FOLLOW"}
            if m.group(2):
                data["handle"] = m.group(2)
            return {"type": "cta", "data": data, "position": "bottom", "converted": True}
        morph = [p.strip() for p in re.split(r"\s*(?:->|→)\s*", clean) if p.strip()]
        parts = [p.strip() for p in re.split(r"\s*/\s*|\n", clean) if p.strip()]
        if len(morph) == 2:                               # "3JUTAAN -> AMAN?" = huruf diacak berubah jadi kata baru
            data = {"text": morph[1], "from": morph[0], "anim": "scramble"}
        elif len(parts) > 2:                              # "A / B / C" = kartu bertumpuk
            data = {"text": parts[0], "items": parts[:5], "anim": "stack"}
        else:
            data = {"text": parts[0]}
            if len(parts) > 1:
                data["sub"] = " ".join(parts[1:])
        low = clean.lower()
        if any(re.search(r"\b" + re.escape(w) + r"\b", low) for w in DANGER_WORDS):
            data["color"] = "danger"
        return {"type": "keyword", "data": keyword_defaults(data), "converted": True}
    m = _NUM.search(text)
    if m:
        value = (m.group(1) or "").replace(" ", "").replace(".", "") + m.group(2)
        label = (text[:m.start()] + " " + text[m.end():])
        label = re.sub(r"\s*/\s*", " / ", label)
        label = re.sub(r"\s+", " ", label).strip(" /")
        return {"type": "big_number", "data": {"value": value, "unit": m.group(3) or "", "label": label,
                                               "text": text}, "converted": True}
    return {"type": "pop_text", "data": {"text": text}, "converted": True}


def marker_text(g, fallback=""):
    """Teks marker cadangan di Premiere untuk sebuah graphic."""
    if not g:
        return fallback
    d = g.get("data") or {}
    tp = g["type"]
    if d.get("text"):
        t = d["text"]
    elif tp in ("big_number", "counter"):
        t = f"{d.get('value', '')} {d.get('unit', '')}".strip()
    elif tp == "from_to":
        t = f"{d.get('from', '')} -> {d.get('to', '')}"
    elif tp == "spec_card":
        t = d.get("title", "")
    elif tp == "chapter":
        t = d.get("name", "")
    else:
        t = d.get("label") or g.get("data_ref") or ""
    return f"[{tp}] {t}".strip() if t else f"[{tp}] {fallback}".strip()


# ------------------------------------------------------------------ langkah 7: tests.json + data_ref
_HMM = re.compile(r"^(\d+):([0-5]\d)$")


def ref_dirs(cfg, sb):
    """Folder tempat mencari tests.json: folder storyboard, lalu folder VO (folder proyek)."""
    out = []
    for p in (sb.get("path"), (cfg.get("project") or {}).get("vo")):
        if p:
            d = os.path.dirname(os.path.abspath(p))
            if d not in out:
                out.append(d)
    return out


def lookup_ref(ref, dirs, cache=None):
    """"tests.json#charging.duration" -> (nilai, path_file). Error -> ValueError dengan pesan jelas."""
    fname, _, dotted = ref.partition("#")
    if not fname or not dotted:
        raise ValueError(f"data_ref \"{ref}\" harus berbentuk file.json#jalur.titik")
    path = fname if os.path.isabs(fname) else next(
        (os.path.join(d, fname) for d in dirs if os.path.exists(os.path.join(d, fname))), None)
    if not path or not os.path.exists(path):
        raise ValueError(f"data_ref \"{ref}\": file {fname} tidak ditemukan di {' atau '.join(dirs) or '-'}")
    cache = cache if cache is not None else {}
    if path not in cache:
        try:
            with open(path, encoding="utf-8-sig") as f:
                cache[path] = json.load(f)
        except ValueError as e:
            raise ValueError(f"{fname} bukan JSON yang valid: {e}")
    cur = cache[path]
    walked = []
    for key in dotted.split("."):
        walked.append(key)
        if isinstance(cur, dict) and key in cur:
            cur = cur[key]
        elif isinstance(cur, list) and key.isdigit() and int(key) < len(cur):
            cur = cur[int(key)]
        else:
            raise ValueError(f"data_ref \"{ref}\": {'.'.join(walked)} tidak ada di {fname}")
    return cur, path


def id_number(v):
    """Angka -> format Indonesia: 10000 -> 10.000, 25.8 -> 25,8."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return str(v)
    a, _, b = (f"{v:.10f}".rstrip("0").rstrip(".") if isinstance(v, float) else str(v)).partition(".")
    neg = a.startswith("-")
    a = re.sub(r"\B(?=(\d{3})+(?!\d))", ".", a.lstrip("-"))
    return ("-" if neg else "") + a + ("," + b if b else "")


def ref_to_data(tp, val, data):
    """Nilai dari tests.json -> isi `data` tipe ini. Field `data` yang ditulis di storyboard selalu menang."""
    data = dict(data or {})
    if isinstance(val, dict):
        return {**val, **data}
    if isinstance(val, list):
        key = {"bar_chart": "bars", "spec_card": "lines", "compare_labels": "items",
               "battery_hud": "log", "line_chart": "log"}.get(tp, "items")
        return {key: val, **data}
    m = _HMM.match(str(val).strip()) if isinstance(val, str) else None
    if tp == "counter":
        if m:   # "37:16" = 37 jam 16 menit
            base = {"value": round(int(m.group(1)) + int(m.group(2)) / 60, 4), "format": "duration"}
        else:
            base = {"value": val}
        return {**base, **data}
    if tp in ("big_number",):
        if m:
            base = {"value": f"{int(m.group(1))}:{m.group(2)}", "unit": "jam"}
        else:
            base = {"value": id_number(val)}
        return {**base, **data}
    if tp in ("box", "pop_text"):
        return {"text": id_number(val), **data}
    if tp == "chapter":
        return {"name": str(val), **data}
    return {"value": val, **data}


IMG_EXT = (".jpg", ".jpeg", ".png", ".webp")


def find_file(name, dirs):
    """Path absolut file (absolut, atau dicari di folder storyboard/VO); None kalau tidak ada."""
    p = name if os.path.isabs(name) else next(
        (os.path.join(d, name) for d in dirs if os.path.exists(os.path.join(d, name))), None)
    return os.path.abspath(p) if p and os.path.exists(p) else None


def photo_paths(data, dirs):
    """photo_cards: data.images (daftar file) atau data.folder (gambar di dalamnya, urut nama, maks 6)."""
    if data.get("folder"):
        d = find_file(str(data["folder"]), dirs)
        if not d or not os.path.isdir(d):
            return [], str(data["folder"])
        return [os.path.join(d, f) for f in sorted(os.listdir(d)) if f.lower().endswith(IMG_EXT)][:6], None
    out = []
    for img in data.get("images") or []:
        p = find_file(str(img), dirs)
        if not p:
            return [], str(img)
        out.append(p)
    return out, None


def card_step(data, dur):
    """Jeda antar kartu photo_cards: data.step, atau maks 0,6 dtk asal kartu terakhir muncul 0,6 dtk sebelum akhir."""
    n = len(data.get("image_paths") or data.get("images") or []) or 2
    if data.get("step"):
        return float(data["step"])
    return round(min(0.6, max(0.2, ((dur or 2.0) - 0.6) / max(1, n - 1))), 3)


def apply_to_storyboard(cfg, sb, warn=print):
    """Isi row['graphic'] di sb (hanya kalau graphics.enabled). Error skema -> daftar pesan (dihentikan pemanggil)."""
    src = sb.get("graphic_src") or {}
    if not (cfg.get("graphics") or {}).get("enabled"):
        if src:
            warn(f"Storyboard punya {len(src)} graphic, tapi graphics.enabled mati -> diabaikan "
                 "(onscreen_text tetap jadi marker)")
        return []
    errs, cache = [], {}
    dirs = ref_dirs(cfg, sb)
    for r in sb["rows"]:
        if r["id"] in src:
            raw = src[r["id"]]
            ref = str(raw.get("data_ref") or "").strip() if isinstance(raw, dict) else ""
            if ref:
                try:
                    val, path = lookup_ref(ref, dirs, cache)
                except ValueError as e:
                    errs.append(f"{r['id']}: {e}")
                    continue
                tp = str(raw.get("type") or "").strip().lower()
                raw = {**{k: v for k, v in raw.items() if k != "data_ref"},
                       "data": ref_to_data(tp, val, raw.get("data"))}
            g, e = validate(r["id"], raw)
            if g and g["type"] in ("source_card", "window") and g["data"].get("image"):
                img = str(g["data"]["image"])
                path = find_file(img, dirs)
                if not path:
                    e = e + [f"{r['id']}: {g['type']}.image {img} tidak ditemukan di {' atau '.join(dirs) or '-'}"]
                else:
                    g["data"]["image_path"] = path
            if g and g["type"] == "photo_cards":
                paths, miss = photo_paths(g["data"], dirs)
                if miss:
                    e = e + [f"{r['id']}: photo_cards: {miss} tidak ditemukan di {' atau '.join(dirs) or '-'}"]
                elif not 2 <= len(paths) <= 6:
                    e = e + [f"{r['id']}: photo_cards butuh 2-6 gambar (ada {len(paths)})"]
                else:
                    g["data"]["image_paths"] = paths
            if ref and g:
                g["data_ref"], g["data_file"] = ref, path
            errs += e
        else:
            g = from_onscreen_text(r["onscreen_text"],
                                   str((cfg.get("graphics") or {}).get("onscreen_style") or "classic").lower())
        if g:
            r["graphic"] = g
    # chapter: nomor & jumlah bagian otomatis kalau tidak ditulis ("Performa 4/7")
    chaps = [r["graphic"] for r in sb["rows"] if (r.get("graphic") or {}).get("type") == "chapter"]
    for i, g in enumerate(chaps, 1):
        g["data"].setdefault("index", i)
        g["data"].setdefault("total", len(chaps))
    return errs


# ------------------------------------------------------------------ langkah 3: waktu muncul + aturan gaya
# SPEC-grafis bagian 2 (dipaksakan kode, bukan AI)
RULES = {
    "short": {"default": 2.0, "min": 1.5, "max": 3.0, "per_beats": 2, "position": "top"},
    "long": {"default": 4.0, "min": 3.0, "max": 5.0, "per_beats": 3, "position": "center"},
}
PERSISTENT = ("chapter", "battery_hud")
TYPE_POS_LONG = {"spec_card": "bottom"}       # video panjang: kartu spesifikasi di bawah (gaya Dave2D)     # video panjang: boleh menetap bersamaan dengan grafis lain
LEAD_FRAMES = 2                               # muncul 2 frame sebelum kata pemicu
FROM_TO_LEAD = 0.3


def graphic_numbers(g):
    """Angka yang tampil di grafis, dalam bentuk ternormalisasi (sama dengan parser vo_anchor)."""
    from .storyboard import normalize_tokens
    d = g.get("data") or {}
    tp = g["type"]
    if tp == "counter" and d.get("format") == "duration":
        try:
            v = float(str(d.get("value")).replace(",", "."))
            jam, mnt = int(v), int(round((v - int(v)) * 60))
            if mnt == 60:
                jam, mnt = jam + 1, 0
            text = f"{jam} jam {mnt} menit" if mnt else f"{jam} jam"
        except (TypeError, ValueError):
            text = str(d.get("value"))
    elif tp in ("big_number", "counter"):
        text = f"{d.get('value', '')} {d.get('unit', '')}"
    elif tp == "from_to":
        text = f"{d.get('from', '')} {d.get('to', '')}"
    elif tp == "compare_labels":
        text = " ".join(str(x.get("value", "")) for x in d.get("items") or [] if isinstance(x, dict))
    elif tp in ("bar_chart", "source_card", "highlight", "spec_card", "chapter", "battery_hud", "line_chart"):
        return []                        # angka benchmark/kartu tidak harus diucapkan di VO
    else:
        text = f"{d.get('text', '')} {d.get('label', '')}"
    return [t for t in normalize_tokens(text) if re.search(r"\d", t)]


def check_numbers(g, row_toks):
    """Kriteria SPEC bagian 9 no. 4: angka di grafis harus sama dengan angka yang diucapkan di VO baris itu.
    Hasil: None (grafis tanpa angka), "cocok", atau "tidak ada di VO: ..."."""
    nums = graphic_numbers(g)
    if not nums:
        return None
    miss = [n for n in nums if n not in set(row_toks)]
    return "cocok" if not miss else "tidak ada di VO: " + ", ".join(miss)


def _find_trigger(toks, owner, words, trigger, t0, t1):
    from .storyboard import MATCH_THRESHOLD, _best_window, normalize_tokens
    want = normalize_tokens(trigger)
    if not want:
        return None
    sc, i, _ = _best_window(toks, want, t0, max(t0, t1))
    if i is not None and sc >= MATCH_THRESHOLD:
        return words[owner[i]]["s"]
    return None


def schedule(sb, transcript, beats, anchors, fps, vertical, warn=print):
    """Hitung waktu tiap graphic dan terapkan aturan durasi, kepadatan dan tabrakan.
    Hasil: daftar entri (termasuk yang dibatalkan, untuk laporan), urut waktu."""
    from .storyboard import _word_tokens, beat_words
    R = RULES["short" if vertical else "long"]
    words, vo_dur = beat_words(transcript)
    toks, owner = _word_tokens(words)
    snap = lambda x: round(x * fps) / fps    # noqa: E731
    rows = {r["id"]: r for r in sb["rows"]}
    span = {}
    for b in beats:
        a, e = span.get(b["storyboard"], (b["start"], b["end"]))
        span[b["storyboard"]] = (min(a, b["start"]), max(e, b["end"]))
    tok_at = lambda wi: next((t for t, o in enumerate(owner) if o >= wi), len(toks))   # noqa: E731

    items = []
    for k, a in enumerate(anchors):
        g = rows[a["id"]].get("graphic")
        if not g:
            continue
        row_a, row_b = span.get(a["id"], (a["start"], a["start"]))
        it = {"row": a["id"], "type": g["type"], "status": "ok", "note": "", "trigger_word": g.get("trigger_word", ""),
              "trigger_at": None, "position": g.get("position") or (None if vertical else TYPE_POS_LONG.get(g["type"])) or R["position"], "converted": bool(g.get("converted")),
              "row_start": round(row_a, 3), "row_end": round(row_b, 3)}
        for key in ("data", "data_ref"):
            if key in g:
                it[key] = g[key]
        if g["type"] == "keyword":
            it["pos_fixed"] = bool(g.get("position"))
        start = a["start"]
        if it["trigger_word"]:
            t1 = tok_at(anchors[k + 1]["word_index"]) if k + 1 < len(anchors) else len(toks)
            at = _find_trigger(toks, owner, words, it["trigger_word"], tok_at(a["word_index"]), t1)
            if at is None:
                it["status"] = "kata pemicu tidak ketemu"
                it["note"] = "muncul di awal vo_anchor"
                warn(f"Grafis {a['id']}: kata pemicu \"{it['trigger_word']}\" tidak ditemukan di baris ini -> "
                     "muncul di awal vo_anchor")
            else:
                it["trigger_at"] = round(at, 3)
                # from_to: nilai `to` tepat di kata pemicu, `from` 0,3 dtk sebelumnya (SPEC bagian 3)
                lead = FROM_TO_LEAD if g["type"] == "from_to" else LEAD_FRAMES / fps
                start = max(0.0, at - lead)
        nums = check_numbers(g, toks[tok_at(a["word_index"]):(tok_at(anchors[k + 1]["word_index"])
                                                                if k + 1 < len(anchors) else len(toks))])
        if nums is not None:
            it["angka_vo"] = nums
            if nums != "cocok":
                warn(f"Grafis {a['id']}: angka {nums.split(': ', 1)[1]} tidak diucapkan di VO baris ini")
        persistent = (not vertical) and g["type"] in PERSISTENT
        if persistent:
            dur = None                       # sampai chapter berikutnya / akhir VO (diisi di bawah)
        else:
            dur = float(g.get("duration_sec") or R["default"])
            if not R["min"] <= dur <= R["max"]:
                c = min(R["max"], max(R["min"], dur))
                it["note"] = (it["note"] + "; " if it["note"] else "") + f"durasi {dur:g} -> {c:g} dtk (aturan)"
                dur = c
        it["start"], it["dur"], it["persistent"] = snap(start), dur, persistent
        items.append(it)
    items.sort(key=lambda x: x["start"])

    # menetap (video panjang): chapter sampai chapter berikutnya, battery_hud sampai akhir barisnya
    chap = [x for x in items if x["persistent"] and x["type"] == "chapter"]
    for x in items:
        if x["persistent"]:
            nxt = [c["start"] for c in chap if c["start"] > x["start"]]
            x["dur"] = ((nxt[0] if nxt else vo_dur) if x["type"] == "chapter" else x["row_end"]) - x["start"]

    def beat_index(t):
        for i, b in enumerate(beats):
            if b["start"] - 1e-6 <= t < b["end"]:
                return i
        return len(beats) - 1

    # kepadatan + tabrakan. Prioritas: graphic yang ditulis di storyboard dulu, baru hasil konversi
    # onscreen_text; di dalam prioritas yang sama, yang lebih awal menang.
    kept = []                                    # (indeks_beat, start, end)
    for x in sorted((x for x in items if not x["persistent"]), key=lambda x: (x["converted"], x["start"])):
        bi = beat_index(x["start"])
        if any(abs(bi - kb) < R["per_beats"] for kb, _, _ in kept):
            x["status"] = "dibatalkan"
            x["note"] = f"kepadatan: maks 1 grafis per {R['per_beats']} beat"
            warn(f"Grafis {x['row']} ({x['type']}) dibatalkan: terlalu rapat dengan grafis lain "
                 f"(maks 1 per {R['per_beats']} beat)")
            continue
        start, dur = x["start"], x["dur"]
        for _ in range(len(kept) + 1):           # geser ke akhir grafis yang bertabrakan
            hit = [ke for _, ks, ke in kept if ks < start + dur - 1e-6 and start < ke - 1e-6]
            if not hit:
                break
            start = snap(max(hit))
        if start != x["start"]:
            if start + R["min"] > x["row_end"] + 1e-6 or any(ks < start + dur - 1e-6 and start < ke - 1e-6
                                                              for _, ks, ke in kept):
                x["status"] = "dibatalkan"
                x["note"] = "tabrakan: kalau digeser, keluar dari barisnya"
                warn(f"Grafis {x['row']} ({x['type']}) dibatalkan: bertabrakan dengan grafis lain")
                continue
            x["note"] = (x["note"] + "; " if x["note"] else "") + f"digeser {start - x['start']:.2f} dtk"
            x["status"] = "digeser" if x["status"] == "ok" else x["status"]
            x["start"] = start
        kept.append((beat_index(x["start"]), x["start"], min(x["start"] + dur, vo_dur)))

    for x in items:
        if x["status"] == "dibatalkan":
            continue
        sf = int(round(x["start"] * fps))
        nf = int(x["dur"] * fps + 0.5)
        ef = min(sf + nf, int(vo_dur * fps + 1e-6))
        if ef < sf + nf:
            x["note"] = (x["note"] + "; " if x["note"] else "") + "dipendekkan (VO habis)"
        x["start_frame"], x["end_frame"] = sf, ef
        x["start"], x["end"], x["dur"] = round(sf / fps, 3), round(ef / fps, 3), round((ef - sf) / fps, 3)
    return items

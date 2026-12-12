"""Skema `graphic` di storyboard (docs/autocut-spec/SPEC-grafis-autocut.md bagian 1 & 3).

Satu baris storyboard punya nol atau satu `graphic`:
    {"type": "from_to", "trigger_word": "dua puluh enam", "duration_sec": 2.5,
     "data": {"from": "61%/jam", "to": "26%/jam", "label": "SAMBIL DIPAKAI"}, "position": "top"}

Modul ini hanya memvalidasi dan menormalkan. Waktu muncul (langkah 3) dan render (langkah 4) menyusul.
"""
import re

# tipe -> (fase, field data yang wajib ada kalau tidak memakai data_ref)
TYPES = {
    "big_number": (1, ["value"]),
    "counter": (1, ["value"]),
    "from_to": (1, ["from", "to"]),
    "box": (1, ["text"]),
    "pop_text": (1, ["text"]),
    "spec_card": (2, ["title", "lines"]),
    "compare_labels": (2, ["items"]),
    "bar_chart": (2, ["bars"]),
    "chapter": (2, ["name"]),
    "highlight": (2, ["x", "y"]),
    "source_card": (2, ["image"]),
    "battery_hud": (3, []),
}
POSITIONS = ("top", "center", "bottom")
COUNTER_FORMATS = ("number", "duration", "percent")
_NUM = re.compile(r"(Rp\.?\s?)?(\d+(?:[.,]\d+)*)\s*([A-Za-z%\"]+)?", re.I)


def _num01(v):
    try:
        return 0.0 <= float(v) <= 1.0
    except (TypeError, ValueError):
        return False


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
    if tp == "spec_card" and isinstance(data.get("lines"), list) and len(data["lines"]) > 2:
        errs.append(f"{rid}: spec_card maksimal 2 baris")
    if tp == "bar_chart" and isinstance(data.get("bars"), list) and len(data["bars"]) > 6:
        errs.append(f"{rid}: bar_chart maksimal 6 batang")
    if tp == "highlight" and not ref:
        bad = [k for k in ("x", "y", "r") if k in data and not _num01(data[k])]
        if bad:
            errs.append(f"{rid}: highlight {', '.join(bad)} harus 0-1 (ternormalisasi terhadap frame)")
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


def from_onscreen_text(text):
    """Kompatibilitas storyboard lama: onscreen_text -> big_number (kalau ada angka) atau pop_text."""
    text = str(text or "").strip()
    if not text:
        return None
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


def apply_to_storyboard(cfg, sb, warn=print):
    """Isi row['graphic'] di sb (hanya kalau graphics.enabled). Error skema -> daftar pesan (dihentikan pemanggil)."""
    src = sb.get("graphic_src") or {}
    if not (cfg.get("graphics") or {}).get("enabled"):
        if src:
            warn(f"Storyboard punya {len(src)} graphic, tapi graphics.enabled mati -> diabaikan "
                 "(onscreen_text tetap jadi marker)")
        return []
    errs = []
    for r in sb["rows"]:
        if r["id"] in src:
            g, e = validate(r["id"], src[r["id"]])
            errs += e
        else:
            g = from_onscreen_text(r["onscreen_text"])
        if g:
            r["graphic"] = g
    return errs

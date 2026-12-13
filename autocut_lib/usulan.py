"""Usulan grafis oleh AI (SPEC-grafis bagian 5).

Aktif kalau `graphics.enabled` dan `graphics.ai_suggest`. Hanya untuk baris storyboard yang belum punya `graphic`
sendiri. Alur:
  1. Kode mencari pola di VO tiap baris (angka + satuan, dua angka, "kekurangannya", ...) -> kandidat.
  2. AI membaca VO + kandidat, memilih tipe, kata pemicu, label/teks pendek, dan `confidence`.
  3. Kode mengecek ulang: tipe harus sesuai pola, ANGKA SELALU DIAMBIL DARI VO lewat parser (bukan dari AI),
     kata pemicu harus ada di VO baris itu.
Usulan TIDAK dirender: ditulis ke `storyboard.suggested.json` dan ditampilkan di laporan (centang + unduh).
Untuk sekarang hanya tipe fase 1 yang diusulkan (big_number, counter, from_to, box); tipe fase 2 menyusul.
"""
import copy
import json
import re

from . import providers
from .util import extract_json, log, warn

UNITS = {"mah": "mAh", "w": "W", "hz": "Hz", "inci": "inci", "gram": "gram", "g": "g", "kg": "kg", "gb": "GB",
         "tb": "TB", "mp": "MP", "persen": "%", "jam": "jam", "menit": "menit", "mm": "mm", "nits": "nits",
         "fps": "fps", "derajat": "°C", "x": "x"}
WEAK_WORDS = ("kekurangannya", "kekurangan", "minusnya", "sayangnya", "kelemahannya", "kelemahan")
SUGGEST_TYPES = ("big_number", "counter", "from_to", "box")
MIN_CONF = 0.3

SYSTEM = "Kamu editor video review gadget. Jawab HANYA dengan JSON valid."
PROMPT = """TASK:GRAPHIC_SUGGEST
Usulkan grafis layar (motion graphic) untuk baris naskah VO berikut. Satu baris maksimal satu grafis.
Aturan pola (ikuti, jangan mengarang di luar ini):
- Angka + satuan (mAh, W, Hz, inci, gram, Rp, %, jam) -> big_number; counter kalau baris hook (pertama) dan hasil tes.
- Dua angka dibandingkan dalam baris yang sama -> from_to.
- "kekurangannya", "minusnya", "sayangnya" -> box (teks pendek maks 5 kata, huruf kapital, intinya saja).
- Tanpa pola di atas -> jangan usulkan.
Kolom "kandidat" adalah pola yang sudah ditemukan program; pilih dari situ.
JANGAN menulis angka sendiri: angka akan diambil program dari VO. Isi "label" (maks 3 kata, opsional) untuk
big_number/counter/from_to, atau "text" untuk box. "trigger_word" = kata/frasa PERSIS dari VO saat grafis muncul.
"confidence" 0-1 = seberapa yakin grafis ini membantu penonton.

ROWS_JSON:{rows}
END_ROWS
Format jawaban:
{{"suggestions": [{{"row": "S2", "type": "big_number", "trigger_word": "...", "label": "...", "text": "",
  "confidence": 0.8, "reason": "alasan singkat"}}]}}"""


def id_num(tok):
    """Token angka ternormalisasi -> format Indonesia (titik ribuan, koma desimal): 10000 -> 10.000, 2.01 -> 2,01."""
    a, _, b = tok.partition(".")
    a = re.sub(r"\B(?=(\d{3})+(?!\d))", ".", a)
    return a + ("," + b if b else "")


def _row_spans(transcript, anchors):
    """Token VO per baris: {row_id: (toks, owner, words)} memakai tokenisasi yang sama dengan vo_anchor."""
    from .storyboard import _word_tokens, beat_words
    words, _ = beat_words(transcript)
    toks, owner = _word_tokens(words)
    tok_at = lambda wi: next((t for t, o in enumerate(owner) if o >= wi), len(toks))   # noqa: E731
    out = {}
    for k, a in enumerate(anchors):
        t0 = tok_at(a["word_index"])
        t1 = tok_at(anchors[k + 1]["word_index"]) if k + 1 < len(anchors) else len(toks)
        out[a["id"]] = (toks[t0:t1], owner[t0:t1], words)
    return out


def _spoken(span, i, n=1):
    """Kata VO asli untuk token span[i..i+n-1] (angka kata 'dua koma nol satu' tetap utuh)."""
    toks, owner, words = span
    a = owner[i]
    b = owner[i + n] - 1 if i + n < len(owner) else owner[i + n - 1]
    return " ".join(re.sub(r"[^\w%,.]+$", "", w["w"]) for w in words[a:b + 1]).strip(" ,.")


def detect(span, is_hook):
    """Pola di VO satu baris -> daftar kandidat {type, ...} (bagian 5, dicek kode)."""
    toks = span[0]
    nums = []                                       # (indeks token, angka, satuan)
    for i, t in enumerate(toks):
        if re.fullmatch(r"\d+(\.\d+)?", t):
            unit = toks[i + 1] if i + 1 < len(toks) and toks[i + 1] in UNITS else ""
            if not unit and i > 0 and toks[i - 1] == "rp":
                unit = "rp"
            if unit:
                nums.append((i, t, unit))
    cand = []
    same = {}
    for n in nums:
        same.setdefault(n[2], []).append(n)
    pair = next((v for v in same.values() if len(v) >= 2), None)
    if pair:
        cand.append({"type": "from_to", "nums": pair[:2]})
    if nums:
        cand.append({"type": "counter" if is_hook and nums[0][2] in ("jam", "menit", "persen") else "big_number",
                     "nums": nums[:1]})
    kw = next((i for i, t in enumerate(toks) if t in WEAK_WORDS), None)
    if kw is not None:
        cand.append({"type": "box", "at": kw})
    return cand


def _fmt_unit(u):
    return UNITS.get(u, u)


def _box_text(span, at):
    """Teks box dari VO: kata setelah "kekurangannya" sampai tanda baca, maks 5 kata, kapital."""
    toks, owner, words = span
    out = []
    for w in words[owner[at] + 1:]:
        clean = re.sub(r"[^\w-]", "", w["w"])
        if clean:
            out.append(clean)
        if len(out) >= 5 or re.search(r"[.,;:!?]$", w["w"]):
            break
    return " ".join(out).upper()


def _numbers_ok(text, row_toks):
    from .storyboard import normalize_tokens
    return all(t in set(row_toks) for t in normalize_tokens(text) if re.search(r"\d", t))


def build(cand, ai, span):
    """Gabungkan kandidat kode + jawaban AI -> graphic (angka dari VO)."""
    tp = cand["type"]
    label = re.sub(r"\s+", " ", re.sub(r"[\d.,]", "", str(ai.get("label") or ""))).strip().upper()[:28]
    g = {"type": tp, "data": {}}
    if tp in ("big_number", "counter"):
        i, val, unit = cand["nums"][0]
        if unit == "rp":
            g["data"] = {"value": "Rp" + id_num(val), "unit": "", "label": label}
            g["trigger_word"] = _spoken(span, i - 1, 2)
        else:
            g["data"] = {"value": id_num(val), "unit": _fmt_unit(unit), "label": label}
            if tp == "counter":
                g["data"] = {"value": val, "format": "percent" if unit == "persen" else
                             ("duration" if unit == "jam" else "number"),
                             "unit": "" if unit in ("persen", "jam") else _fmt_unit(unit), "label": label}
            g["trigger_word"] = _spoken(span, i)
    elif tp == "from_to":
        (i1, v1, u1), (i2, v2, _) = cand["nums"]
        u = "" if u1 == "rp" else _fmt_unit(u1)
        sep = "" if u in ("%", "") else " "
        g["data"] = {"from": f"{id_num(v1)}{sep}{u}", "to": f"{id_num(v2)}{sep}{u}", "label": label}
        g["trigger_word"] = _spoken(span, i2)
    elif tp == "box":
        text = str(ai.get("text") or "").strip().upper()
        if not text or not _numbers_ok(text, span[0]) or len(text.split()) > 6:
            text = _box_text(span, cand["at"])
        g["data"] = {"text": text}
        g["trigger_word"] = _spoken(span, cand["at"])
    return g


def suggest(cfg, sb, transcript, anchors, beats):
    """Hasil: daftar usulan [{row, graphic, confidence, reason}] (belum dirender)."""
    spans = _row_spans(transcript, anchors)
    src = sb.get("graphic_src") or {}
    rows, cands = [], {}
    first = sb["rows"][0]["id"] if sb["rows"] else None
    for r in sb["rows"]:
        if r["id"] in src or r["id"] not in spans:
            continue
        c = detect(spans[r["id"]], r["id"] == first)
        if not c:
            continue
        cands[r["id"]] = c
        text = " ".join(b["text"] for b in beats if b["storyboard"] == r["id"])
        rows.append({"id": r["id"], "hook": r["id"] == first, "text": text, "kandidat": [x["type"] for x in c]})
    if not rows:
        log("    Usulan grafis AI: tidak ada baris dengan pola angka/kekurangan")
        return []
    prov = providers.make(cfg["ai"]["planner"], cfg["api_keys"])
    try:
        data = extract_json(prov.chat(SYSTEM, PROMPT.format(rows=json.dumps(rows, ensure_ascii=False)),
                                      max_tokens=150 * len(rows) + 300))
    except Exception as e:
        warn(f"Usulan grafis AI gagal: {e}")
        return []
    out, seen = [], set()
    for s in data.get("suggestions", []) if isinstance(data, dict) else []:
        if not isinstance(s, dict):
            continue
        rid, tp = str(s.get("row") or ""), str(s.get("type") or "")
        cand = next((c for c in cands.get(rid, []) if c["type"] == tp), None)
        if rid in seen or cand is None or tp not in SUGGEST_TYPES:
            continue                                     # tipe tidak sesuai pola VO -> ditolak kode
        try:
            conf = max(0.0, min(1.0, float(s.get("confidence", 0.5))))
        except (TypeError, ValueError):
            conf = 0.5
        if conf < MIN_CONF:
            continue
        g = build(cand, s, spans[rid])
        tw = str(s.get("trigger_word") or "").strip()
        if tw and _trigger_in(tw, spans[rid][0]):
            g["trigger_word"] = tw
        from .grafis import validate
        _, errs = validate(rid, g)
        if errs:
            warn(f"Usulan grafis {rid} dibuang: {errs[0]}")
            continue
        seen.add(rid)
        out.append({"row": rid, "graphic": g, "confidence": round(conf, 2),
                    "reason": str(s.get("reason") or "").strip()[:200]})
    log(f"    Usulan grafis AI: {len(out)} usulan (belum dirender, lihat storyboard.suggested.json)")
    return out


def _trigger_in(text, row_toks):
    from .storyboard import MATCH_THRESHOLD, _best_window, normalize_tokens
    want = normalize_tokens(text)
    if not want or not row_toks:
        return False
    sc, i, _ = _best_window(row_toks, want, 0, len(row_toks))
    return i is not None and sc >= MATCH_THRESHOLD


def suggested_storyboard(sb_path, items):
    """Salinan storyboard asli + graphic usulan (field `_usulan` diabaikan saat divalidasi)."""
    with open(sb_path, encoding="utf-8-sig") as f:
        raw = json.load(f)
    doc = copy.deepcopy(raw)
    by = {x["row"]: x for x in items}
    for r in doc.get("storyboard", []):
        x = by.get(str(r.get("id")))
        if x and not r.get("graphic"):
            r["graphic"] = {**x["graphic"], "_usulan": {"confidence": x["confidence"], "reason": x["reason"]}}
    return doc


def mock_answer(prompt):
    """Jawaban provider mock: ambil kandidat pertama tiap baris (deterministik untuk tes)."""
    rows = json.loads(prompt.split("ROWS_JSON:", 1)[1].split("\nEND_ROWS", 1)[0])
    return json.dumps({"suggestions": [{"row": r["id"], "type": r["kandidat"][0], "confidence": 0.6,
                                        "reason": "mock: pola " + r["kandidat"][0]} for r in rows]})

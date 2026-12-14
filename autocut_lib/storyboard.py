"""Mode Shorts: storyboard.json -> anchor ke detik VO -> beat per baris storyboard.

Format storyboard.json:
{
  "format": "short_vertical",
  "sequence": {"width": 1080, "height": 1920},
  "rules": {"shot_change_sec": [2, 3], "hook_sec": 2},
  "storyboard": [{"id": "S1", "vo_anchor": "...", "shot": "...", "must_have": true, "onscreen_text": "..."}]
}
"""
import json
import math
import os
import re
from difflib import SequenceMatcher

from .beats import _split_segment, merge_number_tokens, no_cut_after
from .config import out_path
from .util import log, write_json

MATCH_THRESHOLD = 0.78


class StoryboardError(SystemExit):
    pass


# ------------------------------------------------------------------ muat & validasi
def load_storyboard(path):
    if not path or not os.path.exists(path):
        raise StoryboardError(f"[X] File storyboard tidak ditemukan: {path}")
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            sb = json.load(f)
    except json.JSONDecodeError as e:
        raise StoryboardError(f"[X] storyboard.json tidak valid (baris {e.lineno}, kolom {e.colno}): {e.msg}")
    errs = []
    rows = sb.get("storyboard")
    if not isinstance(rows, list) or not rows:
        errs.append('"storyboard" harus berupa daftar dan tidak boleh kosong')
        rows = []
    seq = sb.get("sequence") or {}
    w, h = int(seq.get("width") or 1080), int(seq.get("height") or 1920)
    rules = sb.get("rules") or {}
    sc = rules.get("shot_change_sec") or [2, 3]
    if not (isinstance(sc, list) and len(sc) == 2 and 0 < float(sc[0]) <= float(sc[1])):
        errs.append('"rules.shot_change_sec" harus berupa [min, maks], mis. [2, 3]')
        sc = [2, 3]
    hook = float(rules.get("hook_sec") or sc[0])
    ids = set()
    clean = []
    graphic_src = {}    # field "graphic" per baris; baru dipakai kalau graphics.enabled (lihat grafis.py)
    transition_src = {}  # field "transition" per baris; baru dipakai kalau transitions.enabled (transisi.py)
    for i, r in enumerate(rows):
        rid = str(r.get("id") or f"S{i + 1}")
        if rid in ids:
            errs.append(f"id {rid} dipakai dua kali")
        ids.add(rid)
        anchor = str(r.get("vo_anchor") or "").strip()
        shot = str(r.get("shot") or "").strip()
        if not anchor:
            errs.append(f"{rid}: vo_anchor kosong")
        if not shot or "[ISI]" in shot.upper():
            errs.append(f"{rid}: kolom shot belum diisi")
        clean.append({"id": rid, "vo_anchor": anchor, "shot": shot, "must_have": bool(r.get("must_have", False)),
                      "onscreen_text": str(r.get("onscreen_text") or "").strip()})
        if r.get("graphic") not in (None, "", {}):
            graphic_src[rid] = r["graphic"]
        if r.get("transition") not in (None, ""):
            transition_src[rid] = r["transition"]
    if errs:
        raise StoryboardError("[X] storyboard.json bermasalah:\n    - " + "\n    - ".join(errs))
    return {"format": sb.get("format", "short_vertical"), "width": w, "height": h,
            "shot_min": float(sc[0]), "shot_max": float(sc[1]), "hook_sec": hook, "rows": clean, "path": path,
            "graphic_src": graphic_src, "transition_src": transition_src}


# ------------------------------------------------------------------ angka Bahasa Indonesia
_UNIT = {"nol": 0, "kosong": 0, "satu": 1, "dua": 2, "tiga": 3, "empat": 4, "lima": 5, "enam": 6,
         "tujuh": 7, "delapan": 8, "sembilan": 9}
_SE = {"sepuluh": 10, "sebelas": 11, "seratus": 100, "seribu": 1000, "sejuta": 1_000_000}
_MULT = {"puluh": 10, "belas": None, "ratus": 100, "ribu": 1000, "juta": 1_000_000, "miliar": 1_000_000_000}
_NUMWORDS = set(_UNIT) | set(_SE) | set(_MULT) | {"koma"}


def _fmt(x):
    if abs(x - round(x)) < 1e-9:
        return str(int(round(x)))
    return ("%.6f" % x).rstrip("0").rstrip(".")


def _parse_number_words(toks, i):
    """Baca rangkaian kata bilangan mulai toks[i]. -> (string angka, jumlah token) atau (None, 0)."""
    total, cur, n, seen = 0, 0, 0, False
    while i + n < len(toks):
        t = toks[i + n]
        if t in _UNIT:
            cur += _UNIT[t]
        elif t in _SE:
            v = _SE[t]
            if v >= 1000:
                total += (cur or 1) * v if cur else v
                cur = 0
            else:
                cur += v
        elif t == "belas" and seen:
            cur = 10 + cur
        elif t == "puluh" and seen:
            cur = (cur % 10 or 1) * 10 + (cur - cur % 10 if cur >= 10 else 0)
        elif t == "ratus" and seen:
            cur = (cur or 1) * 100
        elif t in ("ribu", "juta", "miliar") and seen:
            total += (cur or 1) * _MULT[t]
            cur = 0
        elif t == "koma" and seen and i + n + 1 < len(toks) and toks[i + n + 1] in _UNIT:
            digits = ""
            k = n + 1
            while i + k < len(toks) and toks[i + k] in _UNIT:
                digits += str(_UNIT[toks[i + k]])
                k += 1
            return _fmt(total + cur) + "." + digits, k
        else:
            break
        seen = True
        n += 1
    if not seen:
        return None, 0
    return _fmt(total + cur), n


def _phase1(text):
    """Pecah teks jadi token dasar (belum menggabung kata bilangan)."""
    t = (text or "").lower()
    t = re.sub(r"(?<=\d)\.(?=\d{3}(\D|$))", "", t)          # 10.000 -> 10000
    t = re.sub(r"(?<=\d),(?=\d)", ".", t)                    # 2,01 -> 2.01
    t = re.sub(r"^[,.](?=\d)", ".", t)                        # token ",01" (pecahan Whisper) -> ".01"
    t = t.replace("+", " plus ").replace("%", " persen ").replace("&", " dan ")
    t = re.sub(r"(?<=[a-z])(?=\d)|(?<=\d)(?=[a-z])", " ", t)  # a300 -> a 300, 100w -> 100 w
    t = re.sub(r"[^\w.\s]", " ", t)
    t = re.sub(r"(?<=[^\d\s])\.|\.(?!\d)", " ", t)
    out = []
    for x in t.split():
        m = re.fullmatch(r"(puluh|ratus|ribu|juta|miliar)an", x)
        out += [m.group(1), "an"] if m else [x]
    return out


def _phase2(toks, owners=None):
    """Gabung kata bilangan & pengali lintas token. owners: indeks kata asal per token (ikut digabung)."""
    owners = owners if owners is not None else list(range(len(toks)))
    out, own, i = [], [], 0
    while i < len(toks):
        if toks[i] in _NUMWORDS:
            num, n = _parse_number_words(toks, i)
            if num is not None:
                out.append(num); own.append(owners[i]); i += n
                continue
        if re.fullmatch(r"\d+(\.\d+)?", toks[i]) and i + 1 < len(toks) and re.fullmatch(r"\.\d+", toks[i + 1]):
            out.append(toks[i] + toks[i + 1]); own.append(owners[i]); i += 2     # "2" ".01" -> "2.01"
            continue
        if re.fullmatch(r"\d+(\.\d+)?", toks[i]) and i + 1 < len(toks) and toks[i + 1] in ("ribu", "juta", "miliar"):
            out.append(_fmt(float(toks[i]) * _MULT[toks[i + 1]])); own.append(owners[i]); i += 2
            continue
        out.append(_UNIT_CANON.get(toks[i], toks[i])); own.append(owners[i]); i += 1
    return out, own


def normalize_tokens(text):
    """Teks -> token ter-normalisasi: huruf kecil, angka kata -> digit, 2,01 -> 2.01, 10.000 -> 10000,
    A300+ -> a 300 plus, 100W -> 100 w, watt -> w."""
    return _phase2(_phase1(text))[0]


_UNIT_CANON = {"watt": "w", "hertz": "hz", "inch": "inci", "in": "inci", "megapiksel": "mp", "megapixel": "mp",
               "%": "persen", "gigabyte": "gb", "terabyte": "tb", "milliampere": "mah"}


# ------------------------------------------------------------------ cocokkan anchor
def _word_tokens(words):
    """Token transkrip + indeks kata asal tiap token (kata bilangan digabung lintas kata)."""
    toks, owner = [], []
    for wi, w in enumerate(words):
        for t in _phase1(w["w"]):
            toks.append(t)
            owner.append(wi)
    return _phase2(toks, owner)


def _best_window(toks, anchor, start, end):
    L = len(anchor)
    a_str = " ".join(anchor)
    best = (0.0, None, None)
    for i in range(start, max(start, end)):
        for ln in range(max(1, L - 2), L + 3):
            j = i + ln
            if j > len(toks):
                break
            if toks[i] != anchor[0] and ln > 1 and SequenceMatcher(None, toks[i], anchor[0]).ratio() < 0.6:
                continue      # anchor harus dimulai di token yang mirip kata pertamanya
            sc = SequenceMatcher(None, " ".join(toks[i:j]), a_str).ratio()
            if sc > best[0]:
                best = (sc, i, j)
    return best


def match_anchors(sb, words):
    toks, owner = _word_tokens(words)
    results, errors = [], []
    pos = 0
    for r in sb["rows"]:
        anchor = normalize_tokens(r["vo_anchor"])
        sc, i, j = _best_window(toks, anchor, pos, len(toks))
        if i is not None and sc >= MATCH_THRESHOLD:
            w0, w1 = owner[i], owner[j - 1]
            results.append({"id": r["id"], "word_index": w0, "start": words[w0]["s"], "score": round(sc, 2),
                            "matched": " ".join(w["w"] for w in words[w0:w1 + 1])})
            pos = j
            continue
        # tidak ketemu (setelah anchor sebelumnya): cari kandidat termirip di seluruh transkrip
        sc2, i2, j2 = _best_window(toks, anchor, 0, len(toks))
        snippet, where = "", ""
        if i2 is not None:
            w0, w1 = owner[i2], owner[j2 - 1]
            ctx0, ctx1 = max(0, w0 - 3), min(len(words), w1 + 4)
            snippet = " ".join(w["w"] for w in words[ctx0:ctx1])
            where = f"detik {words[w0]['s']:.2f}"
            if i2 < pos and sc2 >= MATCH_THRESHOLD:
                where += " (SEBELUM anchor sebelumnya - urutan storyboard tidak sesuai VO?)"
        errors.append(f"{r['id']}: anchor \"{r['vo_anchor']}\" tidak ditemukan. Paling mirip ({sc2:.0%}) di {where}: \"{snippet}\"")
    if errors:
        raise StoryboardError("[X] Anchor storyboard tidak ditemukan di transkrip VO (tidak ditebak):\n    - "
                              + "\n    - ".join(errors)
                              + "\n    Perbaiki vo_anchor agar sama dengan kalimat VO, lalu jalankan lagi.")
    return results


# ------------------------------------------------------------------ beat per storyboard
def beat_words(transcript):
    """Kata transkrip yang dipakai storyboard (pecahan angka digabung, dipotong di akhir VO) + durasi VO."""
    dur = transcript["duration"] or transcript["words"][-1]["e"]
    words = merge_number_tokens([w for w in transcript["words"] if w["s"] < dur - 0.05])
    for w in words:
        w["e"] = min(w["e"], dur)
    return words, dur


def build_storyboard_beats(cfg, transcript, sb):
    words, dur = beat_words(transcript)
    anchors = match_anchors(sb, words)
    smin, smax, hook = sb["shot_min"], sb["shot_max"], sb["hook_sec"]
    log("    Anchor storyboard:")
    for a in anchors:
        log(f"      {a['id']} @ {a['start']:6.2f} dtk  ({a['score']:.0%})  \"{a['matched']}\"")

    rows = {r["id"]: r for r in sb["rows"]}
    beats = []
    for k, a in enumerate(anchors):
        r = rows[a["id"]]
        seg_start = 0.0 if k == 0 else a["start"]
        seg_end = anchors[k + 1]["start"] if k + 1 < len(anchors) else dur
        wa = a["word_index"]
        wb = (anchors[k + 1]["word_index"] - 1) if k + 1 < len(anchors) else len(words) - 1
        if k == 0:
            wa = 0
        parts = []
        if wb >= wa:
            first_cap = None
            if k == 0 and hook:
                # hook: beat pertama berakhir paling lambat di hook_sec
                cut = None
                for i in range(wa, wb):
                    if words[i]["e"] <= hook + 0.05 and not no_cut_after(words, i):
                        cut = i
                if cut is not None and words[cut]["e"] < seg_end - smin * 0.5:
                    parts.append((wa, cut))
                    first_cap = cut + 1
            rest_a = first_cap if first_cap is not None else wa
            if rest_a <= wb:
                for pa, pb in _split_segment(words, rest_a, wb, smax):
                    parts.append((pa, pb))
        # waktu tiap beat
        seg_beats = []
        for j, (pa, pb) in enumerate(parts):
            st = seg_start if j == 0 else words[pa]["s"]
            seg_beats.append({"a": pa, "b": pb, "start": st})
        if not seg_beats:
            seg_beats = [{"a": wa, "b": max(wa, wb), "start": seg_start}]
        for j, bt in enumerate(seg_beats):
            bt["end"] = seg_beats[j + 1]["start"] if j + 1 < len(seg_beats) else seg_end
        # gabung beat terlalu pendek DI DALAM baris storyboard yang sama (hook tidak digabung)
        merged = []
        for bt in seg_beats:
            if merged and (bt["end"] - bt["start"] < smin * 0.75) and not (k == 0 and len(merged) == 1 and hook) \
                    and (bt["end"] - merged[-1]["start"]) <= smax * 1.4:
                merged[-1]["end"], merged[-1]["b"] = bt["end"], bt["b"]
            else:
                merged.append(bt)
        # beat yang masih terlalu panjang (jeda/ekor tanpa kata) dibagi rata
        for bt in merged:
            length = bt["end"] - bt["start"]
            n = max(1, math.ceil(length / (smax * 1.15)))
            for q in range(n):
                beats.append({**bt, "start": bt["start"] + length * q / n, "end": bt["start"] + length * (q + 1) / n,
                              "row": r, "part": f"{q + 1}/{n}" if n > 1 else ""})

    result = []
    first = set()
    for i, bt in enumerate(beats):
        r = bt["row"]
        spoken = " ".join(w["w"] for w in words[bt["a"]:bt["b"] + 1]) if bt["b"] >= bt["a"] else ""
        g = {}
        if r.get("graphic") and r["id"] not in first:      # graphic hanya di beat pertama barisnya
            g = {"graphic": r["graphic"]}
        first.add(r["id"])
        result.append({"id": f"B{i + 1}", "start": round(bt["start"], 3), "end": round(bt["end"], 3),
                       "dur": round(bt["end"] - bt["start"], 3), "text": spoken, "sentence": spoken,
                       "part": bt.get("part", ""), "storyboard": r["id"], "shot": r["shot"],
                       "must_have": r["must_have"], "onscreen_text": r["onscreen_text"], "hook": i == 0, **g})
    write_json(out_path(cfg, "beats.json"), result)
    write_json(out_path(cfg, "storyboard_anchors.json"), anchors)
    log(f"    {len(result)} beat dari {len(anchors)} baris storyboard (shot {smin:g}-{smax:g} dtk, hook {hook:g} dtk)")
    return result, anchors


def apply_shorts_settings(cfg, sb):
    """Pengaturan yang dipaksa di mode storyboard."""
    s = cfg["sequence"]
    w, h = sb["width"], sb["height"]
    if (w, h) == (1080, 1920):
        s["preset"] = "v1080"
    elif (w, h) == (2160, 3840):
        s["preset"] = "v4k"
    else:
        s["preset"], s["width"], s["height"] = "custom", w, h
    s["min_shot"], s["max_shot"] = sb["shot_min"], sb["shot_max"]
    s["orientation_match"] = "prefer" if s.get("orientation_match") == "any" else s.get("orientation_match", "prefer")
    s["framing"] = "fill"
    s["allow_reuse"] = False
    st = cfg.setdefault("style", {})
    st["use_tempo"] = False          # tempo dari storyboard, bukan dari video lama
    cfg["_shorts"] = sb

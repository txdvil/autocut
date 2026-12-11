"""Pecah VO menjadi 'beat' = potongan waktu yang masing-masing diisi satu shot B-roll.

1. Segmen kalimat: dari naskah (1 baris / kalimat = 1 segmen) kalau ada, atau dari tanda baca + jeda.
2. Segmen yang terlalu panjang (> max_shot) dipecah di batas kata (prioritas koma/jeda).
3. Beat yang terlalu pendek (< min_shot) digabung ke tetangganya.
4. Beat dibuat menyambung tanpa celah dari 0 sampai akhir VO.
"""
import math
import os
import re
from difflib import SequenceMatcher

from .config import out_path
from .util import log, normalize_words, write_json

END_PUNCT = re.compile(r"[.!?…]+[\"')\]]*$")
SOFT_PUNCT = re.compile(r"[,;:—–-]+[\"')\]]*$")

# satuan/kata yang tidak boleh dipisah dari angka di depannya ("6,78 | inci", "120 | Hz", "10 | ribu")
UNITS = {
    "inci", "inch", "in", "cm", "mm", "m", "g", "gr", "gram", "kg", "mah", "wh", "w", "watt", "kw", "v", "volt", "a", "ampere",
    "hz", "khz", "mhz", "ghz", "kb", "mb", "gb", "tb", "mbps", "gbps", "mp", "megapiksel", "megapixel", "px", "piksel", "pixel",
    "k", "p", "fps", "nits", "nit", "%", "persen", "derajat", "°", "°c", "c", "x", "kali", "jam", "menit", "detik", "hari",
    "tahun", "bulan", "ribu", "rb", "juta", "jt", "miliar", "triliun", "mm²", "nm", "core", "inti", "lensa", "slot",
}
_NUM_END = re.compile(r"\d[\"')\]]*$")
_DEC_TAIL = re.compile(r"^[.,]\d")
_CURRENCY = {"rp", "rp.", "usd", "$", "idr"}


def _norm(w):
    return re.sub(r"[^\w%°²]", "", (w or "").lower())


def merge_number_tokens(words):
    """Gabungkan pecahan angka desimal dari transkrip: "6" + ",78" -> "6,78" (s dari kata pertama, e dari kedua)."""
    out = []
    for w in words:
        if out and _DEC_TAIL.match(w["w"]) and _NUM_END.search(out[-1]["w"]):
            prev = out[-1]
            out[-1] = {**prev, "w": prev["w"] + w["w"], "e": w["e"]}
        else:
            out.append(dict(w))
    return out


def no_cut_after(words, i):
    """True kalau beat TIDAK boleh dipotong di antara words[i] dan words[i+1]."""
    if i + 1 >= len(words):
        return False
    cur, nxt = words[i]["w"], words[i + 1]["w"]
    if _DEC_TAIL.match(nxt) and _NUM_END.search(cur):
        return True                                   # angka desimal yang belum tergabung
    if _NUM_END.search(cur) and (_norm(nxt) in UNITS or nxt.startswith("%")):
        return True                                   # angka | satuan
    if _norm(cur) in _CURRENCY and re.match(r"^\d", nxt):
        return True                                   # Rp | angka
    if _norm(cur) in ("x", "×") and i > 0 and _NUM_END.search(words[i - 1]["w"]) and re.match(r"^\d", nxt):
        return True                                   # 240 x | 296  (resolusi / dimensi)
    if _NUM_END.search(cur) and _norm(nxt) in ("x", "×") and i + 2 < len(words) and re.match(r"^\d", words[i + 2]["w"]):
        return True                                   # 240 | x 296
    return False


def _script_lines(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        raw = f.read()
    lines = []
    for ln in raw.splitlines():
        ln = ln.strip()
        if not ln or ln.startswith("#"):
            continue
        # pecah lagi per kalimat di dalam baris
        parts = re.split(r"(?<=[.!?…])\s+", ln)
        lines.extend(p.strip() for p in parts if normalize_words(p))
    return lines


def _segments_from_script(words, script_path):
    """Selaraskan baris naskah dengan kata transkrip -> (idx_kata_awal, idx_kata_akhir, teks_naskah)."""
    lines = _script_lines(script_path)
    tr_tok = [(normalize_words(w["w"]) or [""])[0] for w in words]
    sc_tok, sc_line = [], []
    for li, ln in enumerate(lines):
        for t in normalize_words(ln):
            sc_tok.append(t)
            sc_line.append(li)
    sm = SequenceMatcher(a=sc_tok, b=tr_tok, autojunk=False)
    mapping = [None] * len(sc_tok)
    for a, b, n in sm.get_matching_blocks():
        for k in range(n):
            mapping[a + k] = b + k
    # baris -> indeks kata transkrip pertama yang cocok
    line_start = []
    for li in range(len(lines)):
        idxs = [mapping[i] for i in range(len(sc_tok)) if sc_line[i] == li and mapping[i] is not None]
        line_start.append(min(idxs) if idxs else None)
    # isi yang None dengan interpolasi
    known = [(i, s) for i, s in enumerate(line_start) if s is not None]
    if not known:
        return None
    for i in range(len(lines)):
        if line_start[i] is None:
            prev = max((k for k in known if k[0] < i), default=(None, 0), key=lambda k: k[0])
            nxt = min((k for k in known if k[0] > i), default=(None, len(words)), key=lambda k: k[0])
            span_l = (nxt[0] if nxt[0] is not None else len(lines)) - (prev[0] if prev[0] is not None else -1)
            frac = (i - (prev[0] if prev[0] is not None else -1)) / span_l
            line_start[i] = int(prev[1] + (nxt[1] - prev[1]) * frac)
    # pastikan naik
    for i in range(1, len(line_start)):
        line_start[i] = max(line_start[i], line_start[i - 1])
    segs = []
    for i, ln in enumerate(lines):
        a = line_start[i]
        b = (line_start[i + 1] if i + 1 < len(lines) else len(words)) - 1
        if b >= a:
            segs.append((a, b, ln))
        elif segs:
            a0, b0, t0 = segs[-1]
            segs[-1] = (a0, b0, t0 + " " + ln)
    match_ratio = sum(1 for m in mapping if m is not None) / max(1, len(sc_tok))
    return segs, match_ratio


def _segments_from_punct(words, gap=0.6):
    segs, start = [], 0
    for i, w in enumerate(words):
        last = i == len(words) - 1
        pause = (words[i + 1]["s"] - w["e"]) if not last else 0
        if not last and no_cut_after(words, i):
            continue
        if last or END_PUNCT.search(w["w"]) or pause >= gap:
            segs.append((start, i, " ".join(x["w"] for x in words[start:i + 1])))
            start = i + 1
    return segs


def _split_segment(words, a, b, max_shot):
    """Pecah words[a..b] jadi beberapa bagian <= max_shot detik, potong di kata dengan skor terbaik."""
    s, e = words[a]["s"], words[b]["e"]
    n = math.ceil((e - s) / max_shot)
    if n <= 1 or b == a:
        return [(a, b)]
    parts, cur = [], a
    for k in range(1, n):
        target = s + (e - s) * k / n
        best, best_score = None, None
        for i in range(cur, b):
            if no_cut_after(words, i):
                continue
            gap = words[i + 1]["s"] - words[i]["e"]
            score = abs(words[i]["e"] - target) - (0.6 if SOFT_PUNCT.search(words[i]["w"]) else 0) - min(gap, 0.5)
            if best_score is None or score < best_score:
                best, best_score = i, score
        if best is None:
            break
        parts.append((cur, best))
        cur = best + 1
        if cur > b:
            break
    if cur <= b:
        parts.append((cur, b))
    return parts


def build_beats(cfg, transcript):
    dur = transcript["duration"] or transcript["words"][-1]["e"]
    words = merge_number_tokens([w for w in transcript["words"] if w["s"] < dur - 0.05])
    for w in words:
        w["e"] = min(w["e"], dur)
    smin, smax = cfg["sequence"]["min_shot"], cfg["sequence"]["max_shot"]

    script = cfg["project"].get("script")
    segs = None
    if script and os.path.exists(script):
        res = _segments_from_script(words, script)
        if res:
            segs, ratio = res
            log(f"    Naskah diselaraskan: {len(segs)} kalimat, {ratio * 100:.0f}% kata cocok dengan VO")
            if ratio < 0.5:
                log("    [!] Kecocokan naskah rendah - pastikan naskah sama dengan VO")
    if not segs:
        segs = _segments_from_punct(words)
        log(f"    {len(segs)} kalimat dari transkrip")

    # batas kalimat/naskah juga tidak boleh jatuh di antara angka dan satuannya
    fixed = []
    for seg in segs:
        a, b, text = seg
        if fixed and a <= fixed[-1][1] + 1 and no_cut_after(words, fixed[-1][1]):
            pa, pb, pt = fixed[-1]
            take = a
            while take <= b and no_cut_after(words, take - 1):
                take += 1
            fixed[-1] = (pa, take - 1, pt)
            if take > b:
                fixed[-1] = (pa, b, pt + " " + text)
                continue
            a = take
        fixed.append((a, b, text))
    segs = fixed

    raw = []  # (start_word, end_word, sentence_text, sentence_idx)
    for si, (a, b, text) in enumerate(segs):
        for (pa, pb) in _split_segment(words, a, b, smax):
            raw.append([pa, pb, text, si])

    # waktu beat: mulai = awal kata pertama; beat menyambung ke beat berikutnya
    beats = []
    for i, (a, b, text, si) in enumerate(raw):
        start = 0.0 if i == 0 else words[a]["s"]
        beats.append({"a": a, "b": b, "start": start, "sentence": text, "si": si})
    for i, bt in enumerate(beats):
        bt["end"] = beats[i + 1]["start"] if i + 1 < len(beats) else dur

    # gabungkan beat yang terlalu pendek
    merged = []
    for bt in beats:
        if merged and (bt["end"] - bt["start"] < smin or merged[-1]["end"] - merged[-1]["start"] < smin) \
                and (bt["end"] - merged[-1]["start"]) <= smax * 1.5:
            m = merged[-1]
            m["end"], m["b"] = bt["end"], bt["b"]
            if bt["si"] != m["si"]:
                m["sentence"] += " " + bt["sentence"]
        else:
            merged.append(dict(bt))

    # ekor terakhir yang terlalu panjang (mis. musik setelah VO selesai) -> pecah
    out = []
    for bt in merged:
        length = bt["end"] - bt["start"]
        n = max(1, math.ceil(length / (smax * 1.5)))
        for k in range(n):
            nb = dict(bt)
            nb["start"] = bt["start"] + length * k / n
            nb["end"] = bt["start"] + length * (k + 1) / n
            nb["part"] = f"{k + 1}/{n}" if n > 1 else ""
            out.append(nb)

    result = []
    for i, bt in enumerate(out):
        spoken = " ".join(w["w"] for w in words[bt["a"]:bt["b"] + 1])
        result.append({"id": f"B{i + 1}", "start": round(bt["start"], 3), "end": round(bt["end"], 3),
                       "dur": round(bt["end"] - bt["start"], 3), "text": spoken,
                       "sentence": bt["sentence"], "part": bt.get("part", "")})
    write_json(out_path(cfg, "beats.json"), result)
    avg = sum(b["dur"] for b in result) / len(result)
    log(f"    {len(result)} beat/shot, rata-rata {avg:.1f} dtk per shot")
    return result

"""K1 subtitle per kata untuk Mode Shorts (docs/RANCANGAN-kinetik.md).

Kata VO (waktu Whisper) -> unit tampilan (1 kata, atau maks 3 kata untuk style "phrase") -> klip ProRes 4444
transparan per rentang tanpa jeda panjang / tanpa grafis, di track sendiri. Angka kata -> digit ("dua" -> "2"),
angka + satuan digabung ("50 MP" -> "50MP"). Kata di hook boleh lebih besar.
"""
import os
import re

from .util import log, warn, write_json

GAP_HOLD = 0.4       # jeda > ini: kata hilang (bertahan +TAIL setelah selesai diucapkan)
TAIL = 0.15
SEG_GAP = 1.0        # jeda > ini: klip baru
MAX_SEG = 20.0       # panjang maks satu klip (dtk)
PUNCT_END = re.compile(r"[.,!?;:…]+$")


def ccfg(cfg):
    c = dict(cfg.get("captions") or {})
    c.setdefault("enabled", False)
    c.setdefault("style", "word")
    c.setdefault("y", 0.56)
    c.setdefault("size", 0.032)
    c.setdefault("color", "#FFFFFF")
    c.setdefault("hook", True)
    c.setdefault("hide_during_graphics", True)
    c.setdefault("replace", {})
    c.setdefault("srt", True)
    return c


def _clean(w):
    """Kata transkrip -> bentuk tampilan (tanda baca di awal/akhir dibuang, kecuali ? ! %)."""
    t = str(w).strip().strip("\"'“”‘’()[]")
    end = "?" if t.rstrip(".…").endswith("?") else ("!" if t.rstrip(".…").endswith("!") else "")
    t = PUNCT_END.sub("", t).strip("-–—")
    return t, end


def tokens(words, replace=None):
    """Kata transkrip -> token tampilan {text, s, e, num, brk}. brk = akhir kalimat/koma (batas frasa)."""
    from .beats import UNITS
    from .storyboard import _NUMWORDS, _fmt, _parse_number_words
    rep = {str(k).lower(): str(v) for k, v in (replace or {}).items()}
    raw = []
    for w in words:
        t, end = _clean(w["w"])
        if not t:
            continue
        raw.append({"t": t, "low": t.lower(), "end": end, "s": float(w["s"]), "e": float(w["e"]),
                    "brk": bool(PUNCT_END.search(str(w["w"]).strip()))})
    out, i = [], 0
    low = [x["low"] for x in raw]
    while i < len(raw):
        x = raw[i]
        if x["low"] in _NUMWORDS:
            num, n = _parse_number_words(low, i)
            if num is not None and n > 0 and not (n == 1 and x["low"] in ("ribu", "juta", "miliar", "puluh",
                                                                          "ratus", "belas", "koma")):
                last = raw[i + n - 1]
                txt = num.replace(".", ",") if "." in num else num
                out.append({"text": txt, "s": x["s"], "e": last["e"], "num": True,
                            "brk": last["brk"], "end": last["end"]})
                i += n
                continue
        t = rep.get(x["low"], x["t"])
        out.append({"text": t, "s": x["s"], "e": x["e"], "num": bool(re.match(r"^[\d.,]+%?$", t)),
                    "brk": x["brk"], "end": x["end"]})
        i += 1
    # angka + satuan ("50" "MP" -> "50MP"), Rp + angka
    merged = []
    for t in out:
        if merged:
            p = merged[-1]
            unit = t["text"].lower() in UNITS and t["text"].lower() not in ("x", "kali", "in", "a", "c", "p", "k", "m")
            if p["num"] and not p["brk"] and (unit or t["text"] == "%") and t["s"] - p["e"] < 0.35:
                sep = "" if len(t["text"]) <= 3 or t["text"] == "%" else " "
                merged[-1] = {**p, "text": p["text"] + sep + t["text"], "e": t["e"], "brk": t["brk"], "end": t["end"]}
                continue
            if p["text"].lower() == "rp" and t["num"] and not p["brk"]:
                merged[-1] = {**t, "text": "Rp " + t["text"], "s": p["s"]}
                continue
        merged.append(dict(t))
    for t in merged:
        # 5000 -> 5.000 (format Indonesia)
        if not re.fullmatch(r"\d{4}", t["text"]):        # 2026 (tahun) dibiarkan
            t["text"] = re.sub(r"(?<![\d,.])(\d{4,})(?![\d,])",
                               lambda m: f"{int(m.group(1)):,}".replace(",", "."), t["text"])
        t["text"] = (t["text"] + t.pop("end", "")).upper()
    return merged


def units(toks, style="word"):
    """Token -> unit tampilan. phrase: maks 3 kata & 16 huruf, putus di tanda baca / jeda > 0,3 dtk."""
    if style != "phrase":
        return [{"text": t["text"], "s": t["s"], "e": t["e"], "num": t["num"]} for t in toks]
    out, cur = [], []
    for t in toks:
        if cur and (len(cur) >= 3 or len(" ".join(c["text"] for c in cur + [t])) > 16
                    or t["s"] - cur[-1]["e"] > 0.3 or cur[-1]["brk"]):
            out.append(cur)
            cur = []
        cur.append(t)
    if cur:
        out.append(cur)
    return [{"text": " ".join(c["text"] for c in g), "s": g[0]["s"], "e": g[-1]["e"],
             "num": any(c["num"] for c in g)} for g in out]


def timeline(us, dur, fps, hook_sec=0.0, hidden=()):
    """Unit -> waktu tampil dalam frame [f0, f1). Kata bertahan sampai kata berikutnya (jeda <= GAP_HOLD),
    selain itu sampai selesai + TAIL. Rentang `hidden` (frame) dipotong. Hasil unit {text, f0, f1, num, hook}."""
    out = []
    for i, u in enumerate(us):
        nxt = us[i + 1]["s"] if i + 1 < len(us) else dur
        end = nxt if nxt - u["e"] <= GAP_HOLD else min(nxt, u["e"] + TAIL)
        f0, f1 = int(round(u["s"] * fps)), int(round(min(end, dur) * fps))
        if f1 <= f0:
            f1 = f0 + 1
        pieces = [(f0, f1)]
        for h0, h1 in hidden:
            nxtp = []
            for a, b in pieces:
                if b <= h0 or a >= h1:
                    nxtp.append((a, b))
                    continue
                if a < h0:
                    nxtp.append((a, h0))
                if b > h1:
                    nxtp.append((h1, b))
            pieces = nxtp
        for a, b in pieces:
            if b - a >= 2:           # sisa < 2 frame tidak ditampilkan
                out.append({"text": u["text"], "f0": a, "f1": b, "num": u["num"], "hook": u["s"] < hook_sec - 1e-6})
    return out


def segments(tl, fps):
    """Unit (frame) -> klip: putus di jeda > SEG_GAP atau panjang > MAX_SEG."""
    segs, cur = [], []
    for u in tl:
        if cur and (u["f0"] - cur[-1]["f1"] > SEG_GAP * fps or u["f1"] - cur[0]["f0"] > MAX_SEG * fps):
            segs.append(cur)
            cur = []
        cur.append(u)
    if cur:
        segs.append(cur)
    out = []
    for n, g in enumerate(segs, 1):
        a, b = g[0]["f0"], g[-1]["f1"]
        out.append({"type": "caption", "row": f"S{n:02d}", "status": "ok", "start_frame": a, "end_frame": b,
                    "start": a / fps, "dur": (b - a) / fps,
                    "words": [{**u, "f0": u["f0"] - a, "f1": u["f1"] - a} for u in g]})
    return out


def _srt_tc(sec):
    ms = int(round(sec * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def write_srt(path, tl, fps):
    with open(path, "w", encoding="utf-8") as f:
        for n, u in enumerate(tl, 1):
            f.write(f"{n}\n{_srt_tc(u['f0'] / fps)} --> {_srt_tc(u['f1'] / fps)}\n{u['text']}\n\n")
    return path


def hidden_spans(graphics):
    """Rentang frame grafis yang tampil (subtitle disembunyikan di sana)."""
    return sorted((g["start_frame"], g["end_frame"]) for g in graphics or []
                  if g.get("status") != "dibatalkan" and g.get("start_frame") is not None
                  and not g.get("persistent")
                  # judul keyword di atas tampil BERSAMA subtitle (seperti contoh); tengah/bawah = bertumpuk
                  and not (g.get("type") == "keyword" and g.get("position") == "top"))


def plan(cfg, transcript, fps, hook_sec=0.0, graphics=None):
    """Susun klip subtitle (belum dirender). Hasil (klip, timeline unit)."""
    from .storyboard import beat_words
    c = ccfg(cfg)
    if not transcript.get("words"):
        return [], []
    words, dur = beat_words(transcript)
    us = units(tokens(words, c["replace"]), c["style"])
    hid = hidden_spans(graphics) if c["hide_during_graphics"] else []
    tl = timeline(us, dur, fps, hook_sec if c["hook"] else 0.0, hid)
    return segments(tl, fps), tl


def render(cfg, segs, w, h, fps, out_dir):
    """Render klip subtitle ke <out>/captions/S01.mov ... memakai mesin grafis (Chrome headless)."""
    from .media import ffmpeg as ffmpeg_path
    from .motion import Browser, MotionError, find_browser, font_installed, render_one, style
    import time
    if not segs:
        return []
    gcfg = dict(cfg.get("graphics") or {})
    c = ccfg(cfg)
    exe = find_browser(gcfg.get("browser") or "")
    if not exe:
        raise MotionError("Chrome/Edge tidak ditemukan (dibutuhkan untuk render subtitle)")
    st = style(gcfg)
    font = c.get("font") or st["text"]
    if not font_installed(font):
        warn(f"Font subtitle {font} belum terpasang -> sementara pakai Segoe UI")
    gcfg["font_text"] = font
    cdir = os.path.join(out_dir, "captions")
    os.makedirs(cdir, exist_ok=True)
    ff = ffmpeg_path()
    br = None
    for attempt in range(2):
        try:
            br = Browser(exe)
            break
        except Exception as e:                       # Chrome kadang gagal start: coba sekali lagi
            if attempt:
                raise MotionError(f"Chrome tidak bisa dijalankan: {e}")
            time.sleep(1.0)
    done = []
    try:
        t0 = time.time()
        for x in segs:
            name = x["row"]
            mov, png = os.path.join(cdir, name + ".mov"), os.path.join(cdir, name + ".png")
            item = {**x, "data": {"words": x["words"], "y": c["y"], "size": c["size"], "color": c["color"],
                                  "style": c["style"]}}
            try:
                render_one(br, item, w, h, fps, mov, png, gcfg, ff)
            except MotionError as e:
                warn(f"Subtitle {name} gagal dirender: {e}")
                x["render_error"] = str(e)
                continue
            x["clip"], x["file"], x["png"] = name + ".mov", mov, png
            done.append(x)
        log(f"    Subtitle: {len(done)} klip, {sum(len(x['words']) for x in done)} tampilan kata "
            f"({time.time() - t0:.1f} dtk)")
    finally:
        br.close()
    return done


def build(cfg, transcript, w, h, fps, hook_sec, graphics, out_dir, seq_name):
    """Seluruh langkah K1: rencana + render + SRT + captions_plan.json. Gagal render -> peringatan, [] ."""
    from .motion import MotionError
    c = ccfg(cfg)
    segs, tl = plan(cfg, transcript, fps, hook_sec, graphics)
    if not segs:
        warn("Subtitle: tidak ada kata di transkrip")
        return []
    if c["srt"]:
        p = write_srt(os.path.join(out_dir, f"{seq_name}.srt"), tl, fps)
        log(f"    SRT     : {os.path.basename(p)} ({len(tl)} tampilan)")
    try:
        done = render(cfg, segs, w, h, fps, out_dir)
    except MotionError as e:
        warn(f"Subtitle tidak dirender: {e}")
        done = []
    write_json(os.path.join(out_dir, "captions_plan.json"),
               [{k: v for k, v in x.items() if k != "words"} | {"words": [u["text"] for u in x["words"]]}
                for x in segs])
    return done

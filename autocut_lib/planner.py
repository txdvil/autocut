"""Cocokkan setiap beat VO dengan momen footage terbaik, lalu tentukan in/out tiap shot."""
import json
import os

from . import providers
from .config import out_path
from .signals import best_window, window_mean
from .util import extract_json, log, normalize_words, warn, write_json

SYSTEM = (
    "Kamu adalah editor video senior untuk channel review gadget. Kamu memilih B-roll yang paling pas "
    "untuk setiap potongan voice over, seperti editor manusia: visual harus menggambarkan apa yang sedang "
    "diucapkan. Selalu jawab HANYA dengan JSON valid."
)

PROMPT = """TASK:PLAN
{topic}
Di bawah ini ada daftar BEAT (potongan voice over berurutan, masing-masing akan diisi 1 shot B-roll)
dan KATALOG momen footage. ID momen berformat C<klip>@<detik>, artinya klip itu pada detik tersebut.

Aturan memilih:
1. Visual harus sesuai dengan "text" (kata yang diucapkan tepat saat beat itu). "sentence" hanya konteks.
   Contoh: "kameranya tiga lensa" -> close-up modul kamera; "baterainya 5000 mAh" -> layar info baterai / charging.
2. Utamakan momen dengan quality ok; hindari blur/dark/transition.
3. Durasi klip yang tersisa dari detik momen sebaiknya >= "dur" beat.
4. Variasi: jangan pakai momen yang sama dua kali, hindari klip yang sama untuk beat berurutan,
   selang-seling jenis shot (close-up, medium, wide).
5. Kalau tidak ada yang spesifik, pilih beauty shot / shot umum produk yang paling netral.
{orient_rule}
{style_rule}
Beri 3 kandidat per beat, urut dari yang terbaik.

BEATS_JSON:{beats}
END_BEATS
{used}
Jawab dengan format:
{{"plan": [{{"beat": "B1", "candidates": ["C3@4.3", "C1@0.3", "C7@10.3"]}}]}}

CATALOG:
{catalog}"""

STOP = set("yang dan di ke dari ini itu untuk dengan atau juga ada akan bisa saja kita kamu aku saya "
           "nya lah kok sih deh ya tapi karena jadi lebih sangat sudah masih the and of to a in is".split())


ORIENT_NAME = {"h": "horizontal", "v": "vertikal", "sq": "kotak"}


def _matches(clip_o, target_o):
    return target_o == "sq" or clip_o == "sq" or clip_o == target_o


def _build_catalog(index, target_o, mode):
    clips = sorted(index["clips"].items(), key=lambda kv: kv[1].get("label", kv[0]).lower())
    if mode == "only":
        keep = [kv for kv in clips if _matches(kv[1].get("orient", "h"), target_o)]
        if keep:
            dropped = len(clips) - len(keep)
            if dropped:
                log(f"    {dropped} klip {('horizontal' if target_o == 'v' else 'vertikal')} dilewati "
                    f"(mode: hanya footage {ORIENT_NAME[target_o]})")
            clips = keep
        else:
            warn(f"Tidak ada footage {ORIENT_NAME[target_o]} - semua footage tetap dipakai")
    cat_lines, moments, clipmap = [], {}, {}
    for ci, (key, c) in enumerate(clips, start=1):
        cid = f"C{ci}"
        clipmap[cid] = {"rel": c.get("label") or os.path.basename(key), **c}
        o = c.get("orient", "h")
        cat_lines.append(f"# {cid} | {os.path.basename(key)} | {ORIENT_NAME[o]} | {c['duration']:.1f} dtk | {c.get('summary', '')}")
        for m in c["moments"]:
            mid = f"{cid}@{m['t']:.1f}"
            u = window_mean(c["_u"], m["t"] - 0.25, 1.0) if c.get("_u") is not None and len(c["_u"]) else 1.0
            moments[mid] = {"clip": cid, "t": m["t"], "desc": m["desc"], "quality": m["quality"],
                            "thumb": m.get("thumb"), "orient": o, "u": round(u, 2)}
            if u < 0.25:
                continue   # bagian goyang/blur/gelap: tidak ditawarkan ke AI
            q = "" if m["quality"] == "ok" else f" [{m['quality']}]"
            cat_lines.append(f"{mid}: {m['desc']}{q}")
    return "\n".join(cat_lines), moments, clipmap


def _keywords(text):
    return {w for w in normalize_words(text) if len(w) > 2 and w not in STOP}


def _ask_llm(cfg, beats, catalog, moments, orient_rule="", guide=None):
    prov = providers.make(cfg["ai"]["planner"], cfg["api_keys"])
    topic = cfg["project"].get("topic", "")
    batch = max(10, int(cfg["ai"].get("planner_batch", 80)))
    result = {}
    used_hint = []
    approx_tokens = len(catalog) // 3
    if approx_tokens > 90000:
        warn(f"Katalog besar (~{approx_tokens:,} token). Pertimbangkan frame_interval lebih besar "
             f"atau pisahkan footage per proyek supaya lebih murah.")
    for i in range(0, len(beats), batch):
        chunk = beats[i:i + batch]
        log(f"    Mencocokkan beat {i + 1}-{i + len(chunk)} dari {len(beats)}...")
        payload = []
        for b in chunk:
            row = {"id": b["id"], "dur": round(b["dur"], 1), "text": b["text"],
                   "sentence": b["sentence"] if b["sentence"] != b["text"] else ""}
            if guide and guide.examples:
                ex = guide.similar(b["text"] + " " + b["sentence"])
                if ex:
                    row["contoh_editor"] = ex
            if guide and guide.corrections:
                kc = guide.corrections_for(b["text"] + " " + b["sentence"])
                if kc:
                    row["koreksi_editor"] = kc
            payload.append(row)
        style_rule = ""
        if guide and guide.active:
            style_rule = ("7. Ikuti GAYA EDITOR channel ini. 'contoh_editor' = visual yang dulu ia pilih untuk kalimat "
                          "serupa di video sebelumnya; pilih momen katalog yang paling mirip jenis visualnya. "
                          "'koreksi_editor' = kesalahan AI sebelumnya untuk kalimat serupa yang DIGANTI editor: "
                          "JANGAN pilih visual seperti 'ai_dulu_salah', pilih yang seperti 'editor_memilih'.")
            if guide.rules:
                style_rule += "\nATURAN GAYA EDITOR:\n" + "\n".join(f"- {r}" for r in guide.rules)
            tr = guide.template_rule_text()
            if tr:
                style_rule += "\n" + tr
        used = ("Momen yang SUDAH dipakai di beat sebelumnya (hindari): " + ", ".join(used_hint[-150:])) if used_hint else ""
        prompt = PROMPT.format(orient_rule=orient_rule, style_rule=style_rule, topic=f"Topik video: {topic}" if topic else "",
                               beats=json.dumps(payload, ensure_ascii=False), used=used, catalog=catalog)
        data = None
        for attempt in range(2):
            try:
                data = extract_json(prov.chat(SYSTEM, prompt, max_tokens=60 * len(chunk) + 500))
                break
            except Exception as e:
                if attempt == 1:
                    warn(f"Planner AI gagal untuk batch ini ({e}); pakai pencocokan kata kunci")
                    data = {"plan": []}
        for row in data.get("plan", []):
            if not isinstance(row, dict):
                continue
            cands = [str(c).strip() for c in row.get("candidates", []) if str(c).strip() in moments]
            result[str(row.get("beat"))] = cands
            if cands:
                used_hint.append(cands[0])
    return result


def plan(cfg, beats, index):
    from .export_xml import resolve_format
    w, h, _ = resolve_format(cfg, list(index["clips"].values()))
    target_o = "v" if h > w else ("h" if w > h else "sq")
    mode = str(cfg["sequence"].get("orientation_match", "prefer")).lower()
    use_u = cfg["index"].get("usability", True)
    min_u = float(cfg["sequence"].get("min_usability", 0.45))
    if use_u:
        from .learn import load_usability
        model = load_usability(cfg)
        n_sig = 0
        for c in index["clips"].values():
            if c.get("signals"):
                c["_u"] = model.score(c["signals"], c["duration"])
                n_sig += 1
        src = (f"model dari project kamu (AUC {model.d.get('auc', 0):.2f})" if model.trained
               else "aturan standar (belum ada model dari project)")
        log(f"    Kelayakan footage: {n_sig} klip dinilai dengan {src}")
    catalog, moments, clipmap = _build_catalog(index, target_o, mode)
    if use_u:
        dropped = sum(1 for m in moments.values() if m["u"] < 0.25)
        if dropped:
            log(f"    {dropped} momen goyang/blur/gelap tidak ditawarkan ke AI")
    if not moments:
        raise SystemExit("[X] Indeks footage kosong")
    orient_rule = ""
    prefer = mode != "any" and target_o != "sq"
    if prefer:
        orient_rule = (f"6. Video ini {ORIENT_NAME[target_o].upper()} ({w}x{h}). SANGAT utamakan klip bertanda "
                       f"'{ORIENT_NAME[target_o]}'; pakai orientasi lain hanya kalau benar-benar tidak ada yang cocok.")
    log(f"    Sequence {ORIENT_NAME[target_o]} {w}x{h}, footage: "
        + {"prefer": "utamakan orientasi yang sama", "only": "hanya orientasi yang sama", "any": "campur semua"}.get(mode, mode))
    guide = None
    use_style = cfg.get("style", {}).get("enabled", True)
    if use_style or cfg["project"].get("template"):
        from .learn import StyleGuide
        guide = StyleGuide(cfg, target_o)
        if not use_style:   # template tetap dipakai walau gaya pribadi dimatikan
            guide.rules, guide.examples, guide.corrections = [], [], []
        if guide.active:
            if guide.examples or guide.rules:
                log(f"    Memakai gaya editing kamu ({len(guide.examples)} contoh, {len(guide.rules)} aturan)")
            if guide.template:
                t = guide.template
                log(f"    Template: {t['name']} ({'terlatih dari ' + str(t['n_examples']) + ' contoh' if t['trained'] else 'aturan dasar, belum terlatih'})")
        else:
            guide = None
    llm = _ask_llm(cfg, beats, catalog, moments, orient_rule, guide)

    allow_reuse = cfg["sequence"].get("allow_reuse", False)
    skip_head = float(cfg["index"].get("skip_head", 0.3))
    used = {}          # clip_id -> [(s, e)]
    shots = []
    prev_clip = None
    kw_moments = {mid: _keywords(m["desc"]) for mid, m in moments.items()}

    def overlaps(cid, s, e):
        return any(s < ue - 0.05 and e > us + 0.05 for us, ue in used.get(cid, []))

    for b in beats:
        want = _keywords(b["text"]) | _keywords(b["sentence"])
        fallback = sorted(moments, key=lambda mid: (
            prefer and not _matches(moments[mid]["orient"], target_o),
            -(len(want & kw_moments[mid]) * 2 + len(_keywords(b["text"]) & kw_moments[mid])),
            moments[mid]["quality"] != "ok", mid))
        ordered = list(dict.fromkeys(llm.get(b["id"], []) + fallback))

        t_cursor, remaining = b["start"], b["dur"]
        for strict in (True, False, None):   # None = boleh pakai ulang (darurat)
            if remaining <= 0.04:
                break
            for mid in ordered:
                if remaining <= 0.04:
                    break
                m = moments[mid]
                if strict and m["quality"] != "ok":
                    continue
                cid = m["clip"]
                c = clipmap[cid]
                D = c["duration"] - 0.05
                if strict and cid == prev_clip:
                    continue
                if strict and prefer and not _matches(m["orient"], target_o):
                    continue
                score = c.get("_u")
                if score is not None and len(score):
                    need = min(remaining, D)
                    start, u = best_window(score, D, m["t"], need, before=3.0, after=3.0,
                                           head=min(skip_head, D / 3))
                    floor = min_u if strict else (min_u * 0.5 if strict is False else 0.0)
                    if u < floor:
                        continue
                else:
                    u = None
                    start = m["t"]
                    if start + remaining > D:
                        start = max(min(skip_head, D / 3), D - remaining)
                length = min(remaining, D - start)
                if length < min(0.8, remaining):
                    continue
                if strict is not None and not allow_reuse and overlaps(cid, start, start + length):
                    continue
                shots.append({"beat": b["id"], "clip": cid, "rel": c["rel"], "path": c["path"],
                              "moment": mid, "desc": m["desc"], "thumb": m.get("thumb"),
                              "src_in": round(start, 3), "src_out": round(start + length, 3),
                              "rec_in": round(t_cursor, 3), "rec_out": round(t_cursor + length, 3),
                              "text": b["text"], "from_ai": mid in llm.get(b["id"], []),
                              "usable": None if u is None else round(u, 2)})
                used.setdefault(cid, []).append((start, start + length))
                prev_clip = cid
                t_cursor += length
                remaining -= length
        if remaining > 0.04:
            warn(f"{b['id']}: footage kurang, sisa {remaining:.1f} dtk kosong")

    n_ai = sum(1 for s in shots if s["from_ai"])
    n_mis = sum(1 for s in shots if not _matches(clipmap[s["clip"]].get("orient", "h"), target_o))
    if n_mis and prefer:
        warn(f"{n_mis} shot terpaksa memakai footage beda orientasi (footage {ORIENT_NAME[target_o]} kurang)")
    us = [s["usable"] for s in shots if s.get("usable") is not None]
    if us:
        low = sum(1 for x in us if x < min_u)
        log(f"    Rata-rata kelayakan shot terpilih: {sum(us) / len(us):.2f}"
            + (f" ({low} shot di bawah batas {min_u} karena footage terbatas)" if low else ""))
    write_json(out_path(cfg, "plan.json"), {"sequence_name": cfg["project"].get("sequence_name"),
                                            "vo": cfg["project"].get("vo"), "shots": shots, "clips": {
        k: {kk: vv for kk, vv in v.items() if kk not in ("moments", "signals", "_u")} for k, v in clipmap.items()}})
    log(f"    {len(shots)} shot disusun ({n_ai} pilihan AI, {len(shots) - n_ai} cadangan)")
    return shots, clipmap

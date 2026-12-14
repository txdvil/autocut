"""Mode Shorts: pilih klip per beat berdasarkan STORYBOARD (bukan hanya teks VO).

Sengaja dipisah dari planner.py supaya mode video panjang tidak berubah sama sekali.
"""
import json
import os
import re

import numpy as np

from . import padanan, providers
from .config import out_path
from .planner import ORIENT_NAME, _build_catalog, _keywords, _matches
from .signals import best_window, window_mean
from .util import extract_json, log, warn, write_json

SYSTEM = (
    "Kamu adalah editor YouTube Shorts untuk channel review gadget. Kamu memilih B-roll persis sesuai "
    "STORYBOARD yang sudah ditentukan kreator. Kamu jujur: kalau footage yang cocok tidak ada, kamu bilang "
    "tidak ada, bukan memaksakan pengganti. Selalu jawab HANYA dengan JSON valid."
)

PROMPT = """TASK:PLAN_SHORTS
Video: YouTube Shorts vertikal {w}x{h}. {topic}
Tiap BEAT akan diisi tepat 1 klip. Tiap beat punya "shot" = visual yang DITENTUKAN storyboard.
ID momen di KATALOG berformat C<klip>@<detik>. Tag momen: [gerak] = ada gerakan kamera/benda,
[statis] = gambar diam, [layar-nyala] = layar HP menyala/menampilkan sesuatu.

ATURAN (wajib):
1. Pilih momen yang paling sesuai dengan "shot" di storyboard. Teks VO ("text") hanya pendukung.
2. Beat dengan "hook": true (detik 0-{hook:g}) WAJIB momen [gerak] atau [layar-nyala] dan paling sesuai shot S1.
   Jangan pakai momen [statis] untuk hook.
3. Jika "must_have": true dan TIDAK ADA momen yang benar-benar cocok dengan shot, JANGAN pakai pengganti
   yang mirip. Isi "candidates": [] dan tulis di "need" footage apa yang perlu direkam (singkat, konkret).
4. Satu visual per beat. Hindari momen dengan banyak objek yang mengalihkan perhatian dari HP.
5. Jangan pakai momen yang sama dua kali. Jangan pakai klip yang sama di dua beat berturut-turut.
6. Footage akan di-crop vertikal 9:16 (bagian tengah frame horizontal). Hindari momen di mana HP berada
   di tepi frame. Utamakan klip bertanda 'vertikal' kalau sama cocoknya.
7. Durasi pemakaian tidak boleh melebihi durasi momen aslinya: pilih momen yang isinya bertahan
   setidaknya selama "dur" beat.
8. Satu klip hanya akan dipakai untuk SATU baris storyboard. Untuk tiap klip yang cocok dengan baris mana pun,
   tulis di "clip_rows" baris storyboard yang PALING cocok dengan isi klip itu (bukan baris yang pertama kali
   muncul). Contoh: klip lagu diputar + cover album paling cocok untuk baris musik, walaupun layarnya juga
   menyala dan bisa dipakai untuk hook. Tetap cantumkan klip itu sebagai kandidat di baris lain kalau cocok.
9. PADANAN: kata-kata berikut dianggap SEPADAN saat mencocokkan shot dengan momen. Momen yang memakai
   padanannya tetap dihitung cocok (bukan "pengganti"), selama kejadiannya sama:
{padanan}
   Contoh: shot "notifikasi masuk tampil di layar belakang" COCOK dengan momen "panggilan masuk, ikon telepon
   hijau di layar belakang" atau "pesan WhatsApp muncul di layar belakang".
Beri maksimal 3 kandidat per beat (urut terbaik), sebisa mungkin dari klip BERBEDA (supaya masih ada pilihan
kalau klip terbaik ternyata lebih cocok untuk baris lain), dan "reason" singkat (1 kalimat) kenapa cocok.

BEATS_JSON:{beats}
END_BEATS
Jawab dengan format:
{{"plan": [{{"beat": "B1", "candidates": ["C3@4.3"], "reason": "...", "need": ""}}],
 "clip_rows": {{"C3": "S4"}}}}

CATALOG:
{catalog}"""

SCREEN_ON = re.compile(r"menyala|nyala|layar (aktif|hidup|kecil|belakang)|menampilkan|tampil|notifikasi|animasi|"
                       r"scroll|video diputar|cover album|jam|preview|ui\b|lock ?screen", re.I)


def _motion_tags(clip, t):
    """Tag gerak/statis dari sinyal teknis klip di sekitar detik t."""
    rows = clip.get("signals") or []
    if not rows:
        return None
    a = np.array([r for r in rows if t - 1.0 <= r[0] <= t + 1.0] or rows[:1], dtype=float)
    shake, pan, change = a[:, 1].mean(), a[:, 2].mean(), a[:, 6].max()
    return bool(pan > 1.2 or change > 0.06 or shake > 2.0)


def _catalog_text(moments, clipmap):
    lines, last = [], None
    for mid, m in moments.items():
        if m["u"] < 0.25:
            continue
        c = clipmap[m["clip"]]
        if m["clip"] != last:
            lines.append(f"# {m['clip']} | {os.path.basename(c.get('path', ''))} | {ORIENT_NAME.get(c.get('orient', 'h'))} | "
                         f"{c['duration']:.1f} dtk" + (f" | tipe: {c['shot_type']}" if c.get("shot_type") else ""))
            last = m["clip"]
        tags = []
        if m.get("moving") is True:
            tags.append("gerak")
        elif m.get("moving") is False:
            tags.append("statis")
        if m.get("screen_on"):
            tags.append("layar-nyala")
        q = "" if m["quality"] == "ok" else f" [{m['quality']}]"
        lines.append(f"{mid}: {m['desc']}{q}" + (f" [{'] ['.join(tags)}]" if tags else ""))
    return "\n".join(lines)


def plan_shorts(cfg, beats, index, sb):
    from .export_xml import resolve_format
    w, h, _ = resolve_format(cfg, list(index["clips"].values()))
    target_o = "v" if h > w else ("h" if w > h else "sq")
    mode = str(cfg["sequence"].get("orientation_match", "prefer")).lower()
    min_u = float(cfg["sequence"].get("min_usability", 0.45))
    skip_head = float(cfg["index"].get("skip_head", 0.3))

    # kelayakan footage (goyang/blur) tetap dipakai
    if cfg["index"].get("usability", True):
        from .learn import load_usability
        model = load_usability(cfg)
        for c in index["clips"].values():
            if c.get("signals"):
                c["_u"] = model.score(c["signals"], c["duration"])
    _, moments, clipmap = _build_catalog(index, target_o, mode)
    if not moments:
        raise SystemExit("[X] Indeks footage kosong")
    for m in moments.values():
        c = clipmap[m["clip"]]
        m["moving"] = _motion_tags(c, m["t"])
        m["screen_on"] = bool(SCREEN_ON.search(m["desc"] or ""))
    catalog = _catalog_text(moments, clipmap)
    log(f"    Mode Shorts: {len(beats)} beat, sequence {w}x{h}, katalog {sum(1 for m in moments.values() if m['u'] >= 0.25)} momen")
    log("    (contoh gaya & template dimatikan; kelayakan footage & pengutamaan vertikal tetap dipakai)")

    # ---- tanya AI
    payload = [{"id": b["id"], "dur": round(b["dur"], 1), "storyboard": b["storyboard"], "shot": b["shot"],
                "must_have": b["must_have"], "text": b["text"], **({"hook": True} if b.get("hook") else {})}
               for b in beats]
    prov = providers.make(cfg["ai"]["planner"], cfg["api_keys"])
    extra = cfg.get("padanan") or []
    prompt = PROMPT.format(w=w, h=h, hook=sb["hook_sec"], beats=json.dumps(payload, ensure_ascii=False),
                           catalog=catalog, padanan=padanan.prompt_lines(extra),
                           topic=f"Topik: {cfg['project'].get('topic')}" if cfg["project"].get("topic") else "")
    try:
        data = extract_json(prov.chat(SYSTEM, prompt, max_tokens=120 * len(beats) + 20 * len(clipmap) + 600))
    except Exception as e:
        raise SystemExit(f"[X] AI pemilih klip gagal: {e}")
    ai = {}
    for row in data.get("plan", []):
        if isinstance(row, dict) and row.get("beat"):
            ai[str(row["beat"])] = {"candidates": [str(c).strip() for c in row.get("candidates") or [] if str(c).strip() in moments],
                                    "reason": str(row.get("reason") or "").strip(), "need": str(row.get("need") or "").strip()}
    row_ids = [r["id"] for r in sb["rows"]]
    ai_rows = {}
    raw_cr = data.get("clip_rows") if isinstance(data.get("clip_rows"), dict) else {}
    for cid, v in raw_cr.items():
        v = v[0] if isinstance(v, list) and v else v
        if str(cid) in clipmap and str(v) in row_ids:
            ai_rows[str(cid)] = str(v)

    # ---- pilih klip per beat
    # Urutan: beat PERTAMA tiap baris storyboard dipilih duluan (shot utama baris itu), baru beat lanjutan.
    # Beat lanjutan di baris yang sama, berurutan prioritas:
    #   (1) klip LAIN yang cocok (angle lain)  (2) perpanjang shot sebelumnya s/d MAX_EXTEND dtk
    #   (3) bagian lain klip yang SAMA (rentang sumber tidak tumpang tindih, isi berbeda)
    #   (4) klip sisa: dibagikan ke baris lain tapi sama sekali tidak terpakai di sana  (5) kosong.
    # "Jangan klip sama berturut-turut" hanya berlaku ANTAR baris storyboard.
    MAX_EXTEND = 4.0
    used = {}
    assigned = {}            # beat_id -> clip id
    clip_row = {}            # clip id -> baris storyboard yang diwakilinya (1 klip = 1 ide shot)
    picks = {}               # beat_id -> dict shot
    owner = {}               # beat_id -> beat_id pemilik shot (kalau digabung ke shot sebelumnya)
    first_of_row = {i for i, b in enumerate(beats) if i == 0 or beats[i - 1]["storyboard"] != b["storyboard"]}
    order = sorted(first_of_row) + [i for i in range(len(beats)) if i not in first_of_row]

    def overlaps(cid, s_, e_):
        return any(s_ < ue - 0.05 and e_ > us + 0.05 for us, ue in used.get(cid, []))

    def blocked(i):
        out = set()
        for j in (i - 1, i + 1):
            if 0 <= j < len(beats) and beats[j]["storyboard"] != beats[i]["storyboard"] and beats[j]["id"] in assigned:
                out.add(assigned[beats[j]["id"]])
        return out

    def try_pool(b, i, pool, from_ai, only_clips=None, exclude_clips=(), avoid=None, min_gap=0.0, leftover=False):
        dur = b["dur"]
        block = blocked(i)
        for strict in (True, False):           # TIDAK ada lapis "boleh pakai ulang rentang yang sama"
            for mid in pool:
                m = moments[mid]
                cid = m["clip"]
                if only_clips is not None and cid not in only_clips:
                    continue
                if cid in exclude_clips or cid in block:
                    continue
                own = clip_row.get(cid, b["storyboard"])
                if own != b["storyboard"] and not (leftover and cid not in used):
                    continue                   # klip ini milik/mewakili baris storyboard lain -> bukan pengganti
                c = clipmap[cid]
                D = c["duration"] - 0.05
                if D < dur:
                    continue
                if b.get("hook") and not (m.get("moving") or m.get("screen_on")):
                    continue                   # hook wajib bergerak / layar menyala
                if strict and m["quality"] != "ok":
                    continue
                if strict and mode != "any" and target_o != "sq" and not _matches(m.get("orient", "h"), target_o):
                    continue
                if avoid and avoid(m):
                    continue
                # cari titik in terbaik di sekitar momen (aturan 7: maks 1 dtk dari momen aslinya)
                # yang TIDAK bertumpuk dengan rentang yang sudah dipakai
                score = c.get("_u")
                head = min(skip_head, D / 3)
                lo, hi = max(head, m["t"] - 1.0), min(m["t"] + 1.0, D - dur)
                best = None
                cands = []
                x = lo
                while x <= hi + 1e-6:
                    cands.append(x)
                    x += 0.25
                cands += [hi] + [ue + min_gap + 0.01 for us, ue in used.get(cid, []) if lo <= ue + min_gap + 0.01 <= hi]
                for x in cands:
                    if not overlaps(cid, x - min_gap, x + dur + min_gap):
                        uu = window_mean(score, x, dur) if score is not None and len(score) else None
                        key = (uu if uu is not None else 1.0) - 0.02 * abs(x - m["t"])
                        if best is None or key > best[0]:
                            best = (key, x, uu)
                if best is None:
                    continue
                _, start, u = best
                start = round(start, 2)
                if u is not None and u < (min_u if strict else min_u * 0.5):
                    continue
                return {"mid": mid, "cid": cid, "start": start, "len": dur, "u": u, "from_ai": mid in from_ai,
                        "rec_in": b["start"], "rec_out": b["end"], "how": "pilih"}
        return None

    def commit(b, pk):
        used.setdefault(pk["cid"], []).append((pk["start"], pk["start"] + pk["len"]))
        assigned[b["id"]] = pk["cid"]
        clip_row[pk["cid"]] = b["storyboard"]
        picks[b["id"]] = pk
        owner[b["id"]] = b["id"]

    # ---- pool kandidat per beat: kandidat AI beat itu dulu, lalu kandidat AI beat lain di baris yang sama
    # (semua beat dalam satu baris storyboard punya "shot" yang sama)
    row_beats = {}
    for i, b in enumerate(beats):
        row_beats.setdefault(b["storyboard"], []).append(i)
    row_order = list(row_beats)
    row_info = {r["id"]: r for r in sb["rows"]}

    def beat_pool(i):
        own = list(ai.get(beats[i]["id"], {}).get("candidates", []))
        for j in row_beats[beats[i]["storyboard"]]:
            own += [mid for mid in ai.get(beats[j]["id"], {}).get("candidates", []) if mid not in own]
        return own

    # ---- PEMBAGIAN KLIP GLOBAL antar baris storyboard
    # Tiap klip dihitung kecocokannya ke SEMUA baris (urutan kandidat AI + "clip_rows" dari AI + kata kunci shot),
    # lalu tiap baris mendapat 1 klip utama. Baris must_have dengan pilihan paling sedikit dilayani duluan,
    # dan klip diberikan ke baris yang PALING cocok dengannya. Klip lain dicadangkan untuk baris terbaiknya
    # (angle tambahan); kalau tidak terpakai di sana, boleh dipakai baris lain sebagai sisa.
    ai_fit = {}
    for r, idxs in row_beats.items():
        for i in idxs:
            for k, mid in enumerate(ai.get(beats[i]["id"], {}).get("candidates", [])):
                cid = moments[mid]["clip"]
                ai_fit[(r, cid)] = max(ai_fit.get((r, cid), 0.0), 1.0 - 0.2 * k)
    # kata kunci + tanda padanan (~notif, ~musik, ...) supaya "notifikasi" cocok dengan "panggilan masuk"
    row_kw = {r: _keywords(row_info[r]["shot"] + " " + row_info[r]["onscreen_text"])
              | padanan.tags(row_info[r]["shot"] + " " + row_info[r]["onscreen_text"], extra) for r in row_beats}
    clip_kw = {}
    for m in moments.values():
        if m["u"] >= 0.25:
            clip_kw.setdefault(m["clip"], []).append(_keywords(m["desc"]) | padanan.tags(m["desc"], extra))

    def kw_sim(r, cid):
        want = row_kw[r]
        return max((len(want & k) / len(want) for k in clip_kw.get(cid, [])), default=0.0) if want else 0.0

    # jenis shot (opsi index.shot_type): +0,5 kalau tipe klip = tipe yang diminta kolom shot
    use_st = bool(cfg["index"].get("shot_type"))
    if use_st:
        from .shottype import wanted
        row_st = {r: wanted(row_info[r]["shot"]) for r in row_beats}

    fit = {}
    for (r, cid), a in ai_fit.items():
        fit[(r, cid)] = round(a + (0.5 if ai_rows.get(cid) == r else 0.0) + 0.5 * kw_sim(r, cid)
                              + (0.5 if use_st and clipmap[cid].get("shot_type") in row_st[r] else 0.0), 3)
    fit_clips = sorted({cid for _, cid in fit}, key=lambda c: int(c[1:]) if c[1:].isdigit() else 0)
    home = {}
    for cid in fit_clips:
        cand = [(fit[(r, cid)], -row_order.index(r), r) for r in row_order if (r, cid) in fit]
        home[cid] = max(cand)[2]

    # klip yang secara teknis bisa jadi shot utama (beat pertama) tiap baris
    opts = {}
    for r in row_order:
        i0 = row_beats[r][0]
        pool0 = beat_pool(i0)
        opts[r] = [cid for cid in fit_clips if (r, cid) in fit and
                   try_pool(beats[i0], i0, [mid for mid in pool0 if moments[mid]["clip"] == cid], set(pool0))]

    primary, taken = {}, set()

    def avail(r):
        return [c for c in opts[r] if c not in taken]

    def prio(r):
        return (not row_info[r]["must_have"], len(avail(r)),
                -max([fit[(r, c)] for c in avail(r)], default=0.0), row_order.index(r))

    # tahap 1: tiap baris mendapat klip yang PALING cocok untuknya (klip yang baris terbaiknya = baris ini)
    for r in sorted(row_order, key=prio):
        own = [c for c in avail(r) if home[c] == r]
        if own:
            primary[r] = max(own, key=lambda c: fit[(r, c)])
            taken.add(primary[r])
    # tahap 2: baris yang belum punya klip mengambil klip sisa; must_have dengan pilihan paling sedikit duluan
    pending = [r for r in row_order if r not in primary and opts[r]]
    while pending:
        r = min(pending, key=prio)
        pending.remove(r)
        av = avail(r)
        if av:
            def critical(c):                     # satu-satunya pilihan baris lain yang belum dilayani
                return any(c in opts[x] and len(avail(x)) == 1 for x in pending)
            primary[r] = max(av, key=lambda c: (not critical(c), fit[(r, c)]))
            taken.add(primary[r])
            continue
        # tidak ada sisa: pinjam klip utama baris lain HANYA kalau baris itu masih punya klip cadangan
        # yang paling cocok untuknya (jadi baris itu tetap terisi footage miliknya sendiri)
        best = None
        for c in opts[r]:
            v = next((x for x, cc in primary.items() if cc == c), None)
            if v is None or (row_info[v]["must_have"] and not row_info[r]["must_have"]):
                continue
            alts = [a_ for a_ in avail(v) if home[a_] == v]
            if alts:
                alt = max(alts, key=lambda a_: fit[(v, a_)])
                cand = (fit[(r, c)] - (fit[(v, c)] - fit[(v, alt)]), c, v, alt)
                if best is None or cand[0] > best[0]:
                    best = cand
        if best:
            _, c, v, alt = best
            primary[v], primary[r] = alt, c
            taken.add(alt)
    for cid in fit_clips:
        clip_row[cid] = home[cid]
    for r, cid in primary.items():
        clip_row[cid] = r
    log("    Pembagian klip antar baris storyboard:")
    for r in row_order:
        if r in primary:
            c = primary[r]
            extra_ = [x for x in fit_clips if clip_row[x] == r and x != c]
            alt = sorted(((fit[(x, c)], x) for x in row_order if x != r and (x, c) in fit), reverse=True)
            note = f"; juga cocok {', '.join(f'{x} {s:.2f}' for s, x in alt)}" if alt else ""
            log(f"      {r}: {os.path.basename(clipmap[c].get('path', c))} (skor {fit[(r, c)]:.2f}{note})"
                + (f" + cadangan {', '.join(os.path.basename(clipmap[x].get('path', x)) for x in extra_)}" if extra_ else ""))
        elif opts[r]:
            log(f"      {r}: - (semua pilihan sudah dipakai baris yang lebih cocok)")
        else:
            log(f"      {r}: - (tidak ada kandidat)")

    for i in order:
        b = beats[i]
        info = ai.get(b["id"], {"candidates": [], "reason": "", "need": ""})
        pool = beat_pool(i)
        from_ai = set(pool)
        if not b["must_have"] and not pool:
            # baris opsional: boleh cadangan berdasarkan kata kunci shot (tetap tanpa pakai ulang)
            want = _keywords(b["shot"]) | _keywords(b["text"]) | padanan.tags(b["shot"] + " " + b["text"], extra)

            def mkw(mid):
                return _keywords(moments[mid]["desc"]) | padanan.tags(moments[mid]["desc"], extra)
            ranked = sorted((mid for mid in moments if moments[mid]["u"] >= 0.25),
                            key=lambda mid: -len(want & mkw(mid)))
            pool = [mid for mid in ranked if len(want & mkw(mid)) >= 2][:8]
        if i in first_of_row:
            p = primary.get(b["storyboard"])
            if p:   # klip utama hasil pembagian global dicoba paling dulu
                pool = [mid for mid in pool if moments[mid]["clip"] == p] + \
                       [mid for mid in pool if moments[mid]["clip"] != p]
            pk = try_pool(b, i, pool, from_ai)
            if pk:
                commit(b, pk)
            continue
        row_clips = {assigned[x["id"]] for x in beats if x["storyboard"] == b["storyboard"] and x["id"] in assigned}
        # (1) angle lain: klip yang belum dipakai di baris ini
        pk = try_pool(b, i, pool, from_ai, exclude_clips=row_clips)
        if pk:
            commit(b, pk)
            continue
        # (2) perpanjang shot beat sebelumnya (baris sama, bukan hook) sampai maks MAX_EXTEND dtk
        prev = beats[i - 1]
        if prev["storyboard"] == b["storyboard"] and prev["id"] in owner and not prev.get("hook"):
            hold = owner[prev["id"]]
            pkp = picks[hold]
            c = clipmap[pkp["cid"]]
            D = c["duration"] - 0.05
            new_len = (b["end"] - pkp["rec_in"])
            ext_s, ext_e = pkp["start"] + pkp["len"], pkp["start"] + new_len
            score = c.get("_u")
            ok_u = True
            if score is not None and len(score):
                ok_u = window_mean(score, ext_s, ext_e - ext_s) >= min_u * 0.5
            if new_len <= MAX_EXTEND + 1e-6 and ext_e <= D and ok_u and not overlaps(pkp["cid"], ext_s, ext_e):
                used[pkp["cid"]].append((ext_s, ext_e))
                pkp["len"], pkp["rec_out"], pkp["how"] = new_len, b["end"], "diperpanjang"
                owner[b["id"]] = hold
                assigned[b["id"]] = pkp["cid"]
                continue
        # (3) bagian lain klip yang SAMA (di baris ini): rentang sumber tak tumpang tindih & momen berbeda
        if row_clips:
            same_pool = [mid for mid in pool if moments[mid]["clip"] in row_clips]
            same_pool += [mid for mid in moments if moments[mid]["clip"] in row_clips and mid not in same_pool]
            # jeda >= 0.5 dtk dari bagian yang sudah dipakai, supaya cut-nya terlihat sebagai shot baru
            # (lanjutan aksi boleh), bukan lompatan kecil yang terlihat seperti glitch
            pk = try_pool(b, i, same_pool, from_ai, only_clips=row_clips, min_gap=0.5)
            if pk:
                pk["how"] = "klip sama, bagian lain"
                commit(b, pk)
                continue

    # (4) klip sisa: cadangan baris lain yang sama sekali tidak terpakai di sana (urut waktu)
    for i, b in enumerate(beats):
        if b["id"] in owner:
            continue
        pool = beat_pool(i)
        row_clips = {assigned[x["id"]] for x in beats if x["storyboard"] == b["storyboard"] and x["id"] in assigned}
        pk = try_pool(b, i, pool, set(pool), exclude_clips=row_clips, leftover=True)
        if pk:
            pk["how"] = "klip sisa baris lain"
            commit(b, pk)
    # (5) kosong

    def reason_for(b, mid):
        own = ai.get(b["id"], {})
        if mid in own.get("candidates", []):
            return own.get("reason", "")
        for j in row_beats[b["storyboard"]]:
            o = ai.get(beats[j]["id"], {})
            if mid in o.get("candidates", []):
                return o.get("reason", "")
        return ""

    def alloc_note(cid, r):
        if (r, cid) not in fit:
            return ""
        alt = sorted(((fit[(x, cid)], x) for x in row_order if x != r and (x, cid) in fit), reverse=True)
        s = f"cocok untuk {r} (skor {fit[(r, cid)]:.2f})"
        if alt:
            s += "; juga cocok " + ", ".join(f"{x} ({v:.2f})" for v, x in alt)
        return s

    shots, gaps = [], []
    for b in beats:
        info = ai.get(b["id"], {"candidates": [], "reason": "", "need": ""})
        if b["id"] not in owner:
            # klip yang sebenarnya cocok untuk baris ini tapi dipakai baris lain yang lebih cocok
            lent = sorted({(clip_row[c], os.path.basename(clipmap[c].get("path", c))) for c in fit_clips
                           if (b["storyboard"], c) in fit and c in used and clip_row.get(c) != b["storyboard"]})
            gaps.append({"beat": b["id"], "storyboard": b["storyboard"], "rec_in": b["start"], "rec_out": b["end"],
                         "must_have": b["must_have"], "need": info["need"] or b["shot"], "onscreen_text": b["onscreen_text"],
                         "lent": [{"row": r_, "clip": n_} for r_, n_ in lent]})
            continue
        if owner[b["id"]] != b["id"]:
            continue                            # digabung ke shot sebelumnya (diperpanjang)
        pk = picks[b["id"]]
        m = moments[pk["mid"]]
        c = clipmap[pk["cid"]]
        merged = [x["id"] for x in beats if owner.get(x["id"]) == b["id"]]
        why = reason_for(b, pk["mid"]) if pk["from_ai"] else ""
        shots.append({"beat": b["id"], "beats": merged, "clip": pk["cid"], "rel": c["rel"], "path": c["path"],
                      "moment": pk["mid"], "desc": m["desc"], "thumb": m.get("thumb"), "src_in": round(pk["start"], 3),
                      "src_out": round(pk["start"] + pk["len"], 3), "rec_in": round(pk["rec_in"], 3),
                      "rec_out": round(pk["rec_out"], 3), "text": " ".join(x["text"] for x in beats if x["id"] in merged),
                      "from_ai": pk["from_ai"], "usable": None if pk["u"] is None else round(pk["u"], 2),
                      "storyboard": b["storyboard"], "shot": b["shot"], "onscreen_text": b["onscreen_text"],
                      "reason": (why if pk["from_ai"] else
                                 ("bagian lain dari klip yang sama di baris storyboard ini" if pk["how"] == "klip sama, bagian lain"
                                  else "cadangan kata kunci (baris opsional)")),
                      "alloc": alloc_note(pk["cid"], b["storyboard"]),
                      "how": pk["how"], "crop_x": None, "moving": m.get("moving"), "hook": bool(b.get("hook"))})

    # ---- posisi subjek untuk crop vertikal (hanya shot terpilih, di-cache)
    from .subject import subject_positions
    subject_positions(cfg, shots, clipmap, w, h)

    # ---- daftar footage yang belum ada (per baris storyboard)
    missing, seen = [], {}
    filled_rows = {s_["storyboard"] for s_ in shots}
    for g in gaps:
        key = g["storyboard"]
        if key in seen:
            seen[key]["beats"].append(g["beat"])
            continue
        item = {"storyboard": key, "beats": [g["beat"]], "optional": not g["must_have"],
                "partial": key in filled_rows, "need": g["need"], "lent": g.get("lent", [])}
        seen[key] = item
        missing.append(item)
    for it in missing:
        if it["partial"]:
            n = len(it["beats"])
            row = next(b for b in beats if b["storyboard"] == it["storyboard"])
            it["need"] = (f"{n} angle/klip LAIN untuk shot ini (klip yang ada sudah dipakai/diperpanjang maks 4 dtk "
                          f"dan tidak ada bagian lain yang cocok): {row['shot']}")
        if use_st:
            have = {c.get("shot_type") for c in clipmap.values()}
            lack = [t for t in row_st.get(it["storyboard"], []) if t not in have]
            if lack:
                from .shottype import label as st_label
                it["shot_type"] = lack
                it["need"] += " | jenis shot belum ada di katalog: " + ", ".join(st_label(t) for t in lack)
        if it["lent"]:
            it["note"] = ("Klip yang juga cocok sudah dipakai baris yang lebih cocok: "
                          + ", ".join(f"{x['clip']} -> {x['row']}" for x in it["lent"]))

    write_json(out_path(cfg, "plan.json"), {
        "mode": "shorts", "sequence_name": cfg["project"].get("sequence_name"), "vo": cfg["project"].get("vo"),
        "storyboard": sb.get("path"), "missing": missing, "shots": shots, "gaps": gaps,
        "allocation": {"primary": primary, "clip_row": {k: v for k, v in clip_row.items() if k in fit_clips},
                       "fit": {f"{r}|{c}": v for (r, c), v in sorted(fit.items())}},
        "clips": {k: {kk: vv for kk, vv in v.items() if kk not in ("moments", "signals", "_u")} for k, v in clipmap.items()}})
    ext = sum(1 for x in shots if x.get("how") == "diperpanjang")
    same = sum(1 for x in shots if x.get("how") == "klip sama, bagian lain")
    left = sum(1 for x in shots if x.get("how") == "klip sisa baris lain")
    log(f"    {len(shots)} shot terisi ({ext} diperpanjang, {same} bagian lain klip yang sama"
        + (f", {left} klip sisa baris lain" if left else "") + f"), {len(gaps)} beat kosong")
    for it in missing:
        tag = " (opsional)" if it["optional"] else ""
        log(f"    MISSING {it['storyboard']}{tag} [{', '.join(it['beats'])}]: {it['need']}")
        if it.get("note"):
            log(f"      ({it['note']})")
    return shots, clipmap, {"gaps": gaps, "missing": missing}

"""Revisi lewat kalimat (chatbot revisi, tahap R1: klip, transisi, SFX, zoom).

Alur: kalimat user -> AI (`ai.planner`, TASK:REVISE, 1 panggilan teks) -> daftar OPERASI JSON dari daftar tetap
-> kode memvalidasi & menerapkan di salinan status hasil terakhir -> XML + laporan versi baru
`<output>/revisi/revN/<sequence> revN.xml`. AI tidak pernah menulis plan/XML langsung.

Status hasil (`autocut_state.json`) ditulis di akhir tiap proses AutoCut biasa (= rev1) dan tiap revisi. Isinya
cukup untuk membuat XML ulang tanpa index ulang, transkrip ulang, atau AI pemilih shot: shot (termasuk zoom &
crop), klip, beat, grafis (+SFX), transisi (+aset & SFX), config (tanpa API key), kunci & larangan klip.

Operasi (rujukan: shot "#7", waktu sequence "12.5" / "00:12", baris "S3", klip "C5", transisi "T2"):
  replace_shot {ref, want?, clip?}     ganti klip (dicari kode dari katalog: kata kunci + padanan + jenis shot
                                       + kelayakan; klip yang sudah dipakai shot lain dihindari)
  shift_shot {ref, by_sec?}            bagian lain dari klip yang sama
  ban_clip {clip, scope?}              klip jangan dipakai lagi (shot yang memakainya diganti); scope "selamanya"
                                       -> juga daftar larangan permanen (style_library/clip_blocklist.json):
                                       proses AutoCut berikutnya tidak memakai klip itu (filter_blocked)
Belajar (`revisi.learn`, default mati): klip yang diganti user dicatat sebagai koreksi di learned.json (dipakai
planner video panjang lewat StyleGuide, sama seperti koreksi editan), volume SFX & frekuensi transisi yang
diubah dicatat (revisi_prefs.json) -> saran "jadikan default" di panel kalau polanya berulang.
  lock_shot {ref}                      kunci shot
  zoom {ref, value: in|out|off}
  remove_transition {ref} / add_transition {at, kind?, file?} / change_transition {ref, kind?, file?}
  transition_frequency {value: jarang|sedang|sering|setiap_cut|lebih_jarang|lebih_sering, max_ratio?}
  sfx_gain {ref|"all", delta_db} / remove_sfx {ref} / change_sfx {ref, kind?, file?}
  edit_graphic {row, type?, data}      ubah teks/angka/tipe grafis (divalidasi; angka dicek ke VO baris itu)
  remove_graphic {row} / add_graphic {row, type?, data?, trigger_word?} (tanpa data = tampilkan lagi grafis
                                       yang dibatalkan) / move_graphic {row, trigger_word? | at? | by_sec?, dur?}
                                       -> hanya grafis yang berubah yang dirender ulang (folder revN/graphics)
  answer {text} / cannot {reason}
"""
import copy
import datetime
import json
import time
import os
import re

from . import __version__
from .util import log, normalize_words, read_json, warn, write_json

STATE = "autocut_state.json"
REV_DIR = "revisi"
FREQS = ["jarang", "sedang", "sering", "setiap_cut"]
OPS = {"replace_shot", "shift_shot", "ban_clip", "lock_shot", "zoom", "remove_transition", "add_transition",
       "change_transition", "transition_frequency", "sfx_gain", "remove_sfx", "change_sfx", "edit_graphic",
       "remove_graphic", "add_graphic", "move_graphic", "answer", "cannot"}


class RevisiError(RuntimeError):
    pass


# ---------------------------------------------------------------- status
def _slim(c):
    return {k: v for k, v in c.items() if k not in ("moments", "signals", "_u")}


def save_state(cfg, mode, sb_path, shots, clipmap, extra, beats, graphics, transitions, sfx_rows, xml_path,
               rev=1, root=None, locks=None, bans=None, base_name=None, captions=None):
    """Tulis autocut_state.json di folder output (proses biasa = rev1)."""
    c = copy.deepcopy(cfg)
    c.pop("api_keys", None)
    if rev == 1 and root is None:
        # proses AutoCut biasa = hasil baru: revisi hasil lama diarsip supaya tidak tercampur
        old = os.path.join(cfg["project"]["output_dir"], REV_DIR)
        if os.path.isdir(old):
            os.replace(old, old + "_lama_" + datetime.datetime.now().strftime("%Y%m%d-%H%M%S"))
    state = {"version": __version__, "rev": rev, "mode": mode, "sb_path": sb_path,
             "root": root or cfg["project"]["output_dir"],
             "base_name": base_name or cfg["project"].get("sequence_name") or "AutoCut",
             "cfg": c, "shots": shots, "clips": {k: _slim(v) for k, v in clipmap.items()}, "extra": extra,
             "beats": beats, "graphics": graphics, "transitions": transitions, "sfx_rows": sfx_rows,
             "xml": xml_path, "locks": locks or [], "bans": bans or [], "captions": captions}
    path = os.path.join(cfg["project"]["output_dir"], STATE)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1, default=str)
    os.replace(path + ".tmp", path)
    return path


def _rev_dirs(root):
    d = os.path.join(root, REV_DIR)
    out = {}
    if os.path.isdir(d):
        for n in os.listdir(d):
            m = re.fullmatch(r"rev(\d+)", n)
            if m and os.path.exists(os.path.join(d, n, STATE)):
                out[int(m.group(1))] = os.path.join(d, n)
    return out


def load_state(root, rev=None):
    """Status versi `rev` (None = terbaru). rev1 = hasil proses biasa di `root`."""
    revs = _rev_dirs(root)
    if rev is None:
        rev = max(revs) if revs else 1
    if rev != 1 and rev not in revs:
        raise RevisiError(f"versi rev{rev} tidak ada")
    st = read_json(os.path.join(revs[rev] if rev != 1 else root, STATE))
    if not st:
        raise RevisiError("Belum ada hasil yang bisa direvisi di folder output ini. Jalankan AutoCut sekali dulu "
                          f"(v0.9.21 ke atas menyimpan {STATE}; index & transkrip memakai cache, jadi cepat).")
    return st


def _run_cfg(cfg, st):
    """Config untuk revisi: config tersimpan + API key / AI / harga dari config sekarang."""
    rc = copy.deepcopy(st["cfg"])
    for k in ("api_keys", "ai", "prices", "revisi"):
        if k in cfg:
            rc[k] = copy.deepcopy(cfg[k])
    return rc


# ---------------------------------------------------------------- rujukan
def _sec(v):
    """'12' / '12.5' / '00:12' / '1:02.5' -> detik."""
    s = str(v).strip().lower().replace(",", ".").removesuffix("dtk").removesuffix("s").strip()
    m = re.fullmatch(r"(?:(\d+):)?(\d+(?:\.\d+)?)", s)
    if not m:
        return None
    return int(m.group(1) or 0) * 60 + float(m.group(2))


def shot_idx(st, ref):
    """Indeks shot (0-based) dari rujukan."""
    r = str(ref).strip()
    shots = st["shots"]
    m = re.fullmatch(r"#\s*(\d+)", r)
    if m:
        i = int(m.group(1)) - 1
        if not 0 <= i < len(shots):
            raise RevisiError(f"shot {r} tidak ada (1-{len(shots)})")
        return [i]
    if re.fullmatch(r"[Ss]\d+", r):
        out = [i for i, s in enumerate(shots) if str(s.get("storyboard", "")).upper() == r.upper()]
        if not out:
            raise RevisiError(f"tidak ada shot di baris {r.upper()}")
        return out
    if re.fullmatch(r"[Cc]\d+", r):
        out = [i for i, s in enumerate(shots) if s["clip"].upper() == r.upper()]
        if not out:
            raise RevisiError(f"klip {r.upper()} tidak dipakai di shot mana pun")
        return out
    t = _sec(r)
    if t is None:
        raise RevisiError(f"rujukan shot '{r}' tidak dikenal (pakai #nomor, waktu, S#, atau C#)")
    for i, s in enumerate(shots):
        if s["rec_in"] - 1e-3 <= t < s["rec_out"]:
            return [i]
    raise RevisiError(f"tidak ada shot di detik {t:g}")


def trans_idx(st, ref):
    r = str(ref).strip()
    tr = st.get("transitions") or []
    if not tr:
        raise RevisiError("belum ada transisi")
    m = re.fullmatch(r"[Tt]\s*(\d+)", r)
    if m:
        i = int(m.group(1)) - 1
        if not 0 <= i < len(tr):
            raise RevisiError(f"transisi {r.upper()} tidak ada (T1-T{len(tr)})")
        return i
    if re.fullmatch(r"[Ss]\d+", r):
        for i, x in enumerate(tr):
            if str(x.get("row") or "").upper() == r.upper():
                return i
        raise RevisiError(f"tidak ada transisi di awal baris {r.upper()}")
    t = _sec(r)
    if t is None:
        raise RevisiError(f"rujukan transisi '{r}' tidak dikenal (pakai T#, S#, atau waktu)")
    i = min(range(len(tr)), key=lambda k: abs(tr[k]["time"] - t))
    if abs(tr[i]["time"] - t) > 1.5:
        raise RevisiError(f"tidak ada transisi di sekitar detik {t:g}")
    return i


def sfx_items(st, ref):
    """Objek (transisi / grafis) pemilik SFX yang dirujuk."""
    r = str(ref).strip()
    owners = [x for x in st.get("transitions") or [] if x.get("sfx")] + \
             [g for g in st.get("graphics") or [] if g.get("sfx")]
    if r.lower() in ("all", "semua", "*", ""):
        if not owners:
            raise RevisiError("belum ada SFX")
        return owners
    if re.fullmatch(r"[Tt]\s*\d+", r):
        x = st["transitions"][trans_idx(st, r)]
        if not x.get("sfx"):
            raise RevisiError(f"transisi {r.upper()} tidak punya SFX")
        return [x]
    m = re.fullmatch(r"(?:[Gg]:?)?([Ss]\d+)", r)
    if m:
        out = [g for g in st.get("graphics") or [] if g.get("sfx") and g["row"].upper() == m.group(1).upper()]
        out = out or [x for x in st.get("transitions") or [] if x.get("sfx")
                      and str(x.get("row") or "").upper() == m.group(1).upper()]
        if not out:
            raise RevisiError(f"tidak ada SFX di baris {m.group(1).upper()}")
        return out
    t = _sec(r)
    if t is None or not owners:
        raise RevisiError(f"rujukan SFX '{r}' tidak dikenal (pakai all, T#, S#, atau waktu)")
    best = min(owners, key=lambda x: abs(_sfx_at(x) - t))
    if abs(_sfx_at(best) - t) > 1.5:
        raise RevisiError(f"tidak ada SFX di sekitar detik {t:g}")
    return [best]


def _sfx_at(x):
    return x["time"] if "time" in x else x["sfx"].get("key", x["start"])


def _who(x):
    return f"transisi {x['time']:.2f} dtk" if "time" in x else f"grafis {x['row']} {x['type']}"


# ---------------------------------------------------------------- konteks & AI
def _tc(t):
    return f"{int(t // 60):02d}:{t % 60:04.1f}"


def context(st, catalog=None):
    L = [f"MODE: {'Shorts (storyboard)' if st['mode'] == 'shorts' else 'video panjang'}; versi rev{st['rev']}",
         "SHOTS (#nomor waktu-sequence baris klip | isi footage | VO):"]
    for i, s in enumerate(st["shots"], 1):
        why = "; ".join(x for x in (s.get("how"), s.get("reason"), s.get("alloc")) if x)
        L.append(f"#{i} {_tc(s['rec_in'])}-{_tc(s['rec_out'])} {s.get('storyboard') or '-'} {s['clip']}"
                 f"{' zoom-' + s['zoom'] if s.get('zoom') else ''}"
                 f"{' kelayakan ' + format(s['usable'], '.2f') if s.get('usable') is not None else ''}"
                 f" | {s.get('desc', '')[:90]} | VO: {s.get('text', '')[:70]}" + (f" | alasan: {why[:110]}" if why else ""))
    ex = st.get("extra") or {}
    for m in ex.get("missing") or []:
        L.append(f"MISSING {m['storyboard']}: {m['need'][:140]}" + (f" ({m['note'][:100]})" if m.get("note") else ""))
    tr = st.get("transitions") or []
    L.append("TRANSISI:" + ("" if tr else " (tidak ada)"))
    for i, x in enumerate(tr, 1):
        sx = x.get("sfx")
        L.append(f"T{i} {x['time']:.2f} dtk {x.get('row') or ''} {x['category']} {os.path.basename(x['file'])}"
                 f" | alasan: {x.get('reason', '')[:60]}"
                 + (f" | SFX {sx['rel']} {sx['gain_db']:+.1f} dB" + (f" nada {x['tone']}" if x.get("tone") else "") if sx else ""))
    gr = st.get("graphics") or []
    if gr:
        L.append("GRAFIS (baris tipe waktu data | status):")
        for g in gr:
            sx = g.get("sfx")
            on = g.get("status") != "dibatalkan"
            L.append(f"{g['row']} {g['type']} " + (f"{g['start']:.2f}-{g['start'] + g['dur']:.2f} dtk " if on else "")
                     + json.dumps(g.get("data") or {}, ensure_ascii=False)[:160]
                     + (" | TAMPIL" if on else " | TIDAK TAMPIL") + (f" ({g['note']})" if g.get("note") else "")
                     + (f" | angka VO: {g['angka_vo']}" if g.get("angka_vo") else "")
                     + (f" | SFX {sx['rel']} {sx['gain_db']:+.1f} dB" if sx else ""))
    if st.get("bans"):
        L.append("KLIP DILARANG: " + ", ".join(st["bans"]))
    L.append("KATALOG KLIP:")
    for cid, c in sorted((catalog or st["clips"]).items(), key=lambda kv: int(kv[0][1:])):
        ms = []
        for m in c.get("moments", [])[:4]:
            d = m["desc"][:70]
            if d not in ms:
                ms.append(d)
        L.append(f"{cid} | {c.get('rel', '')} | {c.get('duration', 0):.1f} dtk"
                 + (f" | tipe {c['shot_type']}" if c.get("shot_type") else "")
                 + (f" | {c['summary'][:80]}" if c.get("summary") else "") + ("" if not ms else " | " + " / ".join(ms)))
    return "\n".join(L)


PROMPT = """TASK:REVISE
Kamu asisten revisi rough cut video (AutoCut, Premiere). User tidak puas dengan sebagian hasil dan menulis
permintaan revisi. Terjemahkan permintaan itu menjadi OPERASI dari daftar di bawah. Jangan mengarang shot, klip,
transisi, atau waktu yang tidak ada di KONTEKS.

Rujukan: shot "#7" (nomor shot), waktu sequence dalam detik ("12.5"; "detik 12" = "12"), baris storyboard "S3",
klip "C5", transisi "T2". SFX: "all", "T2" (SFX transisi), "S5" (SFX grafis baris S5), atau waktu.
Operasi:
- {{"op":"replace_shot","ref":"#7","want":"deskripsi VISUAL footage yang diinginkan","avoid":"(opsional) yang tidak
    diinginkan","clip":"C5 (HANYA kalau user menyebut klipnya)"}}
    want: konkret + sinonim, mis. "dus/kotak kemasan hitam bertulisan POCO X8, tampak luar, belum dibuka". Kalau user
    hanya bilang shot itu salah ("ini bukan dus, ini aplikasi kamera"), want = apa yang SEHARUSNYA tampil (dari VO
    shot itu + percakapan sebelumnya) dan avoid = yang salah. Klip dipilih SESUDAHNYA oleh AI yang melihat gambar:
    di reply JANGAN sebut nomor klip/nama file pengganti, cukup apa yang dicari.
- {{"op":"shift_shot","ref":"#7","by_sec":2}}   (bagian lain dari klip yang sama; by_sec opsional)
- {{"op":"ban_clip","clip":"C5","scope":"proyek"}}   (klip jangan dipakai lagi; scope "selamanya" HANYA kalau
    user bilang selamanya / di semua video / jangan pernah)
- {{"op":"lock_shot","ref":"#7"}}
- {{"op":"zoom","ref":"#7","value":"in|out|off"}}
- {{"op":"remove_transition","ref":"T2"}}
- {{"op":"add_transition","at":"12.5","kind":"glitch|shape|light_leaks|... (opsional)"}}
- {{"op":"change_transition","ref":"T2","kind":"...","file":"nama file (opsional)"}}
- {{"op":"transition_frequency","value":"jarang|sedang|sering|setiap_cut|lebih_jarang|lebih_sering","max_ratio":0.3}}
- {{"op":"sfx_gain","ref":"all","delta_db":-4}}  (terlalu keras: -4; sedikit: -2; terlalu pelan: +4)
- {{"op":"remove_sfx","ref":"T2"}}
- {{"op":"change_sfx","ref":"S5","kind":"pop|click|whoosh|...","file":"(opsional)"}}
- {{"op":"edit_graphic","row":"S3","type":"(opsional, ganti tipe)","data":{{"text":"TEKS BARU"}}}}
    data per tipe: pop_text/box {{text}}, big_number {{value, unit, label}}, counter {{value, unit, label, format}},
    from_to {{from, to, label}}, spec_card {{title, lines:[maks 2]}}, chapter {{name}}. Angka harus sesuai VO.
    Teks grafis biasanya HURUF BESAR; *kata* = disorot oranye.
- {{"op":"remove_graphic","row":"S3"}}
- {{"op":"add_graphic","row":"S4","type":"pop_text","data":{{"text":"..."}},"trigger_word":"(opsional)"}}
    (tanpa type/data = tampilkan lagi grafis baris itu yang TIDAK TAMPIL)
- {{"op":"move_graphic","row":"S5","trigger_word":"kata di VO baris itu","at":"15.2","by_sec":0.5,"dur":2.5}} (isi salah satu)
- {{"op":"answer","text":"jawaban"}}   (pertanyaan: jawab dari KONTEKS - alasan, kelayakan, MISSING, status grafis,
    nada VO; sebut nomor shot / T# / baris dan tawarkan operasi yang bisa memperbaikinya)
- {{"op":"cannot","reason":"..."}}      (di luar kemampuan: ubah VO, footage baru, grafis di video panjang)
Jenis transisi yang ada: {kinds}.

KONTEKS:
{context}

REQUEST_JSON:{request}
END_REQUEST
Jawab HANYA JSON: {{"reply":"1-2 kalimat bahasa Indonesia untuk user","ops":[...]}}"""


def ask(cfg, st, text, catalog=None, history=()):
    from . import providers
    from .util import extract_json
    kinds = sorted({x["category"] for x in st.get("transitions") or []}) or ["(lihat folder transisi)"]
    hist = [h for h in history if not h.get("cancelled")][-5:]
    ctx = context(st, catalog)
    if hist:
        ctx += "\nPERCAKAPAN SEBELUMNYA (lama -> baru; nomor klip bisa sudah berubah, lihat SHOTS):\n" + "\n".join(
            f"- user: {h['text'][:200]} => {'; '.join(h.get('changes') or [])[:220] or (h.get('problems') or ['-'])[0][:160]}"
            for h in hist)
    prompt = PROMPT.format(context=ctx, kinds=", ".join(kinds),
                           request=json.dumps({"text": text}, ensure_ascii=False))
    prov = providers.make(cfg["ai"]["planner"], cfg["api_keys"])
    data = extract_json(prov.chat("Jawab hanya JSON.", prompt, max_tokens=1500))
    ops = [o for o in (data.get("ops") or []) if isinstance(o, dict) and o.get("op") in OPS]
    return {"reply": str(data.get("reply") or "").strip(), "ops": ops}


def mock_answer(prompt):
    """Mock TASK:REVISE: aturan kata kunci sederhana (untuk tes)."""
    t = json.loads(prompt.split("REQUEST_JSON:", 1)[1].split("\nEND_REQUEST", 1)[0])["text"]
    lo = t.lower()
    ops = []
    ref = r"(#\d+|[st]\d+|c\d+|\d+(?:[.,]\d+)?)"
    for m in re.finditer(r"(?:ganti|tukar) (?:shot|klip)\s+(?:di\s+)?(?:detik\s+)?" + ref
                         + r"(?:\s+(?:jadi|dengan|ke|yang)\s+(.+?))?(?:[.;]|$| dan )", lo):
        ops.append({"op": "replace_shot", "ref": m.group(1).upper(), "want": (m.group(2) or "").strip()})
    for m in re.finditer(r"(?:shot\s+)?" + ref + r" (?:geser|ambil bagian lain)", lo):
        ops.append({"op": "shift_shot", "ref": m.group(1).upper()})
    for m in re.finditer(r"jangan pakai klip (c\d+)( selamanya| di semua video)?", lo):
        ops.append({"op": "ban_clip", "clip": m.group(1).upper(), "scope": "selamanya" if m.group(2) else "proyek"})
    for m in re.finditer(r"kunci shot (#\d+)", lo):
        ops.append({"op": "lock_shot", "ref": m.group(1)})
    for m in re.finditer(r"(?:hapus|buang) transisi (?:di\s+)?(?:detik\s+)?" + ref, lo):
        ops.append({"op": "remove_transition", "ref": m.group(1).upper()})
    for m in re.finditer(r"tambah transisi (?:di\s+)?(?:detik\s+)?(\d+(?:[.,]\d+)?)(?: (\w+))?", lo):
        ops.append({"op": "add_transition", "at": m.group(1), **({"kind": m.group(2)} if m.group(2) else {})})
    for m in re.finditer(r"transisi ([st]\d+) (?:ganti|jadi) (\w+)", lo):
        ops.append({"op": "change_transition", "ref": m.group(1).upper(), "kind": m.group(2)})
    if re.search(r"transisi\w* (?:kebanyakan|terlalu banyak|terlalu sering)", lo):
        ops.append({"op": "transition_frequency", "value": "lebih_jarang"})
    if re.search(r"transisi\w* (?:kurang|terlalu sedikit|tambah(?:in)? lagi)", lo):
        ops.append({"op": "transition_frequency", "value": "lebih_sering"})
    if re.search(r"sfx\w* (?:terlalu |ke)?keras|sfx\w* kekencangan", lo):
        ops.append({"op": "sfx_gain", "ref": "all", "delta_db": -4})
    if re.search(r"sfx\w* (?:terlalu )?pelan", lo):
        ops.append({"op": "sfx_gain", "ref": "all", "delta_db": 4})
    for m in re.finditer(r"hapus sfx (?:di\s+)?" + ref, lo):
        ops.append({"op": "remove_sfx", "ref": m.group(1).upper()})
    for m in re.finditer(r"sfx ([st]\d+) (?:ganti|jadi) (\w+)", lo):
        ops.append({"op": "change_sfx", "ref": m.group(1).upper(), "kind": m.group(2)})
    for m in re.finditer(r"grafis (s\d+) (?:teks(?:nya)? |jadi )\"(.+?)\"", t, re.I):
        ops.append({"op": "edit_graphic", "row": m.group(1).upper(), "data": {"text": m.group(2)}})
    for m in re.finditer(r"angka grafis (s\d+) (?:jadi )?(\d[\d.,]*\d|\d)", lo):
        ops.append({"op": "edit_graphic", "row": m.group(1).upper(), "data": {"value": m.group(2)}})
    for m in re.finditer(r"grafis (s\d+) (?:ganti )?tipe (\w+)", lo):
        ops.append({"op": "edit_graphic", "row": m.group(1).upper(), "type": m.group(2), "data": {}})
    for m in re.finditer(r"(?:hapus|buang) grafis (s\d+)", lo):
        ops.append({"op": "remove_graphic", "row": m.group(1).upper()})
    for m in re.finditer(r"tampilkan grafis (s\d+)", lo):
        ops.append({"op": "add_graphic", "row": m.group(1).upper()})
    for m in re.finditer(r"grafis (s\d+) (?:muncul |geser )?(?:di |ke )?detik (\d+(?:[.,]\d+)?)", lo):
        ops.append({"op": "move_graphic", "row": m.group(1).upper(), "at": m.group(2)})
    for m in re.finditer(r"zoom (in|out|off) (?:di\s+)?(#\d+)", lo):
        ops.append({"op": "zoom", "ref": m.group(2), "value": m.group(1)})
    if not ops and "kenapa" in lo:
        ops.append({"op": "answer", "text": "mock: lihat kolom alasan di laporan."})
    if not ops:
        ops.append({"op": "cannot", "reason": "mock: permintaan tidak dikenali"})
    return json.dumps({"reply": f"mock: {len(ops)} operasi", "ops": ops}, ensure_ascii=False)


# ---------------------------------------------------------------- katalog (index cache)
def catalog(rc, st):
    """Klip lengkap (dengan momen & kelayakan) dari cache index, id sama dengan status; klip baru -> id baru."""
    from .indexer import index_footage
    index = index_footage(rc)
    filter_blocked(rc, index, quiet=True)
    if rc["index"].get("usability", True):
        from .learn import load_usability
        model = load_usability(rc)
        for c in index["clips"].values():
            if c.get("signals"):
                c["_u"] = model.score(c["signals"], c["duration"])
    norm = lambda p: os.path.normcase(os.path.abspath(p))  # noqa: E731
    by_path = {norm(c["path"]): cid for cid, c in st["clips"].items()}
    n = max([int(k[1:]) for k in st["clips"]] + [0])
    out = {}
    for key, c in sorted(index["clips"].items(), key=lambda kv: kv[1].get("label", kv[0]).lower()):
        p = norm(c.get("path") or key)
        cid = by_path.get(p)
        if not cid:
            n += 1
            cid = f"C{n}"
        out[cid] = {"rel": c.get("label") or os.path.basename(key), **c}
    return out


def _tokens(text, extra):
    from . import padanan
    from .planner import STOP
    return {w for w in normalize_words(text or "") if len(w) > 2 and w not in STOP} | padanan.tags(text or "", extra)


def _scored(rc, st, cat, i, want, clip=None, same_clip=False, by_sec=None, exclude=(), at_t=None, idf=None,
            used_pen=0.4):
    """Semua (key, cid, momen, kw) yang muat untuk shot i, urut dari skor tertinggi."""
    from .planner import _matches
    from .shottype import wanted
    from .signals import window_mean
    from .export_xml import resolve_format
    s = st["shots"][i]
    L = s["rec_out"] - s["rec_in"]
    extra = rc.get("padanan") or []
    want_t = _tokens(want, extra)
    want_st = wanted(want or "")
    w, h, _ = resolve_format(rc, list(st["clips"].values()))
    target_o = "v" if h > w else ("h" if w > h else "sq")
    only = str(rc["sequence"].get("orientation_match", "prefer")).lower() == "only"
    used = {x["clip"] for k, x in enumerate(st["shots"]) if k != i}
    res = []
    for cid, c in cat.items():
        if clip and cid != clip:
            continue
        if same_clip and cid != s["clip"]:
            continue
        if not clip and not same_clip and (cid in st["bans"] or cid == s["clip"]):
            continue
        bad = [t for c_, t in exclude if c_ == cid]
        if c.get("duration", 0) < L + 0.1:
            continue
        if only and not clip and not _matches(c.get("orient", "h"), target_o):
            continue
        ctext = f"{c.get('rel', '')} {c.get('summary', '')}"
        for m in c.get("moments") or [{"t": 0.0, "desc": c.get("rel", ""), "thumb": None}]:
            if at_t is not None and abs(m["t"] - at_t) > 0.01:
                continue
            if bad and at_t is None and any(abs(m["t"] - t) < L + 2 for t in bad):
                continue
            if same_clip:
                if by_sec is None and abs(m["t"] - s["src_in"]) < L + 0.5:
                    continue
            u = window_mean(c["_u"], m["t"] - 0.25, 1.0) if c.get("_u") is not None and len(c["_u"]) else 1.0
            if u < 0.25 and not clip:
                continue
            hit = want_t & _tokens(m["desc"] + " " + ctext, extra)
            if idf is None:
                kw = len(hit) / max(1, len(want_t))
            else:                              # kata yang jarang di katalog lebih menentukan
                kw = sum(idf.get(t, 0) for t in hit) / max(1e-6, sum(idf.get(t, 0) for t in want_t))
            sc = kw + (0.5 if c.get("shot_type") in want_st else 0) + 0.3 * u \
                - (used_pen if cid in used else 0) - (0.5 if not _matches(c.get("orient", "h"), target_o) else 0)
            if same_clip and by_sec is not None:
                sc = -abs(m["t"] - (s["src_in"] + by_sec))
            res.append(((round(sc, 4), -int(cid[1:]), -m["t"]), cid, m, kw))
    res.sort(key=lambda x: x[0], reverse=True)
    return res


def _pick(rc, st, cat, i, want, clip=None, same_clip=False, by_sec=None, exclude=(), at_t=None):
    """Pilih (cid, momen, src_in, skor-cocok, kelayakan) untuk shot i. Hasil None kalau tak ada yang muat."""
    lst = _scored(rc, st, cat, i, want, clip, same_clip, by_sec, exclude, at_t)
    if not lst:
        return None
    _, cid, m, kw = lst[0]
    return _finish(rc, st, cat, i, cid, m, kw, same_clip, by_sec)


def _finish(rc, st, cat, i, cid, m, kw, same_clip=False, by_sec=None):
    from .signals import best_window, window_mean
    s = st["shots"][i]
    L = s["rec_out"] - s["rec_in"]
    skip_head = float(rc["index"].get("skip_head", 0.3))
    c = cat[cid]
    if same_clip and by_sec is not None:
        t0 = s["src_in"] + by_sec
        src_in = max(0.0, min(t0, c["duration"] - L - 0.05))
    elif c.get("_u") is not None and len(c["_u"]):
        src_in, _ = best_window(c["_u"], c["duration"], m["t"], L, head=skip_head)
    else:
        src_in = max(0.0, min(m["t"], c["duration"] - L - 0.05))
    u = window_mean(c["_u"], src_in, L) if c.get("_u") is not None and len(c["_u"]) else None
    return cid, m, round(src_in, 3), kw, u


PICK_PROMPT = """TASK:PICK_SHOT
Kamu editor video. User minta shot #{n} diganti. VO shot itu: "{vo}".
Kalimat user: "{text}"
Footage yang dicari: "{want}"{avoid}{rejected}
Ada {k} gambar kandidat, urut 1..{k} (satu frame per kandidat; deskripsi otomatis, bisa salah):
{lines}
LIHAT GAMBARNYA. Pilih SATU yang benar-benar menampilkan footage yang dicari. Kalau tidak ada yang sesuai, pick = 0
(lebih baik jujur daripada memilih yang salah).
Jawab HANYA JSON: {{"pick": nomor, "why": "apa yang terlihat di gambar itu (singkat)", "confidence": 0-1}}"""


_IDF = {}


def _idf(cat, extra):
    """Bobot kata (log N/df) dari semua deskripsi momen di katalog (cache per katalog)."""
    import math
    key = id(cat)
    if key not in _IDF:
        df, n = {}, 0
        for c in cat.values():
            ctext = f"{c.get('rel', '')} {c.get('summary', '')}"
            for m in c.get("moments") or []:
                n += 1
                for t in _tokens(m["desc"] + " " + ctext, extra):
                    df[t] = df.get(t, 0) + 1
        _IDF.clear()
        _IDF[key] = {t: math.log((n + 1) / (d + 0.5)) for t, d in df.items()}
    return _IDF[key]


def _rejected(s):
    """Momen yang sudah ditolak user untuk shot ini: [(klip, detik sumber)]."""
    return [tuple(x) for x in s.get("rejected") or [] if isinstance(x, (list, tuple)) and len(x) == 2]


def _vision_resolve(rc, st, cat, i, o, text):
    """replace_shot tanpa klip -> kode menyaring kandidat, AI vision memilih dengan melihat thumbnail."""
    from . import providers
    from .util import extract_json
    s = st["shots"][i]
    want = str(o.get("want") or "").strip() or s.get("shot") or s.get("text", "")
    rejected = _rejected(s)
    idf = _idf(cat, rc.get("padanan") or [])
    lst = _scored(rc, st, cat, i, want, exclude=rejected, idf=idf, used_pen=0.15)
    # bagian lain klip yang sama juga kandidat (mis. dus baru terlihat di menit berikutnya)
    lst = sorted(lst + _scored(rc, st, cat, i, want, same_clip=True, exclude=rejected, idf=idf, used_pen=0.15),
                 key=lambda x: x[0], reverse=True)
    lst = [x for x in lst if x[2].get("thumb") and os.path.exists(x[2]["thumb"])]
    k_max = int((rc.get("revisi") or {}).get("candidates", 16))
    per_clip = {}
    for x in lst:
        per_clip.setdefault(x[1], []).append(x)
    clips = sorted(per_clip, key=lambda cid: per_clip[cid][0][0], reverse=True)[:8]
    cands = []
    for rnd in range(3):                   # putaran: momen terbaik tiap klip teratas, lalu momen ke-2, ke-3
        for cid in clips:
            got = [c for c in cands if c[0] == cid]
            if len(got) != rnd:
                continue
            for x in per_clip[cid]:
                if all(abs(x[2]["t"] - g[1]["t"]) >= 6 for g in got):
                    cands.append((cid, x[2], x[3], x[0]))
                    break
    cands = [(cid, m, kw) for cid, m, kw, key in sorted(cands, key=lambda c: c[3], reverse=True)[:k_max]]
    base = {"op": "replace_shot", "ref": f"#{i + 1}", "want": want}
    if not cands:
        return base
    rej = [f"{c} detik {t:.1f} ({(cat.get(c) or {}).get('rel', '')})" for c, t in rejected]
    rej.append(f"{s['clip']} detik {s['src_in']:.1f} (yang sekarang dipakai: {s.get('desc', '')[:90]})")
    prompt = PICK_PROMPT.format(
        n=i + 1, vo=s.get("text", "")[:160], text=text[:300], want=want[:200],
        avoid=f"\nJANGAN: \"{o['avoid']}\"" if o.get("avoid") else "",
        rejected=("\nSudah ditolak user untuk shot ini (jangan pilih yang serupa): " + "; ".join(rej)) if rej else "",
        k=len(cands), lines="\n".join(f"{n}. {cid} {cat[cid].get('rel', '')} detik {m['t']:.1f}: {m['desc'][:110]}"
                                      for n, (cid, m, kw) in enumerate(cands, 1)))
    try:
        prov = providers.make(rc["ai"]["planner"], rc["api_keys"])
        log(f"    Memilih footage untuk shot #{i + 1} dari {len(cands)} kandidat (AI melihat gambar)...")
        d = extract_json(prov.chat("Jawab hanya JSON.", prompt, [m["thumb"] for _, m, _ in cands], max_tokens=300))
        n = int(d.get("pick") or 0)
        conf = float(d.get("confidence") if d.get("confidence") is not None else 0.5)
        why = str(d.get("why") or "").strip()
    except Exception as e:
        warn(f"Pilih footage dengan gambar gagal ({e}); pakai kecocokan kata")
        return base
    if n < 1 or n > len(cands) or conf < 0.35:
        return {**base, "_none": why or "tidak ada kandidat yang sesuai"}
    cid, m, kw = cands[n - 1]
    return {**base, "clip": cid, "at_t": m["t"], "why": why, "conf": round(conf, 2), "thumb": m.get("thumb"),
            "_vision": True}


def resolve_picks(rc, st, cat, ops, text):
    """Ganti replace_shot (tanpa klip) dengan pilihan AI yang melihat thumbnail. Hasil ops baru (tetap)."""
    if not (rc.get("revisi") or {}).get("vision", True):
        return ops
    out = []
    for o in ops:
        if o.get("op") != "replace_shot" or o.get("clip") or o.get("_vision") or o.get("_none"):
            out.append(o)
            continue
        try:
            idx = shot_idx(st, o.get("ref"))
        except Exception:
            out.append(o)
            continue
        for i in idx:
            out.append(_vision_resolve(rc, st, cat, i, {**o, "ref": f"#{i + 1}"}, text))
    return out


def _set_shot(st, cat, i, pick, reason):
    cid, m, src_in, kw, u = pick
    s = st["shots"][i]
    c = cat[cid]
    L = s["rec_out"] - s["rec_in"]
    old = s["clip"]
    st["clips"][cid] = _slim(c)
    s.update({"clip": cid, "rel": c.get("rel"), "path": c["path"], "moment": f"{cid}@{m['t']:.1f}",
              "desc": m["desc"], "thumb": m.get("thumb"), "src_in": src_in, "src_out": round(src_in + L, 3),
              "from_ai": False, "usable": None if u is None else round(u, 2), "how": "revisi", "reason": reason})
    s.pop("subject_x", None)
    s.pop("crop_x", None)
    s.pop("crop_offset", None)
    s["_need_subject"] = True
    return old


# ---------------------------------------------------------------- transisi
def _place_transition(rc, st, t, kind=None, file=None, skip=None):
    """Transisi baru di cut terdekat t (±1,5 dtk). Hasil item atau RevisiError."""
    from .transisi import _cuts, load_assets, tcfg, window, FREQ
    T = tcfg(rc)
    assets = load_assets(T["folder"])
    cuts = [c for c, _ in _cuts(st["shots"])]
    if not cuts:
        raise RevisiError("tidak ada titik potong")
    c = min(cuts, key=lambda x: abs(x - t))
    if abs(c - t) > 1.5:
        raise RevisiError(f"tidak ada titik potong di sekitar detik {t:g} (terdekat {c:.2f})")
    others = [x for k, x in enumerate(st.get("transitions") or []) if k != skip]
    if any(abs(x["time"] - c) < 0.02 for x in others):
        raise RevisiError(f"sudah ada transisi di {c:.2f} dtk")
    vo_end = max(s["rec_out"] for s in st["shots"])
    lo = max([x["end"] for x in others if x["time"] < c] + [0.0])
    hi = min([x["start"] for x in others if x["time"] > c] + [vo_end])
    if file:
        pool = [a for v in assets.values() for a in v if file.lower() in (a["name"].lower(), a["rel"].lower())
                or file.lower() in a["rel"].lower()]
        if not pool:
            raise RevisiError(f"file transisi '{file}' tidak ada di folder aset")
        want = None
    else:
        k = (kind or "").strip().lower().replace(" ", "_")
        if k and k not in assets:
            raise RevisiError(f"jenis transisi '{kind}' tidak ada (ada: {', '.join(sorted(assets))})")
        want = [k] if k else [x for x in T["categories"]["default"] if x in assets] or sorted(assets)
        pool = [a for x in want for a in assets[x]]
    freq = str(T.get("frequency") or "sedang")
    gs, gl, ts, tl, _ = FREQ.get(freq, FREQ["sedang"])
    target = float(T["target_sec"] if T["target_sec"] is not None else (ts if st["mode"] == "shorts" else tl))
    used = {}
    for x in others:
        used[x["rel"]] = used.get(x["rel"], 0) + 1
    best = None
    for a in pool:
        pre, post = window(a)
        t0, t1 = c - pre, c + post
        if t0 < lo or t1 > hi:
            continue
        rank = want.index(a["category"]) if want and a["category"] in want else 0
        score = (rank, used.get(a["rel"], 0), round(abs((pre + post) - target), 2), a["rel"])
        if best is None or score < best[0]:
            best = (score, a, t0, t1)
    if best is None:
        raise RevisiError(f"transisi tidak muat di {c:.2f} dtk (terlalu dekat dengan transisi lain)")
    _, a, t0, t1 = best
    row = None
    for s in st["shots"]:
        if abs(s["rec_in"] - c) < 0.02:
            row = s.get("storyboard")
    return {"time": round(c, 3), "row": row, "category": a["category"], "file": a["path"], "rel": a["rel"],
            "start": round(t0, 3), "end": round(t1, 3), "src_in": round(a["in"] / a["fps"], 4), "asset": a,
            "reason": "revisi user", "full": a["full"], "locked": True, "_need_sfx": True}


def _frequency(rc, st, value, max_ratio=None):
    from .transisi import plan, tcfg
    T = tcfg(rc)
    cur = str(T.get("frequency") or "sedang")
    v = str(value or "").strip().lower().replace(" ", "_")
    if v in ("lebih_jarang", "kurangi"):
        v = FREQS[max(0, FREQS.index(cur) - 1)] if cur in FREQS else "jarang"
    elif v in ("lebih_sering", "tambah"):
        v = FREQS[min(len(FREQS) - 1, FREQS.index(cur) + 1)] if cur in FREQS else "sering"
    if v not in FREQS:
        raise RevisiError(f"frekuensi '{value}' tidak dikenal ({', '.join(FREQS)})")
    tc = rc.setdefault("transitions", {})
    tc["frequency"] = v
    if max_ratio is not None:
        tc["max_ratio"] = None if max_ratio in ("", "none", None) else float(max_ratio)
    st["cfg"].setdefault("transitions", {}).update({"frequency": v, "max_ratio": tc.get("max_ratio")})
    sb = None
    if st["mode"] == "shorts" and st.get("sb_path"):
        from .storyboard import load_storyboard
        sb = load_storyboard(st["sb_path"])
    from .export_xml import resolve_format
    w, h, _ = resolve_format(rc, list(st["clips"].values()))
    tr = read_json(os.path.join(st["root"], "transcript.json"), {"words": []})
    keep = [x for x in st.get("transitions") or [] if x.get("locked")]
    new = plan(rc, st["shots"], st["beats"], tr, sb, st.get("graphics"), h > w)
    new = [x for x in new if not any(x["start"] < k["end"] and k["start"] < x["end"] for k in keep)]
    for x in new:
        x["_need_sfx"] = True
    before = len(st.get("transitions") or [])
    st["transitions"] = sorted(keep + new, key=lambda x: x["time"])
    return f"frekuensi transisi {cur} → {v}" + (f" (maks {tc['max_ratio']:.0%} cut)" if tc.get("max_ratio") else "") \
        + f": {before} → {len(st['transitions'])} transisi"


# ---------------------------------------------------------------- grafis
def _gfx_env(rc, st):
    if st["mode"] != "shorts" or st.get("graphics") is None:
        raise RevisiError("grafis hanya ada di mode Shorts (storyboard) dengan opsi Grafis menyala")
    from .export_xml import resolve_format
    w, h, fps = resolve_format(rc, list(st["clips"].values()))
    return w, h, fps


def _row_span(st, row):
    bs = [b for b in st["beats"] if str(b.get("storyboard") or "").upper() == row.upper()]
    if not bs:
        raise RevisiError(f"baris {row} tidak ada")
    return bs[0]["storyboard"], min(b["start"] for b in bs), max(b["end"] for b in bs)


def _words(st):
    from .storyboard import _word_tokens, beat_words
    tr = read_json(os.path.join(st["root"], "transcript.json"), {"words": [], "duration": 0})
    words, vo_end = beat_words(tr)
    toks, owner = _word_tokens(words)
    return words, vo_end, toks, owner


def _tok_range(words, owner, a, b):
    t0 = next((k for k, o in enumerate(owner) if words[o]["s"] >= a - 0.05), len(owner))
    t1 = next((k for k, o in enumerate(owner) if words[o]["s"] >= b - 0.05), len(owner))
    return t0, t1


def _check_vo(st, g):
    from .grafis import check_numbers
    words, _, toks, owner = _words(st)
    t0, t1 = _tok_range(words, owner, g["row_start"], g["row_end"])
    res = check_numbers(g, toks[t0:t1])
    if res is None:
        g.pop("angka_vo", None)
    else:
        g["angka_vo"] = res
    return res


def _gitem(st, row):
    return next((g for g in st["graphics"] if g["row"].upper() == str(row).strip().upper()), None)


def _timing(rc, st, g, fps, vertical, start=None, trigger=None, dur=None):
    """Isi start/dur/frame grafis `g` (tidak menabrak grafis lain yang tampil). RevisiError kalau tidak muat."""
    from .grafis import FROM_TO_LEAD, LEAD_FRAMES, PERSISTENT, RULES, _find_trigger
    R = RULES["short" if vertical else "long"]
    words, vo_end, toks, owner = _words(st)
    if trigger:
        t0, t1 = _tok_range(words, owner, g["row_start"], g["row_end"])
        at = _find_trigger(toks, owner, words, trigger, t0, t1)
        if at is None:
            raise RevisiError(f"kata \"{trigger}\" tidak ditemukan di VO baris {g['row']}")
        g["trigger_word"], g["trigger_at"] = trigger, round(at, 3)
        start = max(0.0, at - (FROM_TO_LEAD if g["type"] == "from_to" else LEAD_FRAMES / fps))
    if start is None:
        start = g["start"] if g.get("start") is not None else g["row_start"]
    if not 0 <= start < vo_end - 0.2:
        raise RevisiError(f"waktu {start:.2f} dtk di luar VO")
    persistent = (not vertical) and g["type"] in PERSISTENT
    if persistent:
        nxt = [x["start"] for x in st["graphics"] if x is not g and x["type"] == "chapter"
               and x.get("status") != "dibatalkan" and x["start"] > start]
        d = ((nxt[0] if nxt else vo_end) if g["type"] == "chapter" else g["row_end"]) - start
    else:
        d = float(dur if dur not in (None, "") else (g.get("dur") or R["default"]))
        d = max(0.5, min(10.0, d))
    snap = lambda x: round(x * fps) / fps    # noqa: E731
    start = snap(start)
    others = [x for x in st["graphics"] if x is not g and x.get("status") != "dibatalkan" and not x.get("persistent")
              and x.get("end") is not None]
    if not persistent:
        hit = [x for x in others if x["start"] < start + d - 1e-6 and start < x["end"] - 1e-6]
        if hit:
            raise RevisiError(f"bertabrakan dengan grafis {hit[0]['row']} ({hit[0]['start']:.2f}-{hit[0]['end']:.2f} dtk)")
    sf = int(round(start * fps))
    ef = min(sf + int(d * fps + 0.5), int(vo_end * fps + 1e-6))
    old = (g.get("start_frame"), g.get("end_frame"))
    g.update(start_frame=sf, end_frame=ef, start=round(sf / fps, 3), end=round(ef / fps, 3),
             dur=round((ef - sf) / fps, 3), persistent=persistent)
    if old[1] is None or (old[1] - old[0]) != (ef - sf):
        g["_rerender"] = True                     # panjang klip berubah -> render ulang
    g["_need_gsfx"] = True
    return g


def _graphic_op(rc, st, o, changes, problems):
    w, h, fps = _gfx_env(rc, st)
    vertical = h > w
    from .grafis import TYPES, validate
    op = o["op"]
    row = str(o.get("row") or "").strip().upper()
    g = _gitem(st, row)
    if op == "remove_graphic":
        if not g or g.get("status") == "dibatalkan":
            raise RevisiError(f"tidak ada grafis yang tampil di baris {row}")
        g["status"], g["note"], g["removed"] = "dibatalkan", "dihapus lewat revisi", True
        g.pop("sfx", None)
        changes.append(f"grafis {row} ({g['type']}) dihapus")
        return
    if op == "edit_graphic":
        if not g:
            raise RevisiError(f"baris {row} belum punya grafis (pakai add_graphic)")
        tp = str(o.get("type") or g["type"]).strip().lower()
        if tp not in TYPES:
            raise RevisiError(f"tipe grafis '{tp}' tidak dikenal")
        data = {**(g.get("data") or {}), **(o.get("data") or {})} if tp == g["type"] else dict(o.get("data") or {})
        if tp != g["type"] and not o.get("data"):
            txt = (g.get("data") or {}).get("text") or " ".join(str(v) for v in (g.get("data") or {}).values()
                                                                if isinstance(v, (str, int, float)))
            data = {"text": txt} if tp in ("pop_text", "box") else data
        if tp == g["type"] and g.get("converted") and tp in ("big_number", "counter") and "text" in data \
                and "text" not in (o.get("data") or {}):
            data.pop("text")                      # teks asli onscreen_text, tidak berlaku lagi setelah diubah
        clean, errs = validate(row, {"type": tp, "data": data})
        if errs:
            raise RevisiError("; ".join(errs))
        old_tp, old = g["type"], dict(g.get("data") or {})
        if tp != g["type"]:
            g["_need_gsfx"] = True                # jenis SFX mengikuti tipe grafis
        g["type"], g["data"] = tp, clean["data"]
        g.pop("data_ref", None)
        g["_rerender"], g["converted"] = True, False
        res = _check_vo(st, g)
        if old_tp != tp:
            diff = f"{old_tp} → {tp} {json.dumps(g['data'], ensure_ascii=False)}"
        else:
            diff = ", ".join(f"{k} \u201c{old.get(k, '')}\u201d → \u201c{v}\u201d" for k, v in g["data"].items()
                             if old.get(k) != v) or "tidak berubah"
        changes.append(f"grafis {row} ({tp}): {diff}"
                       + ("" if g.get("status") != "dibatalkan" else " (grafis ini TIDAK TAMPIL; minta 'tampilkan grafis "
                          + row + "' untuk menampilkannya)"))
        if res and res != "cocok":
            problems.append(f"grafis {row}: angka {res.split(': ', 1)[1]} tidak diucapkan di VO baris ini")
        return
    if op == "add_graphic":
        rid, a, b = _row_span(st, row)
        if g and g.get("status") != "dibatalkan" and not (o.get("type") or o.get("data")):
            raise RevisiError(f"grafis {row} sudah tampil")
        tp = str(o.get("type") or (g or {}).get("type") or "pop_text").strip().lower()
        data = o.get("data") if o.get("data") else (g or {}).get("data")
        clean, errs = validate(row, {"type": tp, "data": data})
        if errs:
            raise RevisiError("; ".join(errs))
        if not g:
            from .grafis import RULES
            g = {"row": rid, "type": tp, "status": "ok", "note": "", "trigger_word": "", "trigger_at": None,
                 "position": RULES["short" if vertical else "long"]["position"], "converted": False,
                 "row_start": round(a, 3), "row_end": round(b, 3), "start": None, "dur": None}
            st["graphics"].append(g)
        was = g.get("status")
        g["type"], g["data"] = tp, clean["data"]
        for k in ("removed", "sfx_removed", "file", "clip", "png", "start_frame", "end_frame", "end"):
            g.pop(k, None)
        try:
            _timing(rc, st, g, fps, vertical, start=_sec(o["at"]) if o.get("at") not in (None, "") else None,
                    trigger=o.get("trigger_word"), dur=o.get("dur"))
        except RevisiError:
            if was is None:
                st["graphics"].remove(g)
            else:
                g["status"] = "dibatalkan"
            raise
        g["status"], g["note"], g["_rerender"] = "ok", "ditambahkan lewat revisi", True
        st["graphics"].sort(key=lambda x: x["start"] if x.get("start") is not None else x["row_start"])
        res = _check_vo(st, g)
        changes.append(f"grafis {row} {tp} tampil {g['start']:.2f}-{g['end']:.2f} dtk: "
                       + json.dumps(g["data"], ensure_ascii=False))
        if res and res != "cocok":
            problems.append(f"grafis {row}: angka {res.split(': ', 1)[1]} tidak diucapkan di VO baris ini")
        return
    if op == "move_graphic":
        if not g or g.get("status") == "dibatalkan":
            raise RevisiError(f"tidak ada grafis yang tampil di baris {row}")
        old = (g["start"], g["end"])
        start = None
        if o.get("at") not in (None, ""):
            start = _sec(o["at"])
        elif o.get("by_sec") not in (None, ""):
            start = g["start"] + float(o["by_sec"])
        saved = {k: g.get(k) for k in ("start", "end", "dur", "start_frame", "end_frame", "trigger_word", "trigger_at")}
        try:
            _timing(rc, st, g, fps, vertical, start=start, trigger=o.get("trigger_word"), dur=o.get("dur"))
        except RevisiError:
            g.update(saved)
            raise
        g["note"] = (g.get("note") + "; " if g.get("note") else "") + "waktu diubah lewat revisi"
        changes.append(f"grafis {row}: {old[0]:.2f}-{old[1]:.2f} → {g['start']:.2f}-{g['end']:.2f} dtk")


# ---------------------------------------------------------------- larangan permanen & belajar
BLOCK = "clip_blocklist.json"
PREFS = "revisi_prefs.json"


def _lib(cfg):
    from .learn import library_dir
    return library_dir(cfg)


def _pkey(path):
    return os.path.normcase(os.path.abspath(path))


def blocklist(cfg):
    return read_json(os.path.join(_lib(cfg), BLOCK), {}) or {}


def block_clip(cfg, path, rel, project=""):
    bl = blocklist(cfg)
    bl[_pkey(path)] = {"path": path, "rel": rel, "project": project,
                       "date": datetime.datetime.now().isoformat(timespec="seconds")}
    write_json(os.path.join(_lib(cfg), BLOCK), bl)
    log(f"    Larangan permanen: {rel}")


def unblock_clip(cfg, key):
    bl = blocklist(cfg)
    hit = bl.pop(key, None) or bl.pop(_pkey(key), None)
    write_json(os.path.join(_lib(cfg), BLOCK), bl)
    return bool(hit)


def filter_blocked(cfg, index, quiet=False):
    """Buang klip di daftar larangan permanen dari index (daftar kosong = tidak ada yang berubah)."""
    bl = blocklist(cfg)
    if not bl:
        return 0
    drop = [k for k, c in index["clips"].items() if _pkey(c.get("path") or k) in bl]
    for k in drop:
        del index["clips"][k]
    if drop and not quiet:
        log(f"    {len(drop)} klip tidak dipakai (daftar larangan permanen): "
            + ", ".join(os.path.basename(k) for k in drop[:5]) + (" ..." if len(drop) > 5 else ""))
    if not index["clips"]:
        raise SystemExit("[X] Semua klip ada di daftar larangan permanen")
    return len(drop)


def learn_from(cfg, before, after, prop):
    """Catat klip yang diganti user sebagai koreksi (learned.json) + preferensi volume SFX / frekuensi transisi."""
    lib = _lib(cfg)
    want = " ".join(str(o.get("want") or "") for o in prop["ops"] if o.get("op") == "replace_shot").strip()
    cors = []
    for a, b in zip(before["shots"], after["shots"]):
        same = a["clip"] == b["clip"] and abs(a["src_in"] - b["src_in"]) < 0.05
        if same or b.get("how") != "revisi" or not a.get("text"):
            continue
        c = after["clips"].get(b["clip"]) or {}
        cors.append({"vo": a["text"][:160], "ai_desc": a.get("desc", "")[:180], "ai_clip": os.path.basename(a["path"]),
                     "editor_desc": ((want + ": ") if want else "") + b.get("desc", "")[:180],
                     "editor_clip": os.path.basename(b["path"]), "orient": c.get("orient", "h"), "source": "revisi"})
    if cors:
        lp = os.path.join(lib, "learned.json")
        L = read_json(lp, {}) or {}
        key = f"revisi:{after['base_name']}"
        old = [c for c in L.setdefault("corrections", {}).get(key, []) if c["vo"] not in {x["vo"] for x in cors}]
        L["corrections"][key] = (old + cors)[-200:]
        write_json(lp, L)
        log(f"    Dipelajari: {len(cors)} koreksi klip (dipakai pemilih shot video panjang)")
    pp = os.path.join(lib, PREFS)
    P = read_json(pp, {}) or {}
    now = datetime.datetime.now().isoformat(timespec="seconds")
    for o in prop["ops"]:
        if o.get("op") == "sfx_gain" and str(o.get("ref", "all")).lower() in ("all", "semua", "*", ""):
            P.setdefault("sfx_gain", []).append({"delta": float(o.get("delta_db") or 0), "project": after["base_name"],
                                                 "time": now})
        if o.get("op") == "transition_frequency":
            v = (after["cfg"].get("transitions") or {}).get("frequency")
            P.setdefault("frequency", []).append({"value": v, "project": after["base_name"], "time": now})
    write_json(pp, P)


def suggestions(cfg):
    """Saran 'jadikan default' dari pola revisi yang berulang (>= 2 kali, arah sama)."""
    P = read_json(os.path.join(_lib(cfg), PREFS), {}) or {}
    out = []
    g = [x["delta"] for x in P.get("sfx_gain", [])][-4:]
    if len(g) >= 2 and (all(d < 0 for d in g) or all(d > 0 for d in g)):
        from . import sfx
        S = sfx.scfg(cfg)
        d = round(sum(g) / len(g))
        out.append({"kind": "sfx_gain", "delta": d,
                    "text": f"Volume SFX kamu {'turunkan' if d < 0 else 'naikkan'} di {len(g)} revisi terakhir "
                            f"(rata-rata {d:+d} dB). Jadikan default? SFX transisi {S['level_db']:g} → {S['level_db'] + d:g} dB, "
                            f"grafis {S['level_db_graphics']:g} → {S['level_db_graphics'] + d:g} dB.",
                    "config": {"sfx": {"level_db": S["level_db"] + d, "level_db_graphics": S["level_db_graphics"] + d}}})
    f = [x["value"] for x in P.get("frequency", [])][-3:]
    cur = (cfg.get("transitions") or {}).get("frequency") or "sedang"
    if len(f) >= 2 and len(set(f[-2:])) == 1 and f[-1] and f[-1] != cur:
        out.append({"kind": "frequency", "value": f[-1],
                    "text": f"Frekuensi transisi kamu ubah ke \u201c{f[-1]}\u201d di {len(f[-2:])} revisi terakhir. "
                            f"Jadikan default (sekarang \u201c{cur}\u201d)?",
                    "config": {"transitions": {"frequency": f[-1]}}})
    return out


def clear_pref(cfg, kind):
    pp = os.path.join(_lib(cfg), PREFS)
    P = read_json(pp, {}) or {}
    P.pop("sfx_gain" if kind == "sfx_gain" else "frequency", None)
    write_json(pp, P)


# ---------------------------------------------------------------- terapkan operasi
def apply(rc, st, ops, cat=None):
    """Terapkan operasi ke `st` (diubah langsung). Hasil (daftar perubahan, daftar masalah, catatan jawaban)."""
    changes, problems, answers = [], [], []
    for o in ops:
        op = o.get("op")
        try:
            if op == "answer":
                answers.append(str(o.get("text") or ""))
            elif op == "cannot":
                problems.append("tidak bisa: " + str(o.get("reason") or ""))
            elif op in ("replace_shot", "shift_shot"):
                if cat is None:
                    cat = catalog(rc, st)
                for i in shot_idx(st, o.get("ref")):
                    s = st["shots"][i]
                    if op == "shift_shot":
                        by = o.get("by_sec")
                        pk = _pick(rc, st, cat, i, "", same_clip=True, by_sec=None if by in (None, "") else float(by))
                        if not pk:
                            raise RevisiError(f"shot #{i + 1}: tidak ada bagian lain klip {s['clip']} yang muat")
                        a = s["src_in"]
                        _set_shot(st, cat, i, pk, "revisi: bagian lain klip yang sama")
                        changes.append(f"shot #{i + 1} ({_tc(s['rec_in'])}): {s['clip']} detik {a:.1f} → {s['src_in']:.1f}")
                        continue
                    if o.get("_none"):
                        raise RevisiError(f"shot #{i + 1}: footage '{o.get('want', '')}' tidak ditemukan di katalog "
                                          f"({o['_none']}). Sebut klipnya (C#) atau jelaskan dengan kata lain")
                    clip = str(o.get("clip") or "").strip().upper() or None
                    if clip and clip not in cat:
                        hit = [k for k, c in cat.items() if clip.lower() in str(c.get("rel", "")).lower()]
                        if not hit:
                            raise RevisiError(f"klip '{o.get('clip')}' tidak ada di katalog")
                        clip = hit[0]
                    want = str(o.get("want") or "").strip()
                    pk = _pick(rc, st, cat, i, want or s.get("shot") or s.get("text", ""), clip=clip,
                               exclude=_rejected(s), at_t=o.get("at_t"))
                    if not pk and o.get("at_t") is not None:
                        pk = _pick(rc, st, cat, i, want, clip=clip)
                    if not pk:
                        raise RevisiError(f"shot #{i + 1}: tidak ada klip lain yang muat ({s['rec_out'] - s['rec_in']:.1f} dtk)")
                    old_in = s["src_in"]
                    old = _set_shot(st, cat, i, pk, "revisi: " + (want or "klip lain"))
                    s.setdefault("rejected", []).append([old, round(old_in, 2)])
                    if o.get("_vision"):
                        note = f" — terlihat: {o['why']}" if o.get("why") else ""
                    else:
                        note = "" if clip or not want or pk[3] > 0 else f" (tidak ada yang cocok dengan '{want}', dipilih yang terdekat)"
                    changes.append(f"shot #{i + 1} ({_tc(s['rec_in'])}): {old} → {s['clip']} {s['rel']} "
                                   f"detik {s['src_in']:.1f}{note}")
            elif op == "ban_clip":
                cid = str(o.get("clip") or "").strip().upper()
                if cat is None:
                    cat = catalog(rc, st)
                if cid not in cat:
                    raise RevisiError(f"klip {cid} tidak ada")
                if cid not in st["bans"]:
                    st["bans"].append(cid)
                hits = [i for i, s in enumerate(st["shots"]) if s["clip"] == cid]
                forever = str(o.get("scope") or "").lower() in ("selamanya", "permanen", "semua", "global")
                if forever:
                    st.setdefault("_perm_bans", []).append({"path": cat[cid]["path"], "rel": cat[cid].get("rel", "")})
                changes.append(f"klip {cid} {cat[cid].get('rel', '')} dilarang"
                               + (" SELAMANYA (juga di video berikutnya)" if forever else " di video ini")
                               + f" ({len(hits)} shot diganti)")
                for i in hits:
                    s = st["shots"][i]
                    pk = _pick(rc, st, cat, i, s.get("shot") or s.get("text", ""), exclude=_rejected(s))
                    if not pk:
                        problems.append(f"shot #{i + 1}: tidak ada pengganti untuk {cid}")
                        continue
                    _set_shot(st, cat, i, pk, f"revisi: {cid} dilarang")
                    changes.append(f"  shot #{i + 1} ({_tc(s['rec_in'])}): {cid} → {s['clip']} {s['rel']}")
            elif op == "lock_shot":
                for i in shot_idx(st, o.get("ref")):
                    k = round(st["shots"][i]["rec_in"], 3)
                    if k not in st["locks"]:
                        st["locks"].append(k)
                    changes.append(f"shot #{i + 1} dikunci")
            elif op == "zoom":
                v = str(o.get("value") or "").lower()
                if v not in ("in", "out", "off"):
                    raise RevisiError("zoom harus in/out/off")
                for i in shot_idx(st, o.get("ref")):
                    s = st["shots"][i]
                    if v == "off":
                        s.pop("zoom", None)
                    else:
                        s["zoom"] = v
                    changes.append(f"shot #{i + 1}: zoom {v}")
            elif op == "remove_transition":
                k = trans_idx(st, o.get("ref"))
                x = st["transitions"].pop(k)
                changes.append(f"transisi T{k + 1} {x['time']:.2f} dtk ({x['category']}) dihapus"
                               + (" beserta SFX-nya" if x.get("sfx") else ""))
            elif op == "add_transition":
                t = _sec(o.get("at"))
                if t is None:
                    raise RevisiError(f"waktu '{o.get('at')}' tidak dikenal")
                x = _place_transition(rc, st, t, o.get("kind"), o.get("file"))
                st.setdefault("transitions", []).append(x)
                st["transitions"].sort(key=lambda x: x["time"])
                changes.append(f"transisi baru {x['time']:.2f} dtk: {x['category']} {os.path.basename(x['file'])}")
            elif op == "change_transition":
                k = trans_idx(st, o.get("ref"))
                old = st["transitions"][k]
                x = _place_transition(rc, st, old["time"], o.get("kind") or (None if o.get("file") else old["category"]),
                                      o.get("file"), skip=k)
                st["transitions"][k] = x
                changes.append(f"transisi T{k + 1} {old['time']:.2f} dtk: {old['category']} "
                               f"{os.path.basename(old['file'])} → {x['category']} {os.path.basename(x['file'])}")
            elif op == "transition_frequency":
                changes.append(_frequency(rc, st, o.get("value"), o.get("max_ratio")))
            elif op in ("edit_graphic", "remove_graphic", "add_graphic", "move_graphic"):
                _graphic_op(rc, st, o, changes, problems)
            elif op == "sfx_gain":
                d = float(o.get("delta_db") or 0)
                its = sfx_items(st, o.get("ref", "all"))
                for x in its:
                    x["sfx"]["gain_db"] = round(max(-30.0, min(6.0, x["sfx"]["gain_db"] + d)), 1)
                    x["sfx"]["reason"] = x["sfx"].get("reason", "") + f"; revisi {d:+.0f} dB"
                changes.append(f"volume SFX {d:+.0f} dB: " + (f"semua ({len(its)})" if len(its) > 1 else _who(its[0])))
            elif op == "remove_sfx":
                for x in sfx_items(st, o.get("ref")):
                    del x["sfx"]
                    x["sfx_removed"] = True
                    changes.append(f"SFX {_who(x)} dihapus")
            elif op == "change_sfx":
                if not (o.get("kind") or o.get("file")):
                    raise RevisiError("change_sfx perlu kind atau file")
                for x in sfx_items(st, o.get("ref")):
                    x["_sfx_want"] = {"kind": o.get("kind"), "file": o.get("file")}
                    changes.append(f"SFX {_who(x)}: {x['sfx']['rel']} → {o.get('file') or 'jenis ' + str(o.get('kind'))}")
            else:
                problems.append(f"operasi '{op}' tidak dikenal")
        except RevisiError as e:
            problems.append(f"{op}: {e}")
    return changes, problems, answers


# ---------------------------------------------------------------- SFX & ekspor ulang
def _sfx_fix(rc, st, tr):
    """SFX untuk transisi baru (+nada VO) dan permintaan ganti SFX."""
    from . import sfx
    S = sfx.scfg(rc)
    fails = []
    trans = st.get("transitions") or []
    need = [x for x in trans if x.pop("_need_sfx", False) and not x.get("sfx_removed")]
    if need and S.get("enabled") and S.get("folder"):
        sfx.assess(rc, tr, need, None)
        sfx.for_transitions(rc, need)
    gneed = [g for g in st.get("graphics") or [] if g.pop("_need_gsfx", False) and g.get("status") != "dibatalkan"
             and not g.get("sfx_removed") and g.get("file")]
    if gneed and S.get("enabled") and S.get("folder"):
        for g in gneed:
            g.pop("sfx", None)
        sfx.assess(rc, tr, None, gneed)
        sfx.for_graphics(rc, gneed)
    for x in trans + list(st.get("graphics") or []):
        w = x.pop("_sfx_want", None)
        if not w or not S.get("folder"):
            continue
        is_t = "time" in x
        c2 = copy.deepcopy(rc)
        c2.setdefault("sfx", {})["tone_folders"] = {k: [] for k in S["tone_folders"]}
        if w.get("kind"):
            k = str(w["kind"]).lower()
            m = {(x["category"] if is_t else x["type"]): [k], "*": [k]}
            c2["sfx"]["transitions" if is_t else "graphics"] = m
            old = x.pop("sfx", None)
            (sfx.for_transitions if is_t else sfx.for_graphics)(c2, [x])
            if not x.get("sfx"):
                warn(f"SFX jenis '{k}' tidak ada / tidak muat untuk {_who(x)} -> SFX lama dipakai")
                fails.append(f"SFX {_who(x)}: jenis '{k}' tidak ada / tidak muat, SFX lama tetap dipakai")
                x["sfx"] = old
        else:
            subs = {d.lower() for d in os.listdir(S["folder"]) if os.path.isdir(os.path.join(S["folder"], d))}
            lib = sfx.load(S["folder"], subs)
            hit = [s for v in lib.values() for s in v if str(w["file"]).lower() in s["rel"].lower()]
            if not hit:
                warn(f"file SFX '{w['file']}' tidak ada -> SFX lama dipakai")
                fails.append(f"SFX {_who(x)}: file '{w['file']}' tidak ada, SFX lama tetap dipakai")
                continue
            s = hit[0]
            key = x["time"] if is_t else x["sfx"]["key"] if x.get("sfx") else x["start"] + sfx.key_offset(x)
            gain = sfx._gain(S["level_db"] if is_t else S["level_db_graphics"], s["peak_db"], x.get("tone"), x.get("energy"))
            x["sfx"] = {"file": s["path"], "rel": s["rel"], "kind": s["kind"], "start": round(key - s["peak"] + s["onset"], 3),
                        "end": round(key - s["peak"] + s["end"], 3), "src_in": s["onset"], "gain_db": gain, "info": s,
                        "reason": "revisi user (file dipilih)", **({} if is_t else {"key": round(key, 3)}),
                        **({"repeat": sfx.repeats(x)} if not is_t and sfx.repeats(x) else {})}
    return fails


def _render_changed(rc, st, w, h, out):
    """Render ulang hanya grafis yang berubah, ke <revN>/graphics/<baris>_<tipe>.mov."""
    todo = [g for g in st.get("graphics") or [] if g.pop("_rerender", False) and g.get("status") != "dibatalkan"]
    if not todo:
        return []
    from .export_xml import resolve_format
    from .media import ffmpeg
    from .motion import Browser, MotionError, find_browser, render_one
    _, _, fps = resolve_format(rc, list(st["clips"].values()))
    gcfg = rc.get("graphics") or {}
    exe = find_browser(gcfg.get("browser") or "")
    fails = []
    if not exe:
        for g in todo:
            for k in ("file", "clip", "png"):
                g.pop(k, None)
        return ["Chrome/Edge tidak ditemukan: grafis yang diubah tidak dirender (hanya marker)"]
    gdir = os.path.join(out, "graphics")
    os.makedirs(gdir, exist_ok=True)
    log("    Render grafis yang berubah:")
    br = None
    for attempt in range(2):                 # Chrome headless kadang gagal start sekali (PC sibuk)
        try:
            br = Browser(exe)
            break
        except Exception as e:
            warn(f"Chrome/Edge gagal dibuka ({e})" + ("; mencoba lagi" if attempt == 0 else ""))
            time.sleep(1.5)
    if br is None:
        for g in todo:
            for k in ("file", "clip", "png"):
                g.pop(k, None)
        return ["Chrome/Edge gagal dibuka: grafis yang diubah tidak dirender (hanya marker), coba revisi lagi"]
    try:
        for g in todo:
            name = f"{g['row']}_{g['type']}"
            mov, png = os.path.join(gdir, name + ".mov"), os.path.join(gdir, name + ".png")
            try:
                render_one(br, g, w, h, fps, mov, png, gcfg, ffmpeg())
            except MotionError as e:
                fails.append(f"grafis {g['row']} gagal dirender: {e}")
                for k in ("file", "clip", "png"):
                    g.pop(k, None)
                continue
            g["clip"], g["file"], g["png"] = name + ".mov", mov, png
            g["_need_gsfx"] = True
            log(f"    {name}.mov  {g['end_frame'] - g['start_frame']} frame")
    finally:
        br.close()
    return fails


def sfx_rows(transitions, graphics):
    rows = []
    for x in transitions or []:
        if x.get("sfx"):
            rows.append({"at": x["time"], "for": f"transisi {x['category']}", "tone": x.get("tone"),
                         "energy": x.get("energy"), **{k: v for k, v in x["sfx"].items() if k != "info"}})
    for g in graphics or []:
        if g.get("sfx"):
            rows.append({"at": g["sfx"]["key"], "for": f"{g['row']} {g['type']}", "tone": g.get("tone"),
                         "energy": g.get("energy"), **{k: v for k, v in g["sfx"].items() if k != "info"}})
    rows.sort(key=lambda r: r["at"])
    return rows


def rebuild(cfg, st, rev, note_lines):
    """Ekspor XML + laporan + status ke <root>/revisi/rev<rev>/. Hasil path XML."""
    import html as _h
    from . import providers
    from .export_xml import export, resolve_format
    from .report import write_report
    rc = _run_cfg(cfg, st)
    out = os.path.join(st["root"], REV_DIR, f"rev{rev}")
    os.makedirs(out, exist_ok=True)
    rc["project"]["output_dir"] = out
    rc["project"]["sequence_name"] = f"{st['base_name']} rev{rev}"
    tr = read_json(os.path.join(st["root"], "transcript.json"), {"words": []})
    w, h, _ = resolve_format(rc, list(st["clips"].values()))
    need = [s for s in st["shots"] if s.pop("_need_subject", False)]
    if need and st["mode"] == "shorts":
        from .subject import subject_positions
        subject_positions(rc, need, st["clips"], w, h)
    note_lines = list(note_lines) + [f"⚠ {f}" for f in _render_changed(rc, st, w, h, out)]
    note_lines += [f"⚠ {f}" for f in _sfx_fix(rc, st, tr)]
    gfx = [g for g in st.get("graphics") or [] if g.get("status") != "dibatalkan" and g.get("file")]
    zooms = {i: s["zoom"] for i, s in enumerate(st["shots"]) if s.get("zoom")}
    trans = st.get("transitions") or None
    xml = export(rc, st["shots"], st["clips"], tr, st["beats"], st["extra"], graphics=gfx or None,
                 transitions=trans, zooms=zooms,
                 captions=[c for c in st.get("captions") or [] if c.get("file")] or None)
    rows = sfx_rows(trans, st.get("graphics"))
    write_json(os.path.join(out, "plan.json"), {"rev": rev, "shots": st["shots"], "clips": st["clips"]})
    if trans is not None or st.get("transitions") is not None:
        write_json(os.path.join(out, "transitions_plan.json"),
                   [{k: ({kk: vv for kk, vv in v.items() if kk != "info"} if k == "sfx" else v)
                     for k, v in x.items() if k != "asset"} for x in trans or []])
    if rows or st.get("sfx_rows") is not None:
        write_json(os.path.join(out, "sfx_plan.json"), rows)
    lines, total = providers.USAGE.report(rc["prices"])
    note = (f"<b>Revisi rev{rev}</b> (dari rev{st['rev']})<ul>"
            + "".join(f"<li>{_h.escape(x)}</li>" for x in note_lines) + "</ul>")
    shorts = st["mode"] == "shorts"
    write_report(rc, st["shots"], lines, total, xml, st["extra"] if shorts else None, st["beats"] if shorts else None,
                 graphics=st.get("graphics") if shorts and st.get("graphics") is not None else None,
                 transitions=trans if st.get("transitions") is not None else None,
                 sfx=rows if (rows or st.get("sfx_rows") is not None) else None, note=note,
                 captions=st.get("captions"))
    save_state(rc, st["mode"], st.get("sb_path"), st["shots"], st["clips"], st["extra"], st["beats"],
               st.get("graphics"), st.get("transitions"), rows, xml, rev=rev, root=st["root"], locks=st["locks"],
               bans=st["bans"], base_name=st["base_name"], captions=st.get("captions"))
    return xml


# ---------------------------------------------------------------- alur
def _chat_path(root):
    return os.path.join(root, REV_DIR, "chat.json")


def _log_chat(root, entry):
    p = _chat_path(root)
    hist = read_json(p, []) or []
    hist.append(entry)
    write_json(p, hist)


def propose(cfg, root, text):
    """Kalimat -> usulan (belum diterapkan): {base, text, reply, ops, changes, problems, answers}."""
    st = load_state(root)
    rc = _run_cfg(cfg, st)
    cat = catalog(rc, st)
    res = ask(rc, st, text, cat, history=read_json(_chat_path(root), []) or [])
    res["ops"] = resolve_picks(rc, st, cat, res["ops"], text)
    preview = copy.deepcopy(st)
    changes, problems, answers = apply(rc, preview, res["ops"], cat)
    return {"base": st["rev"], "text": text, "reply": res["reply"], "ops": res["ops"], "changes": changes,
            "problems": problems, "answers": answers}


def commit(cfg, root, prop):
    """Terapkan usulan ke versi terbaru -> versi baru. Hasil {rev, xml, changes, problems}."""
    st = load_state(root)
    if st["rev"] != prop["base"]:
        raise RevisiError(f"usulan dibuat untuk rev{prop['base']}, versi terbaru sekarang rev{st['rev']}: "
                          "kirim ulang permintaannya")
    rc = _run_cfg(cfg, st)
    before = copy.deepcopy(st)
    changes, problems, answers = apply(rc, st, prop["ops"])
    if not changes:
        raise RevisiError("tidak ada perubahan untuk diterapkan")
    for b in st.pop("_perm_bans", []):
        block_clip(cfg, b["path"], b["rel"], st["base_name"])
    if (cfg.get("revisi") or {}).get("learn"):
        learn_from(cfg, before, st, prop)
    rev = max([1] + list(_rev_dirs(root))) + 1
    log(f"\n[Revisi] rev{st['rev']} -> rev{rev}")
    xml = rebuild(cfg, st, rev, [f"“{prop['text']}”"] + changes + [f"⚠ {p}" for p in problems])
    _log_chat(root, {"time": datetime.datetime.now().isoformat(timespec="seconds"), "text": prop["text"],
                     "reply": prop["reply"], "ops": prop["ops"], "changes": changes, "problems": problems,
                     "base": prop["base"], "rev": rev, "xml": xml})
    return {"rev": rev, "xml": xml, "changes": changes, "problems": problems}


def revert(cfg, root, rev):
    """Versi baru yang isinya sama dengan rev lama (rev lama & yang sesudahnya tetap ada)."""
    st = load_state(root, rev)
    latest = load_state(root)
    new = max([1] + list(_rev_dirs(root))) + 1
    log(f"\n[Revisi] kembali ke rev{rev} -> rev{new}")
    for k in ("_need_subject", "_need_sfx", "_sfx_want", "_rerender", "_need_gsfx"):
        for x in st["shots"] + (st.get("transitions") or []) + (st.get("graphics") or []):
            x.pop(k, None)
    xml = rebuild(cfg, st, new, [f"kembali ke isi rev{rev} (versi terakhir sebelumnya rev{latest['rev']})"])
    pend = os.path.join(root, REV_DIR, "pending.json")
    if os.path.exists(pend):
        os.remove(pend)
    _log_chat(root, {"time": datetime.datetime.now().isoformat(timespec="seconds"), "text": f"kembali ke rev{rev}",
                     "reply": "", "ops": [], "changes": [f"isi rev{rev} dipakai lagi"], "problems": [],
                     "base": latest["rev"], "rev": new, "xml": xml})
    return {"rev": new, "xml": xml}


def cancel(root):
    p = os.path.join(root, REV_DIR, "pending.json")
    prop = read_json(p)
    if prop:
        os.remove(p)
        _log_chat(root, {"time": datetime.datetime.now().isoformat(timespec="seconds"), "text": prop["text"],
                         "reply": prop.get("reply", ""), "ops": prop.get("ops", []), "changes": prop.get("changes", []),
                         "problems": prop.get("problems", []), "answers": prop.get("answers", []),
                         "base": prop.get("base"), "rev": None, "cancelled": True})
    return bool(prop)


def info(root, url=None, cfg=None):
    """Ringkasan untuk panel Revisi di aplikasi. url(path) -> URL thumbnail. cfg -> larangan permanen & saran."""
    url = url or (lambda p: p)
    st = load_state(root)
    revs = _rev_dirs(root)
    hist = read_json(_chat_path(root), []) or []
    made = {h["rev"]: h["text"] for h in hist if h.get("rev")}
    versions = [{"rev": 1, "xml": (read_json(os.path.join(root, STATE)) or {}).get("xml"),
                 "report": os.path.join(root, "laporan.html"), "note": "hasil awal"}]
    for n in sorted(revs):
        s = read_json(os.path.join(revs[n], STATE)) or {}
        versions.append({"rev": n, "xml": s.get("xml"), "report": os.path.join(revs[n], "laporan.html"),
                         "note": made.get(n, "")})
    def pics(h):
        if not h:
            return h
        h = dict(h)
        h["pics"] = [{"label": f"{o['ref']} → {o['clip']}", "url": url(o["thumb"])}
                     for o in h.get("ops") or [] if o.get("thumb") and os.path.exists(o["thumb"])]
        return h
    hist = [pics(h) for h in hist]
    locks = set(st.get("locks") or [])
    shots = [{"n": i + 1, "rec_in": s["rec_in"], "rec_out": s["rec_out"], "row": s.get("storyboard"),
              "clip": s["clip"], "rel": s.get("rel"), "desc": s.get("desc", ""), "text": s.get("text", ""),
              "thumb": url(s["thumb"]) if s.get("thumb") else None, "zoom": s.get("zoom"),
              "revised": s.get("how") == "revisi", "locked": round(s["rec_in"], 3) in locks}
             for i, s in enumerate(st["shots"])]
    trans = [{"id": f"T{i + 1}", "time": x["time"], "row": x.get("row"), "category": x["category"],
              "file": os.path.basename(x["file"]), "sfx": (x.get("sfx") or {}).get("rel")}
             for i, x in enumerate(st.get("transitions") or [])]
    gr = [{"row": g["row"], "type": g["type"], "start": g["start"] if g.get("start") is not None else g["row_start"],
           "on": g.get("status") != "dibatalkan", "note": g.get("note", ""), "sfx": (g.get("sfx") or {}).get("rel"),
           "text": " ".join(str(v) for k, v in (g.get("data") or {}).items()
                            if k in ("value", "unit", "text", "label", "name", "from", "to", "title"))[:60]}
          for g in st.get("graphics") or []]
    return {"available": True, "rev": st["rev"], "mode": st["mode"], "name": st["base_name"], "root": root,
            "duration": max((s["rec_out"] for s in st["shots"]), default=0), "versions": versions,
            "shots": shots, "transitions": trans, "graphics": gr, "bans": st.get("bans") or [],
            "chat": hist[-60:], "pending": pics(read_json(os.path.join(root, REV_DIR, "pending.json"))),
            "perm_bans": [{"key": k, **v} for k, v in sorted(blocklist(cfg).items(), key=lambda kv: kv[1]["date"])]
            if cfg else [], "learn": bool((cfg or {}).get("revisi", {}).get("learn")),
            "suggestions": suggestions(cfg) if cfg and (cfg.get("revisi") or {}).get("learn") else []}


def cli(cfg, text, apply_now=False, apply_pending=False, revert_to=None):
    root = cfg["project"]["output_dir"]
    pend_path = os.path.join(root, REV_DIR, "pending.json")
    try:
        if revert_to:
            res = revert(cfg, root, int(revert_to))
            from .preview import auto_after
            pv = auto_after(cfg, root, res["rev"])
            log(f"\nREVISI rev{res['rev']} SELESAI")
            log(f"  XML     : {res['xml']}")
            log(f"  Laporan : {os.path.join(os.path.dirname(res['xml']), 'laporan.html')}")
            if pv:
                log(f"  Preview : {pv}")
            return res
        if apply_pending:
            prop = read_json(pend_path)
            if not prop:
                raise RevisiError("tidak ada revisi yang menunggu (jalankan --revise \"...\" dulu)")
        else:
            log(f"\n[Revisi] “{text}”")
            prop = propose(cfg, root, text)
            if prop["reply"]:
                log(f"    AI: {prop['reply']}")
            for a in prop["answers"]:
                log(f"    Jawaban: {a}")
            if prop["changes"]:
                log(f"    Perubahan (dari rev{prop['base']}):")
                for c in prop["changes"]:
                    log(f"      - {c}")
            for p in prop["problems"]:
                warn(p)
            if not prop["changes"]:
                _log_chat(root, {"time": datetime.datetime.now().isoformat(timespec="seconds"), "text": text,
                                 "reply": prop["reply"], "ops": prop["ops"], "changes": [], "problems": prop["problems"],
                                 "answers": prop["answers"], "base": prop["base"], "rev": None})
                log("    Tidak ada perubahan.")
                return None
            write_json(pend_path, prop)
            if not apply_now:
                log("    Belum diterapkan. Terapkan: --revise-apply   (atau ulangi dengan --yes)")
                return prop
        res = commit(cfg, root, prop)
        if os.path.exists(pend_path):
            os.remove(pend_path)
        from .preview import auto_after
        pv = auto_after(cfg, root, res["rev"])
        log(f"\nREVISI rev{res['rev']} SELESAI")
        log(f"  XML     : {res['xml']}")
        log(f"  Laporan : {os.path.join(os.path.dirname(res['xml']), 'laporan.html')}")
        if pv:
            log(f"  Preview : {pv}")
        return res
    except RevisiError as e:
        raise SystemExit(f"[X] Revisi: {e}")

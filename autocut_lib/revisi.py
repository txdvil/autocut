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
  ban_clip {clip}                      klip jangan dipakai lagi (shot yang memakainya diganti)
  lock_shot {ref}                      kunci shot
  zoom {ref, value: in|out|off}
  remove_transition {ref} / add_transition {at, kind?, file?} / change_transition {ref, kind?, file?}
  transition_frequency {value: jarang|sedang|sering|setiap_cut|lebih_jarang|lebih_sering, max_ratio?}
  sfx_gain {ref|"all", delta_db} / remove_sfx {ref} / change_sfx {ref, kind?, file?}
  answer {text} / cannot {reason}
"""
import copy
import datetime
import json
import os
import re

from . import __version__
from .util import log, normalize_words, read_json, warn, write_json

STATE = "autocut_state.json"
REV_DIR = "revisi"
FREQS = ["jarang", "sedang", "sering", "setiap_cut"]
OPS = {"replace_shot", "shift_shot", "ban_clip", "lock_shot", "zoom", "remove_transition", "add_transition",
       "change_transition", "transition_frequency", "sfx_gain", "remove_sfx", "change_sfx", "answer", "cannot"}


class RevisiError(RuntimeError):
    pass


# ---------------------------------------------------------------- status
def _slim(c):
    return {k: v for k, v in c.items() if k not in ("moments", "signals", "_u")}


def save_state(cfg, mode, sb_path, shots, clipmap, extra, beats, graphics, transitions, sfx_rows, xml_path,
               rev=1, root=None, locks=None, bans=None, base_name=None):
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
             "xml": xml_path, "locks": locks or [], "bans": bans or []}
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
    for k in ("api_keys", "ai", "prices"):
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
        L.append(f"#{i} {_tc(s['rec_in'])}-{_tc(s['rec_out'])} {s.get('storyboard') or '-'} {s['clip']}"
                 f"{' zoom-' + s['zoom'] if s.get('zoom') else ''} | {s.get('desc', '')[:90]} | {s.get('text', '')[:70]}")
    tr = st.get("transitions") or []
    L.append("TRANSISI:" + ("" if tr else " (tidak ada)"))
    for i, x in enumerate(tr, 1):
        sx = x.get("sfx")
        L.append(f"T{i} {x['time']:.2f} dtk {x.get('row') or ''} {x['category']} {os.path.basename(x['file'])}"
                 + (f" | SFX {sx['rel']} {sx['gain_db']:+.1f} dB" if sx else ""))
    gr = [g for g in st.get("graphics") or [] if g.get("status") != "dibatalkan"]
    if gr:
        L.append("GRAFIS:")
        for g in gr:
            sx = g.get("sfx")
            L.append(f"{g['row']} {g['type']} {g['start']:.2f}-{g['start'] + g['dur']:.2f} dtk"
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
- {{"op":"replace_shot","ref":"#7","want":"deskripsi footage yang diinginkan","clip":"C5 (opsional, kalau user menyebut klip)"}}
- {{"op":"shift_shot","ref":"#7","by_sec":2}}   (bagian lain dari klip yang sama; by_sec opsional)
- {{"op":"ban_clip","clip":"C5"}}               (klip jangan dipakai lagi)
- {{"op":"lock_shot","ref":"#7"}}
- {{"op":"zoom","ref":"#7","value":"in|out|off"}}
- {{"op":"remove_transition","ref":"T2"}}
- {{"op":"add_transition","at":"12.5","kind":"glitch|shape|light_leaks|... (opsional)"}}
- {{"op":"change_transition","ref":"T2","kind":"...","file":"nama file (opsional)"}}
- {{"op":"transition_frequency","value":"jarang|sedang|sering|setiap_cut|lebih_jarang|lebih_sering","max_ratio":0.3}}
- {{"op":"sfx_gain","ref":"all","delta_db":-4}}  (terlalu keras: -4; sedikit: -2; terlalu pelan: +4)
- {{"op":"remove_sfx","ref":"T2"}}
- {{"op":"change_sfx","ref":"S5","kind":"pop|click|whoosh|...","file":"(opsional)"}}
- {{"op":"answer","text":"jawaban"}}   (pertanyaan: jawab dari KONTEKS, mis. alasan pilihan)
- {{"op":"cannot","reason":"..."}}      (di luar kemampuan: ubah VO, footage baru, grafis/teks layar - menyusul)
Jenis transisi yang ada: {kinds}.

KONTEKS:
{context}

REQUEST_JSON:{request}
END_REQUEST
Jawab HANYA JSON: {{"reply":"1-2 kalimat bahasa Indonesia untuk user","ops":[...]}}"""


def ask(cfg, st, text, catalog=None):
    from . import providers
    from .util import extract_json
    kinds = sorted({x["category"] for x in st.get("transitions") or []}) or ["(lihat folder transisi)"]
    prompt = PROMPT.format(context=context(st, catalog), kinds=", ".join(kinds),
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
    for m in re.finditer(r"jangan pakai klip (c\d+)", lo):
        ops.append({"op": "ban_clip", "clip": m.group(1).upper()})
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


def _pick(rc, st, cat, i, want, clip=None, same_clip=False, by_sec=None):
    """Pilih (cid, momen, src_in, skor-cocok) untuk shot i. Hasil None kalau tak ada yang muat."""
    from .planner import _matches
    from .shottype import wanted
    from .signals import best_window, window_mean
    from .export_xml import resolve_format
    s = st["shots"][i]
    L = s["rec_out"] - s["rec_in"]
    extra = rc.get("padanan") or []
    want_t = _tokens(want, extra)
    want_st = wanted(want or "")
    w, h, _ = resolve_format(rc, list(st["clips"].values()))
    target_o = "v" if h > w else ("h" if w > h else "sq")
    only = str(rc["sequence"].get("orientation_match", "prefer")).lower() == "only"
    skip_head = float(rc["index"].get("skip_head", 0.3))
    used = {x["clip"] for k, x in enumerate(st["shots"]) if k != i}
    best = None
    for cid, c in cat.items():
        if clip and cid != clip:
            continue
        if same_clip and cid != s["clip"]:
            continue
        if not clip and not same_clip and (cid in st["bans"] or cid == s["clip"]):
            continue
        if c.get("duration", 0) < L + 0.1:
            continue
        if only and not clip and not _matches(c.get("orient", "h"), target_o):
            continue
        ctext = f"{c.get('rel', '')} {c.get('summary', '')}"
        for m in c.get("moments") or [{"t": 0.0, "desc": c.get("rel", ""), "thumb": None}]:
            if same_clip:
                if by_sec is None and abs(m["t"] - s["src_in"]) < L + 0.5:
                    continue
            u = window_mean(c["_u"], m["t"] - 0.25, 1.0) if c.get("_u") is not None and len(c["_u"]) else 1.0
            if u < 0.25 and not clip:
                continue
            kw = len(want_t & _tokens(m["desc"] + " " + ctext, extra)) / max(1, len(want_t))
            sc = kw + (0.5 if c.get("shot_type") in want_st else 0) + 0.3 * u \
                - (0.4 if cid in used else 0) - (0.5 if not _matches(c.get("orient", "h"), target_o) else 0)
            if same_clip and by_sec is not None:
                sc = -abs(m["t"] - (s["src_in"] + by_sec))
            key = (round(sc, 4), -int(cid[1:]), -m["t"])
            if best is None or key > best[0]:
                best = (key, cid, m, kw)
    if best is None:
        return None
    _, cid, m, kw = best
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
                    clip = str(o.get("clip") or "").strip().upper() or None
                    if clip and clip not in cat:
                        hit = [k for k, c in cat.items() if clip.lower() in str(c.get("rel", "")).lower()]
                        if not hit:
                            raise RevisiError(f"klip '{o.get('clip')}' tidak ada di katalog")
                        clip = hit[0]
                    want = str(o.get("want") or "").strip()
                    pk = _pick(rc, st, cat, i, want or s.get("shot") or s.get("text", ""), clip=clip)
                    if not pk:
                        raise RevisiError(f"shot #{i + 1}: tidak ada klip lain yang muat ({s['rec_out'] - s['rec_in']:.1f} dtk)")
                    old = _set_shot(st, cat, i, pk, "revisi: " + (want or "klip lain"))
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
                changes.append(f"klip {cid} {cat[cid].get('rel', '')} dilarang ({len(hits)} shot diganti)")
                for i in hits:
                    s = st["shots"][i]
                    pk = _pick(rc, st, cat, i, s.get("shot") or s.get("text", ""))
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
            key = x["time"] if is_t else x["sfx"]["key"] if x.get("sfx") else x["start"] + sfx.KEY.get(x["type"], 0.1)
            gain = sfx._gain(S["level_db"] if is_t else S["level_db_graphics"], s["peak_db"], x.get("tone"), x.get("energy"))
            x["sfx"] = {"file": s["path"], "rel": s["rel"], "kind": s["kind"], "start": round(key - s["peak"] + s["onset"], 3),
                        "end": round(key - s["peak"] + s["end"], 3), "src_in": s["onset"], "gain_db": gain, "info": s,
                        "reason": "revisi user (file dipilih)", **({} if is_t else {"key": round(key, 3)})}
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
    note_lines = list(note_lines) + [f"⚠ {f}" for f in _sfx_fix(rc, st, tr)]
    gfx = [g for g in st.get("graphics") or [] if g.get("status") != "dibatalkan" and g.get("file")]
    zooms = {i: s["zoom"] for i, s in enumerate(st["shots"]) if s.get("zoom")}
    trans = st.get("transitions") or None
    xml = export(rc, st["shots"], st["clips"], tr, st["beats"], st["extra"], graphics=gfx or None,
                 transitions=trans, zooms=zooms)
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
                 sfx=rows if (rows or st.get("sfx_rows") is not None) else None, note=note)
    save_state(rc, st["mode"], st.get("sb_path"), st["shots"], st["clips"], st["extra"], st["beats"],
               st.get("graphics"), st.get("transitions"), rows, xml, rev=rev, root=st["root"], locks=st["locks"],
               bans=st["bans"], base_name=st["base_name"])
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
    res = ask(rc, st, text, cat)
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
    changes, problems, answers = apply(rc, st, prop["ops"])
    if not changes:
        raise RevisiError("tidak ada perubahan untuk diterapkan")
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
    for k in ("_need_subject", "_need_sfx", "_sfx_want"):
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


def info(root, url=None):
    """Ringkasan untuk panel Revisi di aplikasi. url(path) -> URL thumbnail."""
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
    locks = set(st.get("locks") or [])
    shots = [{"n": i + 1, "rec_in": s["rec_in"], "rec_out": s["rec_out"], "row": s.get("storyboard"),
              "clip": s["clip"], "rel": s.get("rel"), "desc": s.get("desc", ""), "text": s.get("text", ""),
              "thumb": url(s["thumb"]) if s.get("thumb") else None, "zoom": s.get("zoom"),
              "revised": s.get("how") == "revisi", "locked": round(s["rec_in"], 3) in locks}
             for i, s in enumerate(st["shots"])]
    trans = [{"id": f"T{i + 1}", "time": x["time"], "row": x.get("row"), "category": x["category"],
              "file": os.path.basename(x["file"]), "sfx": (x.get("sfx") or {}).get("rel")}
             for i, x in enumerate(st.get("transitions") or [])]
    gr = [{"row": g["row"], "type": g["type"], "start": g["start"], "sfx": (g.get("sfx") or {}).get("rel")}
          for g in st.get("graphics") or [] if g.get("status") != "dibatalkan"]
    return {"available": True, "rev": st["rev"], "mode": st["mode"], "name": st["base_name"], "root": root,
            "duration": max((s["rec_out"] for s in st["shots"]), default=0), "versions": versions,
            "shots": shots, "transitions": trans, "graphics": gr, "bans": st.get("bans") or [],
            "chat": hist[-60:], "pending": read_json(os.path.join(root, REV_DIR, "pending.json"))}


def cli(cfg, text, apply_now=False, apply_pending=False, revert_to=None):
    root = cfg["project"]["output_dir"]
    pend_path = os.path.join(root, REV_DIR, "pending.json")
    try:
        if revert_to:
            res = revert(cfg, root, int(revert_to))
            log(f"\nREVISI rev{res['rev']} SELESAI")
            log(f"  XML     : {res['xml']}")
            log(f"  Laporan : {os.path.join(os.path.dirname(res['xml']), 'laporan.html')}")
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
        log(f"\nREVISI rev{res['rev']} SELESAI")
        log(f"  XML     : {res['xml']}")
        log(f"  Laporan : {os.path.join(os.path.dirname(res['xml']), 'laporan.html')}")
        return res
    except RevisiError as e:
        raise SystemExit(f"[X] Revisi: {e}")

"""Belajar gaya editing dari video final yang sudah pernah diedit (YouTube atau file lokal).

Untuk tiap video:
  1. download 480p + subtitle otomatis YouTube (yt-dlp)
  2. deteksi titik cut -> daftar shot
  3. transkrip: subtitle otomatis YouTube (cepat), atau Whisper kalau tidak ada
  4. AI vision mendeskripsikan 1 frame per shot (gaya deskripsi sama dengan indeks footage)
  5. pasangkan: kata yang diucapkan selama shot  <->  visual shot itu
Lalu AI merangkum "profil gaya editing" dari semua pasangan.

Disimpan di style_library/: learned.json (contoh), style.json (profil + statistik tempo).
"""
import collections
import json
import os
import random
import shutil
import statistics
import subprocess
import sys

from . import providers
from .indexer import caption_frames, orientation
from .media import detect_cuts, extract_frame, ffmpeg, probe
from .util import extract_json, log, normalize_words, read_json, warn, write_json

VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".m4v"}
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def library_dir(cfg):
    d = cfg.get("style", {}).get("library_dir") or os.path.join(HERE, "style_library")
    os.makedirs(d, exist_ok=True)
    return d


def load_style(cfg):
    lib = library_dir(cfg)
    return read_json(os.path.join(lib, "style.json")), read_json(os.path.join(lib, "learned.json"))


# ------------------------------------------------------------------ YouTube
def _yt_dlp():
    try:
        import yt_dlp  # noqa
        return yt_dlp
    except ImportError:
        log("    Menginstall yt-dlp...")
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "yt-dlp"], check=False)
        import yt_dlp  # noqa
        return yt_dlp


_COOKIES = {}


def _ydl_opts(extra):
    o = dict(extra)
    if _COOKIES.get("browser"):
        o["cookiesfrombrowser"] = (_COOKIES["browser"],)
    return o


def _list_youtube(urls, max_per_url):
    yt_dlp = _yt_dlp()
    out = []
    for url in urls:
        url = url.strip()
        if not url:
            continue
        tabs = [url]
        base = url.rstrip("/")
        is_channel = any(k in base for k in ("/@", "/c/", "/channel/", "/user/")) or \
            (base.count("/") == 3 and "watch" not in base and "shorts/" not in base and "youtu.be" not in base)
        if is_channel and not base.endswith(("/videos", "/shorts")):
            tabs = [base + "/videos", base + "/shorts"]
        for tab in tabs:
            try:
                with yt_dlp.YoutubeDL(_ydl_opts({"extract_flat": "in_playlist", "quiet": True, "no_warnings": True,
                                                 "playlistend": max_per_url})) as ydl:
                    info = ydl.extract_info(tab, download=False)
            except Exception as e:
                warn(f"Tidak bisa membaca {tab}: {str(e)[:200]}")
                continue
            entries = info.get("entries") if info.get("_type") == "playlist" else [info]
            n = 0
            for e in entries or []:
                if not e or not e.get("id"):
                    continue
                vurl = e.get("url") or f"https://www.youtube.com/watch?v={e['id']}"
                if not vurl.startswith("http"):
                    vurl = f"https://www.youtube.com/watch?v={e['id']}"
                out.append({"id": e["id"], "url": vurl, "title": e.get("title", "")})
                n += 1
                if n >= max_per_url:
                    break
            log(f"    {tab}: {n} video")
    seen, uniq = set(), []
    for v in out:
        if v["id"] not in seen:
            seen.add(v["id"])
            uniq.append(v)
    return uniq


_SUBS = {"blocked": False}


def _download(v, vid_dir):
    """Download video 480p, lalu (terpisah) coba subtitle otomatis. Gagal subtitle != gagal video."""
    yt_dlp = _yt_dlp()

    def found():
        for f in os.listdir(vid_dir):
            if f.startswith(v["id"] + ".") and os.path.splitext(f)[1] in VIDEO_EXT:
                return os.path.join(vid_dir, f)
        return None

    path = found()
    if not path:
        opts = {"format": "bv*[height<=480][ext=mp4]+ba[ext=m4a]/bv*[height<=480]+ba/b[height<=480]/b",
                "merge_output_format": "mp4", "outtmpl": os.path.join(vid_dir, "%(id)s.%(ext)s"),
                "quiet": True, "no_warnings": True, "noprogress": True,
                "ffmpeg_location": os.path.dirname(ffmpeg()), "retries": 5, "sleep_interval": 2,
                "max_sleep_interval": 5}
        with yt_dlp.YoutubeDL(_ydl_opts(opts)) as ydl:
            ydl.download([v["url"]])
        path = found()
        if not path:
            raise RuntimeError("file video tidak ditemukan setelah download")
    if not _SUBS["blocked"]:
        sopts = {"skip_download": True, "writeautomaticsub": True, "writesubtitles": True,
                 "subtitleslangs": ["id", "id-orig"], "subtitlesformat": "json3",
                 "outtmpl": os.path.join(vid_dir, "%(id)s.%(ext)s"), "quiet": True, "no_warnings": True,
                 "noprogress": True, "sleep_interval_subtitles": 3, "ignoreerrors": True, "logger": _QuietLog()}
        try:
            with yt_dlp.YoutubeDL(_ydl_opts(sopts)) as ydl:
                ydl.download([v["url"]])
        except Exception as e:
            if "429" in str(e):
                _SUBS["blocked"] = True
        if _QuietLog.saw_429:
            _SUBS["blocked"] = True
            log("      [i] YouTube membatasi download subtitle - video berikutnya ditranskrip dengan Whisper")
    return path


class _QuietLog:
    saw_429 = False

    def debug(self, m):
        pass

    def info(self, m):
        pass

    def warning(self, m):
        if "429" in str(m):
            _QuietLog.saw_429 = True

    def error(self, m):
        if "429" in str(m):
            _QuietLog.saw_429 = True


def _json3_words(vid_dir, vid_id):
    """Subtitle YouTube (json3) -> kata dengan timestamp."""
    cands = [f for f in os.listdir(vid_dir) if f.startswith(vid_id + ".") and f.endswith(".json3")]
    cands.sort(key=lambda f: (".id" not in f, f))
    for f in cands:
        try:
            with open(os.path.join(vid_dir, f), "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except Exception:
            continue
        words = []
        for ev in data.get("events", []):
            t0 = ev.get("tStartMs", 0)
            for sg in ev.get("segs") or []:
                txt = (sg.get("utf8") or "").strip()
                if not txt or txt == "\n":
                    continue
                s = (t0 + sg.get("tOffsetMs", 0)) / 1000.0
                for w in txt.split():
                    words.append({"w": w, "s": s, "e": s + 0.3})
        words.sort(key=lambda w: w["s"])
        for i in range(len(words) - 1):
            words[i]["e"] = max(words[i]["s"] + 0.05, min(words[i + 1]["s"], words[i]["s"] + 1.0))
        if len(words) > 5:
            return words, f
    return None, None


# ------------------------------------------------------------------ analisis 1 video
def _shots(path, dur, threshold):
    cuts = [t for t in detect_cuts(path, threshold) if 0.2 < t < dur - 0.2]
    bounds = [0.0] + cuts + [dur]
    shots = []
    for a, b in zip(bounds, bounds[1:]):
        if shots and (b - a) < 0.35:          # flash/transisi -> gabung ke shot sebelumnya
            shots[-1][1] = b
        else:
            shots.append([a, b])
    if len(shots) > 1 and shots[0][1] - shots[0][0] < 0.35:
        shots[1][0] = 0.0
        shots.pop(0)
    return shots


def _analyze(cfg, prov, path, title, words, frame_dir, key):
    info = probe(path)
    dur = info["duration"]
    o = orientation(info["width"], info["height"])
    shots = _shots(path, dur, float(cfg["style"].get("cut_threshold", 0.3)))
    frames = []
    for i, (a, b) in enumerate(shots):
        t = round(a + (b - a) * 0.5, 2)
        jpg = os.path.join(frame_dir, key, f"{i:04d}_{t:08.2f}.jpg")
        if os.path.exists(jpg) or extract_frame(path, t, jpg, 384):
            frames.append((t, jpg, a, b))
    caps, _ = caption_frames(prov, [(t, j) for t, j, _, _ in frames], title or os.path.basename(path), dur,
                             cfg["project"].get("topic", ""), per=8)
    by_t = {round(c["t"], 2): c for c in caps}
    examples = []
    for (t, jpg, a, b) in frames:
        c = by_t.get(round(t, 2), {})
        spoken = " ".join(w["w"] for w in words if a - 0.1 <= (w["s"] + w["e"]) / 2 < b + 0.1) if words else ""
        examples.append({"video": key, "title": title, "orient": o, "start": round(a, 2), "dur": round(b - a, 2),
                         "text": spoken.strip(), "desc": c.get("desc", ""), "quality": c.get("quality", "ok"),
                         "thumb": jpg})
    return {"orient": o, "duration": dur, "n_shots": len(shots)}, examples


# ------------------------------------------------------------------ project Premiere
def _pkey(path, extra=""):
    """Kunci stabil per file project (berdasar path), aman dipakai sebagai nama folder."""
    import hashlib
    ap = os.path.abspath(path)
    h = hashlib.md5((ap.lower() + extra).encode("utf-8")).hexdigest()[:10]
    base = "".join(ch if ch.isalnum() else "_" for ch in os.path.splitext(os.path.basename(ap))[0])[:40]
    return f"prproj:{ap}{(':' + extra) if extra else ''}", f"prproj_{base}_{h}"


def _learn_prproj(cfg, prov, path, frame_dir, key, only=None, source="prproj", skip=()):
    from .prproj import Project, resolve_media
    from .transcribe import _local
    proj = Project(path)
    seqs = [s for s in proj.sequences() if s["vo"] and s["broll"] and (not only or s["name"] in only)
            and s["name"] not in skip]
    if skip and not seqs:
        return {"orient": "h", "n_shots": 0, "sequences": []}, []
    if not seqs:
        raise RuntimeError("tidak ada sequence dengan track VO + B-roll")
    examples, metas = [], []
    whisper = cfg["style"].get("whisper_model", "small")
    vo_words = {}
    for sq in seqs:
        o = orientation(sq["width"], sq["height"])
        log(f"      sequence '{sq['name']}' ({sq['width']}x{sq['height']}): {len(sq['broll'])} B-roll, "
            f"{len(sq['vo'])} potongan VO (track A{sq['vo_track']})")
        # 1. transkrip tiap file VO -> kata dalam waktu timeline
        words = []
        for v in sq["vo"]:
            f = resolve_media(v, path)
            if not f:
                warn(f"file VO tidak ditemukan: {v['path']}")
                continue
            if f not in vo_words:
                log(f"      transkrip VO: {os.path.basename(f)}")
                vo_words[f] = _local(cfg, f, whisper)
            section = os.path.splitext(os.path.basename(f))[0]
            for w in vo_words[f]:
                if v["src_in"] - 0.05 <= w["s"] < v["src_out"]:
                    off = v["start"] - v["src_in"]
                    words.append({"w": w["w"], "s": w["s"] + off, "e": w["e"] + off, "sec": section})
        words.sort(key=lambda w: w["s"])
        # 2. frame persis dari footage mentah di tengah tiap potongan B-roll
        frames, missing = [], 0
        for i, it in enumerate(sq["broll"]):
            f = resolve_media(it, path)
            if not f:
                missing += 1
                continue
            t = it["src_in"] + (it["src_out"] - it["src_in"]) / 2
            jpg = os.path.join(frame_dir, key, f"{len(metas)}_{i:04d}.jpg")
            if os.path.exists(jpg) or extract_frame(f, t, jpg, 384):
                frames.append((it["start"] + (it["end"] - it["start"]) / 2, jpg, it))
        if missing:
            warn(f"{missing} file footage tidak ditemukan di disk (dilewati)")
        _usability_samples(cfg, sq, path, key)
        if not frames:
            continue
        caps, _ = caption_frames(prov, [(t, j) for t, j, _ in frames], sq["name"], sq["broll"][-1]["end"],
                                 cfg["project"].get("topic", ""), per=8)
        by_t = {round(c["t"], 2): c for c in caps}
        for t, jpg, it in frames:
            c = by_t.get(round(t, 2), {})
            ws = [w for w in words if it["start"] - 0.1 <= (w["s"] + w["e"]) / 2 < it["end"] + 0.1]
            sec = collections.Counter(w["sec"] for w in ws).most_common(1)[0][0] if ws else ""
            examples.append({"video": key, "title": sq["name"], "orient": o, "start": round(it["start"], 2),
                             "dur": round(it["end"] - it["start"], 2), "text": " ".join(w["w"] for w in ws),
                             "desc": c.get("desc", ""), "quality": c.get("quality", "ok"), "thumb": jpg,
                             "section": sec, "source": source,
                             "clip": os.path.basename(it["path"].replace("\\", "/")),
                             "src_in": round(it["src_in"], 2), "src_out": round(it["src_out"], 2),
                             "end": round(it["end"], 2)})
        metas.append({"sequence": sq["name"], "orient": o, "n_shots": len(frames)})
    if not metas:
        raise RuntimeError("footage di project tidak ditemukan di disk")
    o = collections.Counter(m["orient"] for m in metas).most_common(1)[0][0]
    return {"orient": o, "n_shots": sum(m["n_shots"] for m in metas),
            "sequences": [m["sequence"] for m in metas]}, examples


def _migrate_old_key(state, path, key, k, stamp):
    """Kunci lama (v0.5-0.6: nama file + ukuran) -> kunci baru berbasis path, tanpa belajar ulang."""
    if key in state["videos"]:
        return
    old_key = "prproj:" + os.path.basename(path) + ":" + str(stamp[0])
    old_k = old_key.replace(":", "_").replace("/", "_")
    if old_key not in state["videos"]:
        return
    state["videos"][key] = dict(state["videos"].pop(old_key), k=k, stamp=stamp, path=path)
    for e in state["examples"]:
        if e.get("video") == old_k:
            e["video"] = k
    if old_k in state.get("usab", {}):
        state["usab"][k] = state["usab"].pop(old_k)


# ------------------------------------------------------------------ belajar dari koreksi
def _overlap(a0, a1, b0, b1):
    return max(0.0, min(a1, b1) - max(a0, b0))


def learn_edit(cfg, prproj_path, plan_path=None):
    """Bandingkan rough cut AutoCut (plan.json) dengan hasil editan final di project Premiere."""
    from .config import out_path
    from .prproj import Project
    import statistics as stt
    if not os.path.exists(prproj_path):
        raise SystemExit(f"[X] File project tidak ditemukan: {prproj_path}")
    lib = library_dir(cfg)
    state_path = os.path.join(lib, "learned.json")
    state = read_json(state_path, {"videos": {}, "examples": []})
    plan_path = plan_path or out_path(cfg, "plan.json")
    plan = read_json(plan_path) if plan_path and os.path.exists(plan_path) else None
    if not plan:
        warn("plan.json (rough cut AI) tidak ditemukan di folder hasil - hanya editan final yang dipelajari")

    proj = Project(prproj_path)
    seqs = [s for s in proj.sequences() if s["vo"] and s["broll"]]
    if not seqs:
        raise SystemExit("[X] Tidak ada sequence dengan VO + B-roll di project ini")
    ai_shots = (plan or {}).get("shots", [])
    ai_files = {os.path.basename(x["path"]).lower() for x in ai_shots}
    seq_name = (plan or {}).get("sequence_name") or cfg["project"].get("sequence_name") or ""

    def score(sq):
        # hitung shot AI yang cocok persis (file sama + rentang detik sumber bertumpuk) -> sequence AutoCut
        # menang walau project berisi sequence lain yang memakai footage yang sama, atau sudah di-rename
        items = [(os.path.basename(it["path"].replace("\\", "/")).lower(), it["src_in"], it["src_out"]) for it in sq["broll"]]
        exact = 0
        for a in ai_shots:
            b = os.path.basename(a["path"]).lower()
            if any(f == b and _overlap(a["src_in"], a["src_out"], i0, i1) > 0.3 for f, i0, i1 in items):
                exact += 1
        files = sum(1 for f, _, _ in items if f in ai_files)
        return exact * 10 + files * 0.1 + (5 if seq_name and seq_name.lower() in sq["name"].lower() else 0)
    sq = max(seqs, key=score)
    if plan and score(sq) == 0:
        raise SystemExit("[X] Sequence hasil AutoCut tidak ditemukan di project ini. "
                         "Pastikan project berisi sequence yang di-import dari AutoCut lalu kamu edit.")
    log(f"  Sequence hasil editan: '{sq['name']}' ({len(sq['broll'])} B-roll)")

    key, k = _pkey(prproj_path, "edit:" + sq["name"])
    prov = providers.make(cfg["ai"]["caption"], cfg["api_keys"])
    _USAB.clear()
    try:
        meta, ex = _learn_prproj(cfg, prov, prproj_path, os.path.join(lib, "frames"), k, only=[sq["name"]],
                                 source="koreksi")
    except RuntimeError as e:
        warn(f"Editan final tidak bisa dianalisis visualnya ({e}); hanya perbandingan yang dihitung")
        meta, ex = {"orient": orientation(sq["width"], sq["height"]), "n_shots": 0}, []
    if ex:   # jangan hapus hasil belajar sebelumnya kalau kali ini footage tidak ditemukan
        state["examples"] = [e for e in state["examples"] if e["video"] != k] + ex
    if _USAB:
        merged = {"X": [], "y": [], "heads": [], "frac": [], "shake_used": []}
        for part in _USAB.values():
            for kk in merged:
                merged[kk] += part[kk]
        state.setdefault("usab", {})[k] = merged

    stats, corrections = {}, []
    if ai_shots:
        final = []
        for it in sq["broll"]:
            final.append({**it, "base": os.path.basename(it["path"].replace("\\", "/")).lower()})
        ex_by_start = {round(e["start"], 2): e for e in ex}
        kept, trimmed, matched_final, offsets = [], 0, set(), []
        for a in ai_shots:
            base = os.path.basename(a["path"]).lower()
            best, bo = None, 0.0
            for j, f in enumerate(final):
                if f["base"] != base or j in matched_final:
                    continue
                o = _overlap(a["src_in"], a["src_out"], f["src_in"], f["src_out"])
                if o > bo:
                    best, bo = j, o
            dur_a = a["src_out"] - a["src_in"]
            if best is not None and bo >= 0.3 * min(dur_a, final[best]["src_out"] - final[best]["src_in"]):
                f = final[best]
                matched_final.add(best)
                kept.append(a)
                offsets.append(f["start"] - a["rec_in"])
                if abs(f["src_in"] - a["src_in"]) > 0.2 or abs((f["src_out"] - f["src_in"]) - dur_a) > 0.2:
                    trimmed += 1
                a["_status"] = "kept"
        off = stt.median(offsets) if offsets else 0.0
        replaced = removed = 0
        for a in ai_shots:
            if a.get("_status") == "kept":
                continue
            r0, r1 = a["rec_in"] + off, a["rec_out"] + off
            cands = [(j, _overlap(r0, r1, f["start"], f["end"])) for j, f in enumerate(final) if j not in matched_final]
            cands = [c for c in cands if c[1] >= 0.4 * (r1 - r0)]
            if cands:
                j = max(cands, key=lambda c: c[1])[0]
                f = final[j]
                e = ex_by_start.get(round(f["start"], 2), {})
                replaced += 1
                if a.get("text") and a.get("desc") and e.get("desc"):
                    corrections.append({"vo": a["text"][:160], "ai_desc": a["desc"][:180], "ai_clip": os.path.basename(a["path"]),
                                        "editor_desc": e["desc"][:180], "editor_clip": f["base"], "orient": e.get("orient", "h")})
            else:
                removed += 1
        n = len(ai_shots)
        new_items = len(final) - len(matched_final)
        stats = {"ai_shots": n, "kept": len(kept), "trimmed": trimmed, "replaced": replaced, "removed": removed,
                 "final_shots": len(final), "new_shots": new_items,
                 "accuracy": round(100 * len(kept) / n, 1) if n else None}
        log("")
        log(f"  Hasil perbandingan rough cut AI vs editan kamu:")
        log(f"    Dipertahankan : {len(kept)} dari {n} shot ({stats['accuracy']}%), {trimmed} di antaranya dipotong ulang")
        log(f"    Diganti       : {replaced} shot  -> dicatat sebagai koreksi")
        log(f"    Dibuang       : {removed} shot")
        log(f"    Shot baru     : {new_items} (total {len(final)} shot di editan final)")
        if corrections or not state.get("corrections", {}).get(k):
            state.setdefault("corrections", {})[k] = corrections
        for c in corrections[:5]:
            log(f"    - \"{c['vo'][:60]}\": AI {c['ai_desc'][:50]}... -> kamu {c['editor_desc'][:50]}...")
    state["videos"][key] = {"status": "ok", "title": sq["name"], "path": prproj_path, "k": k, "source": "koreksi",
                            "stats": stats, **meta}
    write_json(state_path, state)
    train_usability(cfg, state)
    good = [vk for vk, v in state["videos"].items() if v.get("status") == "ok"]
    style = build_profile(cfg, state["examples"], good, state.get("corrections", {}))
    from .templates import build_templates
    build_templates(cfg, state["examples"], state.get("corrections", {}))
    for r in style["rules"]:
        log(f"    - {r}")
    return stats


# ------------------------------------------------------------------ kelayakan footage (detik dipakai vs dibuang)
_USAB = {}


def _usability_samples(cfg, sq, prproj_path, key):
    from .prproj import resolve_media
    from .signals import WIN, analyze, features
    import numpy as np
    used = collections.defaultdict(list)
    for it in sq["broll"]:
        f = resolve_media(it, prproj_path)
        if f:
            used[f].append((it["src_in"], it["src_out"]))
    if not used:
        return
    log(f"      mengukur goyangan/blur {len(used)} file footage mentah...")
    X, y, heads, frac, shake_used = [], [], [], [], []
    for f, ranges in used.items():
        try:
            dur = probe(f)["duration"]
            rows = analyze(f)
        except Exception:
            continue
        if not rows:
            continue
        F = features(rows, dur)
        for r, feat in zip(rows, F):
            c = r[0] + WIN / 2
            inside = any(a + 0.1 <= c <= b - 0.1 for a, b in ranges)
            near = any(a - 0.75 <= c <= b + 0.75 for a, b in ranges)
            if inside:
                X.append(feat.tolist()); y.append(1); shake_used.append(r[1])
            elif not near:
                X.append(feat.tolist()); y.append(0)
        heads += [a for a, b in ranges]
        frac.append(min(1.0, sum(b - a for a, b in ranges) / max(dur, 0.1)))
    if not X:
        return
    X, y = np.array(X), np.array(y)
    pos, neg = np.where(y == 1)[0], np.where(y == 0)[0]
    rng = np.random.default_rng(1)
    if len(neg) > 4 * max(len(pos), 1):
        neg = rng.choice(neg, 4 * max(len(pos), 1), replace=False)
    keep = np.concatenate([pos, neg])
    _USAB[key] = {"X": np.round(X[keep], 4).tolist(), "y": y[keep].tolist(),
                  "heads": [round(h, 2) for h in heads], "frac": [round(x, 3) for x in frac],
                  "shake_used": [round(x, 2) for x in shake_used]}
    log(f"      {len(pos)} jendela 0,5 dtk dipakai vs {len(neg)} dibuang -> bahan belajar kelayakan")


def train_usability(cfg, state):
    import numpy as np
    from .signals import FEATURE_NAMES, UsabilityModel
    samples = state.get("usab", {})
    X = [x for s in samples.values() for x in s["X"]]
    y = [v for s in samples.values() for v in s["y"]]
    if sum(y) < 100 or len(y) - sum(y) < 100:
        if samples:
            warn("Data project belum cukup untuk melatih model kelayakan (perlu lebih banyak project)")
        return None
    log(f"    Melatih model kelayakan footage dari {sum(y)} jendela dipakai / {len(y) - sum(y)} dibuang...")
    m = UsabilityModel.train(X, y)
    heads = [h for s in samples.values() for h in s["heads"]]
    frac = [f for s in samples.values() for f in s["frac"]]
    sh = [v for s in samples.values() for v in s["shake_used"]]
    imp = sorted(zip(FEATURE_NAMES, m["w"]), key=lambda kv: -abs(kv[1]))[:5]
    m["insights"] = {
        "median_in_point": round(float(np.median(heads)), 2) if heads else None,
        "pct_in_first_second": round(100 * float(np.mean(np.array(heads) < 1.0)), 1) if heads else None,
        "median_fraction_used": round(100 * float(np.median(frac)), 1) if frac else None,
        "shake_p90_used": round(float(np.percentile(sh, 90)), 2) if sh else None,
        "top_factors": [[n, round(w, 2)] for n, w in imp],
    }
    m["n_pos"], m["n_neg"] = int(sum(y)), int(len(y) - sum(y))
    write_json(os.path.join(library_dir(cfg), "usability.json"), m)
    ins = m["insights"]
    log(f"    Model kelayakan: akurasi (AUC) {m['auc']:.2f}")
    if ins["median_in_point"] is not None:
        log(f"    - Kamu biasanya mulai memakai klip di detik {ins['median_in_point']} "
            f"(hanya {ins['pct_in_first_second']}% potongan diambil dari detik pertama)")
        log(f"    - Rata-rata hanya {ins['median_fraction_used']}% durasi tiap klip mentah yang kamu pakai")
    return m


def load_usability(cfg):
    from .signals import UsabilityModel
    return UsabilityModel(read_json(os.path.join(library_dir(cfg), "usability.json")))


# ------------------------------------------------------------------ profil gaya
def _percentiles(vals):
    if len(vals) < 4:
        return None
    q = statistics.quantiles(vals, n=4)
    return {"p25": round(q[0], 2), "median": round(q[1], 2), "p75": round(q[2], 2), "n": len(vals)}


PROFILE_PROMPT = """Berikut contoh pasangan dari video-video review gadget yang sudah diedit oleh seorang editor:
apa yang diucapkan voice over (VO) selama sebuah shot, dan visual B-roll yang ia pilih untuk shot itu.

STATISTIK TEMPO:
{stats}

CONTOH (VO -> VISUAL, durasi):
{examples}

Simpulkan GAYA EDITING editor ini sebagai aturan praktis yang bisa diikuti editor lain saat memilih B-roll.
Fokus pada: jenis shot untuk topik tertentu (desain, kamera, layar, baterai, performa/game, harga, unboxing,
pembuka, penutup/CTA), jenis framing (close-up/wide/top-down), gerak kamera, peran tangan, variasi, tempo,
perbedaan video horizontal vs vertikal (Shorts). Tulis 8-15 aturan, Bahasa Indonesia, spesifik dan konkret.
Jawab JSON: {{"rules": ["...", "..."]}}"""


def build_profile(cfg, examples, videos, corrections=None):
    stats = {}
    for o, name in (("h", "horizontal"), ("v", "vertikal (Shorts)")):
        p = _percentiles([e["dur"] for e in examples if e["orient"] == o and e["dur"] < 30])
        if p:
            stats[o] = p
    stats_txt = "\n".join(f"- {('horizontal' if o == 'h' else 'vertikal/Shorts')}: median shot {p['median']} dtk, "
                          f"25% {p['p25']} dtk, 75% {p['p75']} dtk ({p['n']} shot)" for o, p in stats.items()) or "-"
    usable = [e for e in examples if e["text"] and e["desc"] and e["quality"] == "ok"]
    random.seed(7)
    kor = [e for e in usable if e.get("source") == "koreksi"]
    pr = [e for e in usable if e.get("source") == "prproj"]
    other = [e for e in usable if e.get("source") not in ("prproj", "koreksi")]
    n_k = min(len(kor), 100)
    n_pr = min(len(pr), 160 - n_k)
    sample = random.sample(kor, n_k) + random.sample(pr, n_pr) + random.sample(other, min(len(other), 220 - n_k - n_pr))
    ex_txt = "\n".join(f"[{'V' if e['orient'] == 'v' else 'H'}{('|' + e['section'][:30]) if e.get('section') else ''}] "
                       f"\"{e['text'][:140]}\" -> {e['desc'][:160]} ({e['dur']:.1f}s)" for e in sample)
    rules = []
    if sample:
        log(f"    Merangkum gaya dari {len(sample)} contoh...")
        prov = providers.make(cfg["ai"]["planner"], cfg["api_keys"])
        try:
            cor = [c for v in (corrections or {}).values() for c in v]
            cor_txt = ""
            if cor:
                random.seed(3)
                cs = random.sample(cor, min(80, len(cor)))
                cor_txt = ("\n\nKOREKSI (AI memilih visual pertama, editor MENGGANTINYA dengan visual kedua):\n" +
                           "\n".join(f"\"{c['vo'][:120]}\": AI: {c['ai_desc'][:120]} => EDITOR: {c['editor_desc'][:120]}" for c in cs) +
                           "\nPerhatikan pola koreksi ini secara khusus dan jadikan aturan.")
            data = extract_json(prov.chat("Kamu editor video senior yang menganalisis gaya editor lain. Jawab hanya JSON.",
                                          PROFILE_PROMPT.format(stats=stats_txt, examples=ex_txt) + cor_txt, max_tokens=2500))
            rules = [str(r) for r in data.get("rules", [])][:20]
        except Exception as e:
            warn(f"Gagal merangkum gaya: {e}")
    style = {"rules": rules, "tempo": stats, "n_examples": len(usable), "n_videos": len(videos)}
    write_json(os.path.join(library_dir(cfg), "style.json"), style)
    return style


# ------------------------------------------------------------------ utama
def learn(cfg):
    st = cfg["style"]
    lib = library_dir(cfg)
    vid_dir = os.path.join(lib, "videos")
    frame_dir = os.path.join(lib, "frames")
    os.makedirs(vid_dir, exist_ok=True)
    state_path = os.path.join(lib, "learned.json")
    state = read_json(state_path, {"videos": {}, "examples": []})
    prov = providers.make(cfg["ai"]["caption"], cfg["api_keys"])
    _COOKIES["browser"] = (st.get("cookies_browser") or "").strip().lower()

    todo = []
    urls = [u for u in (st.get("youtube") or []) if str(u).strip()]
    if urls:
        log("  Membaca daftar video YouTube...")
        for v in _list_youtube(urls, int(st.get("max_videos", 30))):
            if v["id"] not in state["videos"] or state["videos"][v["id"]].get("status") != "ok":
                todo.append(("yt", v))
    for d in [d for d in (st.get("video_dirs") or []) if str(d).strip()]:
        if not os.path.isdir(d):
            warn(f"Folder tidak ditemukan: {d}")
            continue
        for fn in sorted(os.listdir(d)):
            if os.path.splitext(fn)[1].lower() in VIDEO_EXT:
                p = os.path.join(d, fn)
                key = "file:" + fn + ":" + str(os.path.getsize(p))
                if state["videos"].get(key, {}).get("status") != "ok":
                    todo.append(("file", {"id": key, "path": p, "title": os.path.splitext(fn)[0]}))

    for d in [d for d in (st.get("prproj_dirs") or []) if str(d).strip()]:
        from .prproj import find_projects
        if os.path.isfile(d) and d.lower().endswith(".prproj"):
            projs = [d]
        elif os.path.isdir(d):
            projs = find_projects(d)
        else:
            warn(f"Folder/project tidak ditemukan: {d}")
            continue
        log(f"  {len(projs)} project Premiere ditemukan di {d}")
        for p in projs:
            key, k = _pkey(p)
            stamp = [os.path.getsize(p), int(os.path.getmtime(p))]
            _migrate_old_key(state, p, key, k, stamp)
            item = {"id": key, "k": k, "path": p, "stamp": stamp, "title": os.path.splitext(os.path.basename(p))[0]}
            old = state["videos"].get(key, {})
            if old.get("status") != "ok":
                todo.append(("prproj", item))
            elif old.get("stamp") and old["stamp"][0] != stamp[0]:
                todo.append(("prproj", item))        # project diedit ulang -> pelajari ulang (versi lama diganti)
            elif k not in state.get("usab", {}):
                todo.append(("prproj_usab", item))   # sudah dipelajari sebelum v0.6: tambah data kelayakan saja

    done_n = sum(1 for v in state["videos"].values() if v.get("status") == "ok")
    log(f"  {done_n} video sudah pernah dipelajari, {len(todo)} video baru akan dipelajari")
    for i, (kind, v) in enumerate(todo, 1):
        label = (v.get("title") or v["id"])[:70]
        log(f"  [{i}/{len(todo)}] {label}")
        try:
            if kind == "prproj_usab":
                from .prproj import Project
                k = v["k"]
                _USAB.clear()
                skip = {x.get("title") for x in state["videos"].values()
                        if x.get("source") == "koreksi" and os.path.abspath(x.get("path", "")).lower() == os.path.abspath(v["path"]).lower()}
                for sq in Project(v["path"]).sequences():
                    if sq["vo"] and sq["broll"] and sq["name"] not in skip:
                        _usability_samples(cfg, sq, v["path"], k)
                merged = {"X": [], "y": [], "heads": [], "frac": [], "shake_used": []}
                for part in _USAB.values():
                    for kk in merged:
                        merged[kk] += part[kk]
                state.setdefault("usab", {})[k] = merged
                write_json(state_path, state)
                continue
            if kind == "prproj":
                k = v["k"]
                _USAB.clear()
                skip = {x.get("title") for x in state["videos"].values()
                        if x.get("source") == "koreksi" and os.path.abspath(x.get("path", "")).lower() == os.path.abspath(v["path"]).lower()}
                if skip:
                    log(f"      (sequence {', '.join(sorted(skip))} sudah dipelajari sebagai hasil editan - dilewati)")
                meta, ex = _learn_prproj(cfg, prov, v["path"], frame_dir, k, skip=skip)
                state["examples"] = [e for e in state["examples"] if e["video"] != k] + ex
                if _USAB:
                    merged = {"X": [], "y": [], "heads": [], "frac": [], "shake_used": []}
                    for part in _USAB.values():
                        for kk in merged:
                            merged[kk] += part[kk]
                    state.setdefault("usab", {})[k] = merged
                state["videos"][v["id"]] = {"status": "ok", "title": v["title"], "path": v["path"], "k": k,
                                            "stamp": v["stamp"], "transcript": "whisper", "source": "prproj", **meta}
                log(f"      {meta['n_shots']} B-roll, {sum(1 for e in ex if e['text'])} contoh berpasangan VO->shot")
                write_json(state_path, state)
                continue
            if kind == "yt":
                path = _download(v, vid_dir)
                words, src = _json3_words(vid_dir, v["id"])
            else:
                path, words, src = v["path"], None, None
            if not words:
                from .transcribe import _local
                log("      transkrip dengan Whisper...")
                words = _local(cfg, path, st.get("whisper_model", "small"))
                src = "whisper"
            else:
                log(f"      pakai subtitle YouTube ({len(words)} kata)")
            meta, ex = _analyze(cfg, prov, path, v.get("title", ""), words, frame_dir,
                                v["id"].replace(":", "_").replace("/", "_"))
            state["examples"] = [e for e in state["examples"] if e["video"] != v["id"].replace(":", "_").replace("/", "_")] + ex
            state["videos"][v["id"]] = {"status": "ok", "title": v.get("title", ""), "url": v.get("url", ""),
                                        "transcript": src, **meta}
            o = "vertikal" if meta["orient"] == "v" else "horizontal"
            log(f"      {meta['n_shots']} shot, {o}, {sum(1 for e in ex if e['text'])} contoh berpasangan")
            if kind == "yt" and st.get("delete_videos", True):
                for f in os.listdir(vid_dir):
                    if f.startswith(v["id"] + "."):
                        try:
                            os.remove(os.path.join(vid_dir, f))
                        except OSError:
                            pass
        except Exception as e:
            warn(f"gagal: {str(e)[:300]}")
            state["videos"][v["id"]] = {"status": "error", "title": v.get("title", ""), "error": str(e)[:300]}
        write_json(state_path, state)

    train_usability(cfg, state)
    if not state["examples"]:
        warn("Belum ada contoh yang bisa dipelajari")
        return None
    style = build_profile(cfg, state["examples"], [k for k, v in state["videos"].items() if v.get("status") == "ok"],
                          state.get("corrections", {}))
    from .templates import build_templates
    log("  Memperbarui template video per bagian...")
    build_templates(cfg, state["examples"], state.get("corrections", {}))
    log("")
    log(f"  Profil gaya: {style['n_videos']} video, {style['n_examples']} contoh")
    for o, p in style["tempo"].items():
        log(f"    Tempo {'horizontal' if o == 'h' else 'vertikal'}: median {p['median']} dtk per shot")
    for r in style["rules"]:
        log(f"    - {r}")
    return style


# ------------------------------------------------------------------ dipakai planner
STOP = set("yang dan di ke dari ini itu untuk dengan atau juga ada akan bisa saja kita kamu aku saya nya lah kok "
           "sih deh ya tapi karena jadi lebih sangat sudah masih kalau buat sama banget aja gitu".split())


def _kw(t):
    return {w for w in normalize_words(t) if len(w) > 2 and w not in STOP}


class StyleGuide:
    def __init__(self, cfg, target_o):
        from .templates import detect_section, get_template, load_templates
        style, learned = load_style(cfg)
        self.rules = (style or {}).get("rules", [])
        tid = cfg.get("project", {}).get("template") or ""
        self.template = get_template(cfg, tid) if tid else None
        self.all_templates = [t for t in load_templates(cfg) if t["trained"]] if tid == "full" else []
        self._sec = detect_section
        self.tempo = (style or {}).get("tempo", {})
        ex = [e for e in (learned or {}).get("examples", []) if e.get("text") and e.get("desc") and e.get("quality") == "ok"]
        self.examples = [(e, _kw(e["text"])) for e in ex]
        self.corrections = [(c, _kw(c["vo"])) for v in (learned or {}).get("corrections", {}).values() for c in v]
        self.target_o = target_o

    def corrections_for(self, text, k=2):
        q = _kw(text)
        if not q:
            return []
        sc = []
        for c, kw in self.corrections:
            inter = len(q & kw)
            if inter:
                sc.append((inter / ((len(q) * len(kw)) ** 0.5), c))
        sc.sort(key=lambda x: -x[0])
        return [{"ai_dulu_salah": c["ai_desc"][:140], "editor_memilih": c["editor_desc"][:140]} for s_, c in sc[:k] if s_ > 0.15]

    @property
    def active(self):
        return bool(self.rules or self.examples or self.corrections or self.template)

    def template_rule_text(self):
        t = self.template
        if not t:
            return ""
        if t["id"] == "full" and self.all_templates:
            lines = [f"VIDEO INI: Full review. Tentukan sendiri bagian tiap beat dari isi kalimatnya, lalu ikuti aturan bagian itu:"]
            for x in self.all_templates:
                lines.append(f"[{x['name']}] " + " ".join(x["rules"][:3]))
            return "\n".join(lines)
        src = "dipelajari dari editanmu" if t["trained"] else "aturan dasar"
        txt = f"VIDEO INI: template '{t['name']}' ({src}). Aturan khusus template ini (prioritas tinggi):\n" + \
            "\n".join(f"- {r}" for r in t["rules"])
        if t.get("visuals"):
            txt += "\nVisual yang biasa dipakai editor: " + "; ".join(t["visuals"])
        return txt

    def similar(self, text, k=3):
        q = _kw(text)
        if not q:
            return []
        scored = []
        for e, kw in self.examples:
            inter = len(q & kw)
            if not inter:
                continue
            score = inter / ((len(q) * len(kw)) ** 0.5) + (0.15 if e["orient"] == self.target_o else 0) \
                + (0.1 if e.get("source") == "koreksi" else 0)
            if self.template and self.template["id"] not in ("full", "shorts"):
                if "_sid" not in e:
                    e["_sid"] = self._sec(e.get("section", "")) if e.get("section") else self._sec(e["text"])
                if e["_sid"] == self.template["id"]:
                    score += 0.3
            scored.append((score, e))
        scored.sort(key=lambda x: -x[0])
        out, seen = [], set()
        for _, e in scored:
            if e["desc"] in seen:
                continue
            seen.add(e["desc"])
            out.append({"vo": e["text"][:120], "visual": e["desc"][:160]})
            if len(out) >= k:
                break
        return out

    def tempo_for(self, o):
        return self.tempo.get(o) or self.tempo.get("h") or self.tempo.get("v")

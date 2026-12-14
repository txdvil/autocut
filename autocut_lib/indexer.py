"""Indeks footage: ambil frame tiap N detik, minta AI vision mendeskripsikan isinya.

Hasil disimpan di <footage_dir>/_autocut_index/index.json dan dipakai ulang:
klip yang sudah pernah diindeks tidak dikirim ke AI lagi (hemat biaya).
"""
import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor, as_completed

from . import providers
from .media import extract_frame, probe
from .util import extract_json, log, read_json, warn, write_json

SYSTEM = (
    "Kamu adalah video logger profesional untuk channel review gadget. Tugasmu mendeskripsikan frame "
    "B-roll secara spesifik supaya editor bisa mencocokkannya dengan narasi voice over. "
    "Selalu jawab HANYA dengan JSON valid."
)

PROMPT = """TASK:CAPTION
META:{meta}
Berikut {n} frame dari klip video "{clip}" (durasi {dur:.1f} dtk), berurutan pada detik: {times}.
{topic}
Untuk SETIAP frame, tulis deskripsi Bahasa Indonesia 12-30 kata yang menyebut:
- objek utama dan BAGIAN produk yang terlihat (mis. modul kamera belakang, port USB-C, layar, tombol power, engsel, kotak, charger)
- aksi (tangan memegang, memutar, mengetik, unboxing, menekan tombol, scroll layar, dll)
- jenis shot (extreme close-up / close-up / medium / wide / top-down) dan gerak kamera (diam, pan, slider, orbit)
- teks/angka/UI yang terbaca di layar atau kotak, warna produk, latar
Beri "quality": "ok", "blur", "dark", "shaky", atau "transition" (frame tidak layak dipakai).

Format jawaban:
{{"frames": [{{"t": <detik>, "desc": "...", "quality": "ok"}}], "clip_summary": "ringkasan 1 kalimat isi klip"}}"""


def _list_videos(root, exts):
    exts = {e.lower() for e in exts}
    out = []
    for dirpath, dirnames, files in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith("_autocut") and not d.startswith(".")]
        for fn in files:
            if os.path.splitext(fn)[1].lower() in exts and not fn.startswith("._"):
                out.append(os.path.join(dirpath, fn))
    return sorted(out)


def _times(dur, interval, skip_head):
    if dur <= 0:
        return [0.0]
    end = max(0.0, dur - 0.25)
    t = min(skip_head, end)
    ts = []
    while t <= end + 1e-6:
        ts.append(round(t, 2))
        t += interval
    if len(ts) == 1 and dur > 1.0:
        ts = [round(min(skip_head, end), 2), round(dur / 2, 2)]
    return ts


def caption_frames(prov, frames, clip, dur, topic, per=6):
    """frames = [(detik, path_jpg)] -> ([{t, desc, quality, thumb}], [ringkasan])"""
    results, summaries = [], []
    per = max(1, int(per))
    for i in range(0, len(frames), per):
        chunk = frames[i:i + per]
        ts = [t for t, _ in chunk]
        meta = json.dumps({"clip": clip, "times": ts})
        prompt = PROMPT.format(meta=meta, n=len(chunk), clip=clip, dur=dur,
                               times=", ".join(f"{t:.1f}" for t in ts),
                               topic=f"Konteks video: {topic}" if topic else "")
        data = None
        for attempt in range(2):
            try:
                data = extract_json(prov.chat(SYSTEM, prompt, [j for _, j in chunk], max_tokens=180 * len(chunk) + 200))
                break
            except (ValueError, RuntimeError):
                if attempt == 1:
                    raise
        got = {round(float(f.get("t", -1)), 1): f for f in data.get("frames", []) if isinstance(f, dict)}
        for k, (t, jpg) in enumerate(chunk):
            f = got.get(round(t, 1))
            if f is None and k < len(data.get("frames", [])):
                f = data["frames"][k]
            f = f or {}
            results.append({"t": t, "desc": str(f.get("desc", "")).strip(),
                            "quality": str(f.get("quality", "ok")).lower(), "thumb": jpg})
        if data.get("clip_summary"):
            summaries.append(str(data["clip_summary"]))
    return results, summaries


def _caption_clip(prov, path, info, cfg, frame_dir, topic):
    ic = cfg["index"]
    times = _times(info["duration"], float(ic["frame_interval"]), float(ic["skip_head"]))
    clip = os.path.basename(path)
    key = hashlib.md5(path.encode("utf-8")).hexdigest()[:10]
    frames = []
    for t in times:
        jpg = os.path.join(frame_dir, key, f"{t:08.2f}.jpg")
        if os.path.exists(jpg) or extract_frame(path, t, jpg, ic["frame_width"]):
            frames.append((t, jpg))
    if not frames:
        raise RuntimeError("tidak bisa mengambil frame (format tidak didukung?)")
    results, summaries = caption_frames(prov, frames, clip, info["duration"], topic,
                                        int(ic["frames_per_request"]))
    return {"moments": results, "summary": " / ".join(summaries)}


def orientation(w, h):
    if not w or not h:
        return "h"
    if h > w * 1.05:
        return "v"
    if w > h * 1.05:
        return "h"
    return "sq"


def index_footage(cfg, force=False):
    """Indeks semua folder footage. Tiap folder punya cache sendiri (<folder>/_autocut_index)."""
    dirs = cfg["project"]["footage_dirs"]
    merged = {"clips": {}}
    state = {"prov": None}
    multi = len(dirs) > 1
    for root in dirs:
        if multi:
            log(f"  Folder: {root}")
        clips = _index_folder(cfg, root, force, state)
        label = os.path.basename(root.rstrip("/\\")) or root
        frame_dir = os.path.join(root, "_autocut_index", "frames")
        for rel, c in clips.items():
            c = dict(c)
            c["folder"] = root
            c["label"] = f"{label}/{rel}".replace("\\", "/") if multi else rel.replace("\\", "/")
            c["orient"] = orientation(c.get("width"), c.get("height"))
            for m in c.get("moments", []):   # perbaiki path thumbnail kalau folder dipindah
                if m.get("thumb"):
                    t = m["thumb"].replace("\\", "/")
                    m["thumb"] = os.path.join(frame_dir, t.split("/")[-2], t.split("/")[-1])
            merged["clips"][os.path.join(root, rel)] = c
    if not merged["clips"]:
        raise SystemExit("[X] Tidak ada klip yang berhasil dianalisis")
    cl = merged["clips"].values()
    nv = sum(1 for c in cl if c["orient"] == "v")
    nh = sum(1 for c in cl if c["orient"] == "h")
    nm = sum(len(c["moments"]) for c in cl)
    log(f"    Total: {len(merged['clips'])} klip ({nh} horizontal, {nv} vertikal, "
        f"{len(merged['clips']) - nh - nv} kotak), {nm} momen")
    return merged


def _index_folder(cfg, root, force, state):
    if not os.path.isdir(root):
        raise SystemExit(f"[X] Folder footage tidak ditemukan: {root}")
    idx_dir = os.path.join(root, "_autocut_index")
    idx_path = os.path.join(idx_dir, "index.json")
    frame_dir = os.path.join(idx_dir, "frames")
    index = read_json(idx_path, {"clips": {}})
    clips = index["clips"]

    videos = _list_videos(root, cfg["index"]["extensions"])
    if not videos:
        warn(f"Tidak ada file video di {root}")
        return {}
    log(f"    {len(videos)} file video ditemukan")

    todo = []
    for path in videos:
        rel = os.path.relpath(path, root)
        stamp = [os.path.getsize(path), int(os.path.getmtime(path))]
        old = clips.get(rel)
        if old and old.get("stamp") == stamp and old.get("moments") and not force:
            old["path"] = path
            continue
        todo.append((rel, path, stamp))

    existing = {os.path.relpath(p, root) for p in videos}
    for rel in list(clips):
        if rel not in existing:
            del clips[rel]

    if not todo:
        log("    Semua klip sudah terindeks (pakai cache)")
    else:
        log(f"    {len(todo)} klip baru/berubah akan dianalisis AI "
            f"({cfg['ai']['caption']['provider']}/{cfg['ai']['caption']['model']})")
        if state["prov"] is None:
            state["prov"] = providers.make(cfg["ai"]["caption"], cfg["api_keys"])
        prov = state["prov"]
        topic = cfg["project"].get("topic", "")
        done = 0

        def work(item):
            rel, path, stamp = item
            try:
                return _work(rel, path, stamp)
            except Exception as e:
                raise RuntimeError(f"{rel}: {e}") from e

        def _work(rel, path, stamp):
            info = probe(path)
            if not info["has_video"]:
                return rel, None, "bukan video"
            cap = _caption_clip(prov, path, info, cfg, frame_dir, topic)
            entry = {"path": path, "stamp": stamp, "duration": info["duration"], "fps": info["fps"],
                     "width": info["width"], "height": info["height"], "has_audio": info["has_audio"],
                     "sample_rate": info["sample_rate"], "channels": info["channels"],
                     "model": cfg["ai"]["caption"]["model"], **cap}
            return rel, entry, None

        with ThreadPoolExecutor(max_workers=max(1, int(cfg["index"]["workers"]))) as ex:
            futs = [ex.submit(work, it) for it in todo]
            for fut in as_completed(futs):
                done += 1
                try:
                    rel, entry, err = fut.result()
                except Exception as e:
                    warn(f"gagal: {e}")
                    continue
                if err:
                    warn(f"{rel}: {err}")
                    continue
                clips[rel] = entry
                o = {"v": "vertikal", "h": "horizontal", "sq": "kotak"}[orientation(entry["width"], entry["height"])]
                log(f"    [{done}/{len(todo)}] {rel} - {len(entry['moments'])} frame, {o}")
                if done % 5 == 0:
                    write_json(idx_path, index)
        write_json(idx_path, index)

    # analisis teknis (goyang/blur/kecerahan) per 0,5 dtk - gratis, tanpa AI
    need = [rel for rel, c in clips.items() if c.get("signals") is None and c.get("path")]
    if need and cfg["index"].get("usability", True):
        from .signals import analyze
        log(f"    Mengukur goyangan/blur {len(need)} klip (tanpa AI)...")
        done = 0
        with ThreadPoolExecutor(max_workers=max(1, min(4, int(cfg["index"]["workers"])))) as ex:
            futs = {ex.submit(analyze, clips[rel]["path"]): rel for rel in need}
            for fut in as_completed(futs):
                rel = futs[fut]
                try:
                    clips[rel]["signals"] = fut.result() or []
                except Exception as e:
                    warn(f"{rel}: gagal analisis teknis ({e})")
                    clips[rel]["signals"] = []
                done += 1
                if done % 10 == 0:
                    log(f"      {done}/{len(need)}")
                    write_json(idx_path, index)
        write_json(idx_path, index)

    # jenis shot per klip (opsi, default mati) - 1 panggilan vision per klip, disimpan di index.json
    if cfg["index"].get("shot_type"):
        from .shottype import classify
        classify(cfg, clips, idx_path, index, state)
    return clips

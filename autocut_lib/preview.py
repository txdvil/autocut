"""Preview MP4 tanpa Premiere (docs/RANCANGAN-preview.md, tahap P1).

Dirakit FFmpeg dari autocut_state.json (rev1 = hasil proses biasa, revN = versi revisi):
  1. tiap shot -> potongan kecil tanpa suara di <root>/_preview_cache/ (kunci = file + waktu + framing + ukuran),
     jadi versi revisi berikutnya hanya merender shot yang berubah;
  2. potongan + celah (hitam / "MISSING ...") digabung tanpa encode ulang;
  3. grafis (V2..) dan transisi (track teratas) ditumpuk di waktunya, VO + SFX dicampur dengan volume yang sama
     dengan XML, cap "PREVIEW" di pojok.
Framing (scale isi-penuh, geser ke subjek di Shorts, zoom pelan) memakai rumus export_xml.py: clip_scale,
crop_offset (center.horiz = fraksi lebar sumber), zoom_keys (linear dari frame pertama ke terakhir potongan).
Hasil: <root>/preview.mp4 (rev1) atau <root>/revisi/revN/preview.mp4. Tidak mengubah XML/laporan.
"""
import hashlib
import json
import os
import time

from .export_xml import XmlBuilder, clip_scale, resolve_format
from .media import ffmpeg, probe, run
from .util import log, warn

VERSION = 1                     # naikkan kalau cara render potongan berubah (cache lama tidak dipakai)
CACHE = "_preview_cache"
FONT = "C:/Windows/Fonts/arialbd.ttf" if os.path.exists("C:/Windows/Fonts/arialbd.ttf") else \
    ("C:/Windows/Fonts/arial.ttf" if os.path.exists("C:/Windows/Fonts/arial.ttf") else "")
X264 = ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "26", "-pix_fmt", "yuv420p"]


class PreviewError(Exception):
    pass


def pcfg(cfg):
    p = dict(cfg.get("preview") or {})
    p.setdefault("height", 540)
    p.setdefault("gpu_decode", True)
    p.setdefault("label", True)
    p.setdefault("auto", False)
    return p


def size_for(w, h, short_side):
    """Ukuran preview: sisi pendek = short_side (genap), rasio sama dengan sequence."""
    k = short_side / min(w, h)
    ev = lambda x: max(2, int(round(x * k / 2)) * 2)   # noqa: E731
    return ev(w), ev(h), k


def _esc(text):
    """Teks untuk drawtext (di dalam tanda kutip tunggal filtergraph)."""
    return str(text).replace("\\", "\\\\").replace("'", "\u2019").replace(":", "\\:").replace("%", "\\%")


def _font_opt():
    return f"fontfile='{FONT.replace(':', chr(92) + ':')}':" if FONT else ""


def _key(d):
    return hashlib.sha1(json.dumps(d, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:20]


def _stamp(path):
    try:
        st = os.stat(path)
        return [st.st_size, int(st.st_mtime)]
    except OSError:
        return None


def _encode(cmd, out):
    tmp = out + ".tmp.mp4"
    r = run(cmd + ["-f", "mp4", tmp])
    if r.returncode != 0 or not os.path.exists(tmp):
        try:
            os.remove(tmp)
        except OSError:
            pass
        return r.stderr.strip()[-600:] or "ffmpeg gagal"
    os.replace(tmp, out)
    return None


def shot_geometry(rc, st, s, c, w, h):
    """Parameter framing satu shot (dalam piksel sequence), sama dengan yang ditulis ke XML."""
    framing = str(rc["sequence"].get("framing", "fill")).lower()
    sc = clip_scale(c.get("width"), c.get("height"), w, h, framing)
    z = s.get("zoom")
    amount = float((rc.get("zoom") or {}).get("amount", 0.08))
    shorts = st.get("extra") is not None
    sx = s.get("subject_x") if shorts else None
    return {"scale": (sc if sc is not None else 100.0) / 100.0, "zoom": z if z in ("in", "out") else None,
            "amount": amount, "subject_x": sx, "center_factor": float(rc["sequence"].get("center_factor", 1.0))}


def _shot_filter(geo, cw, ch, W, H, k, fps, n):
    """filter_complex: footage -> kanvas WxH (scale isi-penuh x zoom, geser ke subjek, sisanya hitam)."""
    base = cw * geo["scale"] * k                      # lebar klip di piksel preview pada zoom 1
    if geo["zoom"]:
        a, b = (1.0, 1.0 + geo["amount"]) if geo["zoom"] == "in" else (1.0 + geo["amount"], 1.0)
        span = max(1, n - 1) / fps
        f = f"({a}+({b - a})*min(1,t/{span:.6f}))"
        sw = f"'max(2,trunc({base:.4f}*{f}/2)*2)'"
        ev = ":eval=frame"
    else:
        sw = str(max(2, int(round(base / 2)) * 2))
        ev = ""
    if geo["subject_x"] is not None:
        # = crop_offset(): geser -(subject_x-0.5)*lebar, dibatasi agar tepi klip tidak masuk frame
        dx = (f"if(gt(w,W+1),{geo['center_factor']}*clip(-({geo['subject_x']}-0.5)*w,-(w-W)/2,(w-W)/2),0)")
        x = f"'(W-w)/2+{dx}'"
    else:
        x = "'(W-w)/2'"
    return (f"[0:v]tpad=stop_mode=clone:stop=-1,fps={fps},scale=w={sw}:h=-2{ev},setsar=1[s];"
            f"color=black:s={W}x{H}:r={fps}[bg];"
            f"[bg][s]overlay=x={x}:y='(H-h)/2':eval=frame:shortest=1,format=yuv420p[v]")


def render_shot(path, start, n, fps, geo, cw, ch, W, H, k, out, gpu=True):
    flt = _shot_filter(geo, cw, ch, W, H, k, fps, n)
    err = None
    for hw in (["-hwaccel", "cuda"], []) if gpu else ([],):
        cmd = [ffmpeg(), "-v", "error", "-y", *hw, "-ss", f"{start:.4f}", "-t", f"{n / fps + 1:.4f}", "-i", path,
               "-filter_complex", flt, "-map", "[v]", "-frames:v", str(n), "-an", "-r", str(fps), *X264]
        err = _encode(cmd, out)
        if not err:
            return None
    return err


def render_gap(n, fps, W, H, text, out):
    vf = "format=yuv420p"
    if text and FONT:
        size = max(14, H // 22)
        vf = (f"drawtext={_font_opt()}text='{_esc(text[:70])}':fontcolor=0xFF8A3D:fontsize={size}:"
              f"x=(w-tw)/2:y=(h-th)/2,format=yuv420p")
    cmd = [ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", f"color=black:s={W}x{H}:r={fps}",
           "-vf", vf, "-frames:v", str(n), "-an", "-r", str(fps), *X264]
    return _encode(cmd, out)


def _out_path(root, rev):
    return os.path.join(root, "preview.mp4") if rev == 1 else os.path.join(root, "revisi", f"rev{rev}", "preview.mp4")


def build(cfg, root, rev=None):
    """Buat preview MP4 untuk versi `rev` (None = terbaru). Hasil path file."""
    from .revisi import load_state
    t0 = time.time()
    st = load_state(root, rev)
    rev = st["rev"]
    rc = st["cfg"]
    P = pcfg({**rc, "preview": {**(rc.get("preview") or {}), **(cfg.get("preview") or {})}})
    clips = st["clips"]
    w, h, fps = resolve_format(rc, list(clips.values()))
    W, H, k = size_for(w, h, int(P["height"]))
    B = XmlBuilder(fps)
    vo_path = rc["project"]["vo"]
    if not os.path.exists(vo_path):
        raise PreviewError(f"file VO tidak ditemukan: {vo_path}")
    vo = probe(vo_path)
    total_f = B.f(vo["duration"])
    cache = os.path.join(root, CACHE)
    os.makedirs(cache, exist_ok=True)
    log(f"\n[Preview] rev{rev} · {W}x{H} @ {fps} fps · {len(st['shots'])} shot · {vo['duration']:.1f} dtk")

    # ---- 1. potongan per shot + celah
    gaps = {}
    for g in (st.get("extra") or {}).get("gaps") or []:
        gaps[B.f(g["rec_in"])] = f"MISSING {g.get('storyboard', '')}: {g.get('need', '')}"
    segs, pos, made, reused, fails = [], 0, 0, 0, []

    def gap(n, text=""):
        nonlocal made, reused
        f = os.path.join(cache, _key({"v": VERSION, "gap": n, "fps": fps, "W": W, "H": H, "t": text}) + ".mp4")
        if not os.path.exists(f):
            err = render_gap(n, fps, W, H, text, f)
            if err:
                raise PreviewError(f"gagal membuat celah hitam: {err}")
            made += 1
        else:
            reused += 1
        segs.append(f)

    shots = sorted([s for s in st["shots"]], key=lambda s: s["rec_in"])
    for idx, s in enumerate(shots):
        rin, rout = B.f(s["rec_in"]), min(B.f(s["rec_out"]), total_f)
        if rin < pos:
            rin = pos
        if rout <= rin:
            continue
        if rin > pos:
            gap(rin - pos, gaps.get(pos, ""))
        n = rout - rin
        c = clips.get(s["clip"]) or {}
        sin = B.f(s["src_in"])
        sin = max(0, min(sin, B.f(c.get("duration", 0)) - n))
        geo = shot_geometry(rc, st, s, c, w, h)
        key = {"v": VERSION, "p": os.path.normcase(os.path.abspath(s["path"])), "st": _stamp(s["path"]),
               "sin": sin, "n": n, "fps": fps, "W": W, "H": H, "seq": [w, h], "geo": geo,
               "cw": c.get("width"), "ch": c.get("height")}
        f = os.path.join(cache, _key(key) + ".mp4")
        if os.path.exists(f):
            reused += 1
        else:
            log(f"    shot #{idx + 1}/{len(shots)} {os.path.basename(s['path'])} detik {sin / fps:.1f}")
            err = render_shot(s["path"], sin / fps, n, fps, geo, c.get("width") or w, c.get("height") or h,
                              W, H, k, f, P["gpu_decode"]) if os.path.exists(s["path"]) else "file tidak ada"
            if err:
                fails.append(f"shot #{idx + 1} ({os.path.basename(s['path'])}): {err.splitlines()[-1][:160]}")
                f = os.path.join(cache, _key({"v": VERSION, "gap": n, "fps": fps, "W": W, "H": H,
                                              "t": f"shot #{idx + 1} gagal"}) + ".mp4")
                if not os.path.exists(f) and render_gap(n, fps, W, H, f"shot #{idx + 1} gagal dirender", f):
                    raise PreviewError(f"shot #{idx + 1} gagal: {err}")
            made += 1
        segs.append(f)
        pos = rout
    if pos < total_f:
        gap(total_f - pos, gaps.get(pos, ""))
    log(f"    Potongan: {made} dirender, {reused} dari cache")

    # ---- 2. gabung
    work = os.path.join(cache, f"_rev{rev}")
    os.makedirs(work, exist_ok=True)
    lst = os.path.join(work, "concat.txt")
    with open(lst, "w", encoding="utf-8") as fh:
        for f in segs:
            fh.write("file '" + f.replace("\\", "/").replace("'", "'\\''") + "'\n")
    base = os.path.join(work, "base.mp4")
    r = run([ffmpeg(), "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", base])
    if r.returncode != 0:
        raise PreviewError("gagal menggabung potongan: " + r.stderr.strip()[-400:])

    # ---- 3. grafis, transisi, audio, cap
    inputs = ["-i", base, "-i", vo_path]
    fl, v, ni = [], "[0:v]", 2
    gfx = [g for g in st.get("graphics") or [] if g.get("status") != "dibatalkan" and g.get("file")
           and os.path.exists(g["file"])]
    order = {None: 0, "chapter": 1, "battery_hud": 2}
    gfx.sort(key=lambda g: (order.get(g["type"] if g.get("persistent") else None, 0), g["start_frame"]))
    for j, g in enumerate(gfx):
        a, b = g["start_frame"] / fps, g["end_frame"] / fps
        inputs += ["-i", g["file"]]
        fl.append(f"[{ni}:v]trim=duration={b - a:.4f},setpts=PTS-STARTPTS+{a:.4f}/TB,scale={W}:{H},"
                  f"format=yuva420p[g{j}]")
        fl.append(f"{v}[g{j}]overlay=eof_action=pass:enable='between(t,{a:.4f},{b:.4f})'[vg{j}]")
        v, ni = f"[vg{j}]", ni + 1
    caps = [c for c in st.get("captions") or [] if c.get("file") and os.path.exists(c["file"])]
    for j, g in enumerate(caps):
        a, b = g["start_frame"] / fps, g["end_frame"] / fps
        inputs += ["-i", g["file"]]
        fl.append(f"[{ni}:v]trim=duration={b - a:.4f},setpts=PTS-STARTPTS+{a:.4f}/TB,scale={W}:{H},"
                  f"format=yuva420p[c{j}]")
        fl.append(f"{v}[c{j}]overlay=eof_action=pass:enable='between(t,{a:.4f},{b:.4f})'[vc{j}]")
        v, ni = f"[vc{j}]", ni + 1
    trans = [x for x in st.get("transitions") or [] if os.path.exists(x.get("file", ""))]
    for j, x in enumerate(trans):
        a, b = float(x["start"]), float(x["end"])
        if b <= a:
            continue
        inputs += ["-i", x["file"]]
        fl.append(f"[{ni}:v]trim=start={float(x.get('src_in') or 0):.4f}:duration={b - a:.4f},"
                  f"setpts=PTS-STARTPTS+{a:.4f}/TB,scale={W}:{H}:force_original_aspect_ratio=increase,"
                  f"crop={W}:{H},format=yuva420p[t{j}]")
        fl.append(f"{v}[t{j}]overlay=eof_action=pass:enable='between(t,{a:.4f},{b:.4f})'[vt{j}]")
        v, ni = f"[vt{j}]", ni + 1
    if P["label"] and FONT:
        size = max(12, H // 30)
        fl.append(f"{v}drawtext={_font_opt()}text='PREVIEW rev{rev}':fontcolor=white@0.55:fontsize={size}:"
                  f"box=1:boxcolor=black@0.35:boxborderw=6:x=w-tw-{size}:y={size}[vl]")
        v = "[vl]"
    fl.append(f"{v}format=yuv420p[vout]")
    from .sfx import expand as _sfx_expand
    sfx = _sfx_expand([x["sfx"] for x in list(trans) + list(gfx)
                       if x.get("sfx") and os.path.exists(x["sfx"].get("file", ""))])
    a_lab = ["[vo]"]
    fl.append(f"[1:a]aformat=sample_rates=48000:channel_layouts=stereo,atrim=duration={total_f / fps:.4f}[vo]")
    for j, x in enumerate(sfx):
        a, b = float(x["start"]), float(x["end"])
        if b <= a:
            continue
        inputs += ["-i", x["file"]]
        ms = int(round(a * 1000))
        fl.append(f"[{ni}:a]atrim=start={float(x.get('src_in') or 0):.4f}:duration={b - a:.4f},asetpts=PTS-STARTPTS,"
                  f"aformat=sample_rates=48000:channel_layouts=stereo,volume={float(x.get('gain_db') or 0):.2f}dB,"
                  f"adelay={ms}|{ms}[s{j}]")
        a_lab.append(f"[s{j}]")
        ni += 1
    if len(a_lab) > 1:
        fl.append("".join(a_lab) + f"amix=inputs={len(a_lab)}:normalize=0:duration=first[aout]")
    else:
        fl.append("[vo]anull[aout]")
    script = os.path.join(work, "filter.txt")
    with open(script, "w", encoding="utf-8") as fh:
        fh.write(";\n".join(fl))
    out = _out_path(root, rev)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    log(f"    Menumpuk {len(gfx)} grafis, {len(trans)} transisi, {len(sfx)} SFX + VO...")
    cmd = [ffmpeg(), "-v", "error", "-y", *inputs, "-/filter_complex", script, "-map", "[vout]",
           "-map", "[aout]", "-frames:v", str(total_f), "-r", str(fps), *X264, "-c:a", "aac", "-b:a", "128k",
           "-movflags", "+faststart"]
    err = _encode(cmd, out)
    if err:
        raise PreviewError("gagal merakit preview: " + err)
    for f in fails:
        warn(f)
    add_to_report(os.path.join(os.path.dirname(out), "laporan.html"), rev, W, H)
    log(f"    Preview: {out}  ({time.time() - t0:.0f} dtk)")
    return out


MARK_A, MARK_B = "<!--autocut-preview-->", "<!--/autocut-preview-->"


def add_to_report(report, rev, W, H):
    """Pemutar preview.mp4 di bagian atas laporan.html (di folder yang sama). Dibuat ulang kalau sudah ada."""
    if not os.path.exists(report):
        return
    with open(report, "r", encoding="utf-8") as f:
        s = f.read()
    if MARK_A in s and MARK_B in s:
        s = s[:s.index(MARK_A)] + s[s.index(MARK_B) + len(MARK_B):]
    mh = "70vh" if H > W else "60vh"
    block = (f'{MARK_A}<div style="margin:10px 0 18px"><video src="preview.mp4" controls '
             f'preload="metadata" style="max-width:100%;max-height:{mh};background:#000;border-radius:8px"></video>'
             f'<div style="font-size:12px;color:#888">Preview rev{rev} (perkiraan, 540p) — warna & efek dicek di '
             f'Premiere.</div></div>{MARK_B}')
    i = s.find("</h1>")
    if i < 0:
        return
    s = s[:i + 5] + block + s[i + 5:]
    with open(report, "w", encoding="utf-8") as f:
        f.write(s)


def auto_after(cfg, root, rev=None):
    """preview.auto (default mati): buat preview setelah proses/revisi. Gagal = peringatan, hasil lain tetap."""
    if not pcfg(cfg)["auto"]:
        return None
    try:
        return build(cfg, root, rev)
    except Exception as e:                      # preview tidak boleh menggagalkan XML yang sudah jadi
        warn(f"Preview otomatis gagal: {e}")
        return None


def cli(cfg, rev=None):
    root = cfg["project"]["output_dir"]
    try:
        path = build(cfg, root, rev)
    except PreviewError as e:
        raise SystemExit(f"[X] Preview gagal: {e}")
    log("\nPREVIEW SELESAI")
    log(f"  File: {path}")
    return path

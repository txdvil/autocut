"""Tulis timeline sebagai Final Cut Pro 7 XML (xmeml v4) yang bisa di-import Premiere (File > Import)."""
import os
import random
import uuid
from collections import Counter
from urllib.parse import quote
from xml.etree import ElementTree as ET

from .config import out_path
from .media import probe
from .util import log

STD_RATES = [23.976, 24, 25, 29.97, 30, 47.952, 48, 50, 59.94, 60]


def _snap_fps(f):
    if not f:
        return 30.0
    return min(STD_RATES, key=lambda r: abs(r - f))


def _rate_el(parent, fps):
    r = ET.SubElement(parent, "rate")
    tb = int(round(fps))
    ET.SubElement(r, "timebase").text = str(tb)
    ET.SubElement(r, "ntsc").text = "TRUE" if abs(fps - tb) > 0.001 else "FALSE"
    return r


def _sub(parent, tag, text=None):
    e = ET.SubElement(parent, tag)
    if text is not None:
        e.text = str(text)
    return e


def pathurl(path):
    p = os.path.abspath(path).replace("\\", "/")
    if not p.startswith("/"):
        p = "/" + p                      # C:/x -> /C:/x
    return "file://localhost" + quote(p, safe="/")


class XmlBuilder:
    def __init__(self, fps):
        self.fps = fps
        self.files = {}
        self.n_clip = 0

    def f(self, seconds):
        return int(round(seconds * self.fps))

    def file_el(self, parent, path, info):
        if path in self.files:
            ET.SubElement(parent, "file", id=self.files[path])
            return
        fid = f"file-{len(self.files) + 1}"
        self.files[path] = fid
        fe = ET.SubElement(parent, "file", id=fid)
        _sub(fe, "name", os.path.basename(path))
        _sub(fe, "pathurl", pathurl(path))
        _rate_el(fe, self.fps)
        _sub(fe, "duration", self.f(info["duration"]))
        tc = _sub(fe, "timecode")
        _rate_el(tc, self.fps)
        _sub(tc, "string", "00:00:00:00")
        _sub(tc, "frame", 0)
        _sub(tc, "displayformat", "NDF")
        media = _sub(fe, "media")
        if info.get("has_video", True) and info.get("width"):
            sc = _sub(_sub(media, "video"), "samplecharacteristics")
            _rate_el(sc, self.fps)
            _sub(sc, "width", info["width"])
            _sub(sc, "height", info["height"])
            _sub(sc, "anamorphic", "FALSE")
            _sub(sc, "pixelaspectratio", "square")
            _sub(sc, "fielddominance", "none")
        if info.get("has_audio", True):
            au = _sub(media, "audio")
            sc = _sub(au, "samplecharacteristics")
            _sub(sc, "depth", 16)
            _sub(sc, "samplerate", info.get("sample_rate", 48000))
            _sub(au, "channelcount", info.get("channels", 2))

    def clipitem(self, track, path, info, rec_in_f, rec_out_f, src_in_f, name=None, audio=False):
        self.n_clip += 1
        ci = ET.SubElement(track, "clipitem", id=f"clipitem-{self.n_clip}")
        _sub(ci, "masterclipid", f"masterclip-{self.files.get(path, 'new')}")
        _sub(ci, "name", name or os.path.basename(path))
        _sub(ci, "enabled", "TRUE")
        _sub(ci, "duration", self.f(info["duration"]))
        _rate_el(ci, self.fps)
        _sub(ci, "start", rec_in_f)
        _sub(ci, "end", rec_out_f)
        _sub(ci, "in", src_in_f)
        _sub(ci, "out", src_in_f + (rec_out_f - rec_in_f))
        self.file_el(ci, path, info)
        ci.find("masterclipid").text = f"masterclip-{self.files[path]}"
        if audio:
            st = _sub(ci, "sourcetrack")
            _sub(st, "mediatype", "audio")
            _sub(st, "trackindex", 1)
        return ci


PRESETS = {
    "auto": None,
    "h1080": (1920, 1080), "h4k": (3840, 2160), "h720": (1280, 720),
    "v1080": (1080, 1920), "v4k": (2160, 3840),
    "sq1080": (1080, 1080), "p45": (1080, 1350),
}


def add_motion(ci, scale, center=(0.0, 0.0), keys=None, center_keys=None):
    """Efek Motion (Basic Motion) agar klip mengisi/muat di frame sequence.
    keys: [(frame_sumber, scale), ...] untuk scale berkeyframe (efek zoom pelan). <when> keyframe
    FCP7 XML memakai frame SUMBER (rentang <in>..<out> klip), sama seperti ekspor Premiere."""
    flt = _sub(ci, "filter")
    ef = _sub(flt, "effect")
    _sub(ef, "name", "Basic Motion")
    _sub(ef, "effectid", "basic")
    _sub(ef, "effectcategory", "motion")
    _sub(ef, "effecttype", "motion")
    _sub(ef, "mediatype", "video")
    p = _sub(ef, "parameter", None)
    p.set("authoringApp", "PremierePro")
    _sub(p, "parameterid", "scale")
    _sub(p, "name", "Scale")
    _sub(p, "valuemin", 0)
    _sub(p, "valuemax", 10000)
    _sub(p, "value", f"{scale:.3f}")
    for when, val in keys or []:
        kf = _sub(p, "keyframe")
        _sub(kf, "when", int(when))
        _sub(kf, "value", f"{val:.3f}")
    p = _sub(ef, "parameter", None)
    p.set("authoringApp", "PremierePro")
    _sub(p, "parameterid", "center")
    _sub(p, "name", "Center")
    v = _sub(p, "value")
    _sub(v, "horiz", center[0])
    _sub(v, "vert", center[1])
    for when, (hz, vt) in center_keys or []:
        kf = _sub(p, "keyframe")
        _sub(kf, "when", int(when))
        v = _sub(kf, "value")
        _sub(v, "horiz", hz)
        _sub(v, "vert", vt)


def clip_scale(cw, ch, sw, sh, framing):
    if not cw or not ch or framing == "none":
        return None
    f = max(sw / cw, sh / ch) if framing == "fill" else min(sw / cw, sh / ch)
    return f * 100.0


def resolve_format(cfg, clips):
    """Tentukan (lebar, tinggi, fps) sequence dari preset/config, atau dari mayoritas footage."""
    seq = cfg["sequence"]
    fps = seq.get("fps", "auto")
    if str(fps).lower() == "auto":
        fps = Counter(_snap_fps(c.get("fps")) for c in clips).most_common(1)[0][0] if clips else 30.0
    fps = _snap_fps(float(fps))
    preset = str(seq.get("preset", "auto")).lower()
    if PRESETS.get(preset):
        return PRESETS[preset][0], PRESETS[preset][1], fps
    if str(seq.get("width")).lower() != "auto" and str(seq.get("height")).lower() != "auto":
        return int(seq["width"]), int(seq["height"]), fps
    w, h = Counter((c["width"], c["height"]) for c in clips).most_common(1)[0][0] if clips else (1920, 1080)
    standard = {(1920, 1080), (3840, 2160), (1080, 1920), (2160, 3840), (1280, 720), (2560, 1440)}
    if (w, h) not in standard:
        portrait = h > w
        w, h = (3840, 2160) if max(w, h) >= 3800 else (1920, 1080)
        if portrait:
            w, h = h, w
    return w, h, fps


def crop_offset(cw, ch, sw, sh, scale_pct, subject_x):
    """Nilai 'center.horiz' Basic Motion supaya subjek berada di tengah frame sequence.

    Premiere membaca center.horiz sebagai fraksi LEBAR KLIP SUMBER (bukan lebar sequence):
        horiz = geser_piksel_di_sequence / lebar_sumber = (0.5 - subject_x) * scale
    (terverifikasi: klip 4K di sequence 1080x1920 dengan rumus lama bergeser 3840/1080 = 3,56x terlalu jauh).
    Geseran dibatasi supaya frame tetap penuh (tidak ada garis hitam di tepi).
    """
    if subject_x is None or not cw or scale_pct is None:
        return 0.0
    s = scale_pct / 100.0
    ws = cw * s                                  # lebar klip setelah di-scale (piksel sequence)
    if ws <= sw + 1:
        return 0.0
    dx = -(subject_x - 0.5) * ws                 # geser dalam piksel sequence
    lim = (ws - sw) / 2.0                        # geser maksimal sebelum tepi klip masuk frame
    dx = max(-lim, min(lim, dx))
    return dx / cw                               # -> fraksi lebar sumber


def pick_zoom(cfg, shots, fps):
    """Pilih acak sebagian shot untuk efek zoom in / zoom out pelan sepanjang durasi potongan.
    Hasil: {index_shot: "in" | "out"}. Acak tapi bisa diulang (seed dari nama sequence),
    dan sebisa mungkin tidak dua shot berturut-turut."""
    z = cfg.get("zoom") or {}
    if not z.get("enabled"):
        return {}
    min_len = float(z.get("min_sec", 1.0))
    ok = [i for i, s in enumerate(shots) if s["rec_out"] - s["rec_in"] >= min_len]
    if not ok:
        return {}
    ratio = min(max(float(z.get("ratio", 0.3)), 0.0), 1.0)
    want = max(1, round(len(ok) * ratio)) if ratio > 0 else 0
    seed = z.get("seed")
    rng = random.Random(seed if seed not in (None, "") else
                        f"{cfg['project'].get('sequence_name') or 'AutoCut'}|{len(shots)}")
    order = ok[:]
    rng.shuffle(order)
    chosen = []
    for i in order:                     # lapis 1: tanpa tetangga
        if len(chosen) < want and all(abs(i - j) > 1 for j in chosen):
            chosen.append(i)
    for i in order:                     # lapis 2: kalau rasio tinggi, tetangga boleh
        if len(chosen) < want and i not in chosen:
            chosen.append(i)
    mode = str(z.get("direction", "random")).lower()
    return {i: (mode if mode in ("in", "out") else rng.choice(("in", "out"))) for i in sorted(chosen)}


def zoom_keys(base, direction, sin, length_f, amount):
    """Keyframe scale linear dari awal s/d akhir potongan. Tidak pernah di bawah skala dasar
    (isi-penuh), jadi tidak muncul garis hitam; zoom out = mulai lebih besar lalu kembali ke dasar."""
    big = base * (1.0 + amount)
    a, b = (base, big) if direction == "in" else (big, base)
    return [(sin, a), (sin + max(1, length_f - 1), b)]


def graphic_track(B, video, graphics, track_no, w, h):
    """Grafis (ProRes 4444 + alpha, seukuran sequence) di track `track_no` (1 = B-roll, default 2 = V2).
    Grafis yang menetap (video panjang) dapat track sendiri per tipe di atasnya: chapter V3, battery_hud V4
    (atau V3 kalau tidak ada chapter), supaya tidak bertumpuk. Track kosong di antaranya dibuat supaya nomor
    track sesuai. Tanpa efek Motion/zoom."""
    tracks = video.findall("track")
    lanes = [t for t in ("chapter", "battery_hud") if any(g.get("persistent") and g["type"] == t for g in graphics)]
    while len(tracks) < track_no + len(lanes):
        tr = _sub(video, "track")
        tracks.append(tr)
    for g in sorted(graphics, key=lambda x: x["start_frame"]):
        tr = tracks[track_no + lanes.index(g["type"]) if g.get("persistent") else track_no - 1]
        n = g["end_frame"] - g["start_frame"]
        info = {"duration": n / B.fps, "width": w, "height": h, "has_video": True, "has_audio": False}
        ci = B.clipitem(tr, g["file"], info, g["start_frame"], g["end_frame"], 0, name=g["clip"])
        _sub(ci, "alphatype", "straight")
    for t in tracks[1:]:
        if t.find("enabled") is None:
            _sub(t, "enabled", "TRUE")
            _sub(t, "locked", "FALSE")


def transition_track(B, video, items, w, h):
    """Transisi (video ber-alpha dari folder aset) di track baru paling atas. Isi-penuh ke sequence."""
    tr = _sub(video, "track")
    for x in items:
        a = x["asset"]
        info = {"duration": a["duration"], "width": a["width"], "height": a["height"],
                "has_video": True, "has_audio": False}
        rin, rout = B.f(x["start"]), B.f(x["end"])
        if rout <= rin:
            continue
        ci = B.clipitem(tr, x["file"], info, rin, rout, B.f(x["src_in"]), name=os.path.basename(x["file"]))
        _sub(ci, "alphatype", "straight")
        sc = clip_scale(a["width"], a["height"], w, h, "fill")
        if sc is not None and abs(sc - 100) > 0.05:
            add_motion(ci, sc)
    _sub(tr, "enabled", "TRUE")
    _sub(tr, "locked", "FALSE")
    return len(video.findall("track"))


def audio_level(ci, gain_db):
    """Volume klip audio (Audio Levels, nilai linear: 1 = 0 dB)."""
    flt = _sub(ci, "filter")
    ef = _sub(flt, "effect")
    _sub(ef, "name", "Audio Levels")
    _sub(ef, "effectid", "audiolevels")
    _sub(ef, "effectcategory", "audiolevels")
    _sub(ef, "effecttype", "audiolevels")
    _sub(ef, "mediatype", "audio")
    p = _sub(ef, "parameter")
    _sub(p, "parameterid", "level")
    _sub(p, "name", "Level")
    _sub(p, "valuemin", 0)
    _sub(p, "valuemax", 3.98109)
    _sub(p, "value", f"{10 ** (gain_db / 20):.5f}")


def sfx_tracks(B, audio, items):
    """SFX di track audio baru (sesedikit mungkin, tanpa tumpang tindih). Hasil: jumlah track."""
    from .sfx import tracks
    lanes = tracks(items)
    for lane in lanes:
        tr = _sub(audio, "track")
        for s in lane:
            i = s["info"]
            info = {"duration": i["duration"], "has_video": False, "has_audio": True,
                    "sample_rate": i.get("sample_rate", 48000), "channels": i.get("channels", 2)}
            rin, rout = B.f(s["start"]), B.f(s["end"])
            if rout <= rin:
                continue
            ci = B.clipitem(tr, s["file"], info, rin, rout, B.f(s["src_in"]), audio=True)
            audio_level(ci, s["gain_db"])
        _sub(tr, "enabled", "TRUE")
        _sub(tr, "locked", "FALSE")
    return len(lanes)


def caption_track(B, video, items, w, h):
    """Subtitle per kata (ProRes 4444 + alpha, seukuran sequence) di track baru di atas grafis."""
    tr = _sub(video, "track")
    for x in sorted(items, key=lambda x: x["start_frame"]):
        n = x["end_frame"] - x["start_frame"]
        info = {"duration": n / B.fps, "width": w, "height": h, "has_video": True, "has_audio": False}
        ci = B.clipitem(tr, x["file"], info, x["start_frame"], x["end_frame"], 0, name=x["clip"])
        _sub(ci, "alphatype", "straight")
    _sub(tr, "enabled", "TRUE")
    _sub(tr, "locked", "FALSE")
    return len(video.findall("track"))


def export(cfg, shots, clipmap, transcript, beats, extra=None, graphics=None, transitions=None, zooms=None,
           captions=None):
    """zooms: {index shot: arah} untuk memakai pilihan zoom tersimpan (revisi); None = dipilih pick_zoom."""
    seq = cfg["sequence"]
    w, h, fps = resolve_format(cfg, list(clipmap.values()))
    framing = str(seq.get("framing", "fill")).lower()
    vo_path = cfg["project"]["vo"]
    vo = probe(vo_path)
    vo["has_video"] = False
    B = XmlBuilder(fps)
    total_f = B.f(vo["duration"])

    root = ET.Element("xmeml", version="4")
    sq = _sub(root, "sequence", None)
    sq.set("id", "sequence-1")
    _sub(sq, "uuid", str(uuid.uuid4()))
    _sub(sq, "duration", total_f)
    _rate_el(sq, fps)
    _sub(sq, "name", cfg["project"].get("sequence_name") or "AutoCut")
    media = _sub(sq, "media")

    # ---- video
    video = _sub(media, "video")
    fmt = _sub(_sub(video, "format"), "samplecharacteristics")
    _rate_el(fmt, fps)
    _sub(fmt, "width", w)
    _sub(fmt, "height", h)
    _sub(fmt, "anamorphic", "FALSE")
    _sub(fmt, "pixelaspectratio", "square")
    _sub(fmt, "fielddominance", "none")
    v1 = _sub(video, "track")
    broll_audio = []
    zooms = pick_zoom(cfg, shots, fps) if zooms is None else zooms
    amount = float((cfg.get("zoom") or {}).get("amount", 0.08))
    for idx, s in enumerate(shots):
        c = clipmap[s["clip"]]
        info = {**c, "has_video": True}
        rin, rout = B.f(s["rec_in"]), B.f(s["rec_out"])
        if rout <= rin:
            continue
        sin = B.f(s["src_in"])
        max_in = B.f(c["duration"]) - (rout - rin)
        sin = max(0, min(sin, max_in))
        ci = B.clipitem(v1, s["path"], info, rin, rout, sin)
        sc = clip_scale(c.get("width"), c.get("height"), w, h, framing)
        keys = None
        if idx in zooms:
            s["zoom"] = zooms[idx]
            keys = zoom_keys(sc if sc is not None else 100.0, zooms[idx], sin, rout - rin, amount)
        if extra is not None and sc is not None:
            # Mode Shorts: scale isi-penuh + geser horizontal sesuai posisi subjek (crop_x)
            k = float(seq.get("center_factor", 1.0))
            off = crop_offset(c.get("width"), c.get("height"), w, h, sc, s.get("subject_x")) * k
            s["crop_offset"] = round(off, 4)
            ckeys = None
            if keys and abs(off) > 1e-6:
                # geser ikut skala supaya subjek tetap di posisi yang sama selama zoom
                ckeys = [(wh, (round(crop_offset(c.get("width"), c.get("height"), w, h, val,
                                                 s.get("subject_x")) * k, 5), 0.0)) for wh, val in keys]
            add_motion(ci, sc, (round(off, 5), 0.0), keys, ckeys)
        elif keys:
            add_motion(ci, sc if sc is not None else 100.0, keys=keys)
        elif sc is not None and abs(sc - 100) > 0.05:
            add_motion(ci, sc)
        if seq.get("include_broll_audio") and c.get("has_audio"):
            broll_audio.append((s["path"], info, rin, rout, sin))
    _sub(v1, "enabled", "TRUE")
    _sub(v1, "locked", "FALSE")
    if graphics:
        no = max(2, int((cfg.get("graphics") or {}).get("track") or 2))
        graphic_track(B, video, graphics, no, w, h)
        npers = sum(1 for g in graphics if g.get("persistent"))
        log(f"    Grafis: {len(graphics) - npers} klip di V{no}" + (f", {npers} menetap di track atasnya" if npers else ""))
    if captions:
        no = caption_track(B, video, captions, w, h)
        log(f"    Subtitle: {len(captions)} klip di V{no}")
    if transitions:
        no = transition_track(B, video, transitions, w, h)
        log(f"    Transisi: {len(transitions)} klip di V{no}")

    # ---- audio
    audio = _sub(media, "audio")
    _sub(audio, "numOutputChannels", 2)
    afmt = _sub(_sub(audio, "format"), "samplecharacteristics")
    _sub(afmt, "depth", 16)
    _sub(afmt, "samplerate", 48000)
    a1 = _sub(audio, "track")
    B.clipitem(a1, vo_path, vo, 0, total_f, 0, audio=True)
    _sub(a1, "enabled", "TRUE")
    _sub(a1, "locked", "FALSE")
    if broll_audio:
        a2 = _sub(audio, "track")
        for path, info, rin, rout, sin in broll_audio:
            B.clipitem(a2, path, info, rin, rout, sin, audio=True)
        _sub(a2, "enabled", "TRUE")
        _sub(a2, "locked", "FALSE")
    from .sfx import expand as _sfx_expand
    sfx_items = _sfx_expand([x["sfx"] for x in list(transitions or []) + list(graphics or []) if x.get("sfx")])
    if sfx_items:
        first = len(audio.findall("track")) + 1
        n = sfx_tracks(B, audio, sfx_items)
        log(f"    SFX: {len(sfx_items)} klip di A{first}" + (f"-A{first + n - 1}" if n > 1 else ""))

    tc = _sub(sq, "timecode")
    _rate_el(tc, fps)
    _sub(tc, "string", "00:00:00:00")
    _sub(tc, "frame", 0)
    _sub(tc, "displayformat", "NDF")

    if extra is not None:
        # Mode Shorts: HANYA marker storyboard + marker MISSING (tanpa marker per beat)
        seen = set()
        for b in beats:
            if b["storyboard"] in seen:
                continue
            seen.add(b["storyboard"])
            mk = _sub(sq, "marker")
            if b.get("graphic"):    # grafis menyala: marker tetap ditulis sebagai cadangan
                from .grafis import marker_text
                _sub(mk, "name", marker_text(b["graphic"], b.get("onscreen_text") or b["storyboard"]))
            else:
                _sub(mk, "name", b.get("onscreen_text") or b["storyboard"])
            _sub(mk, "comment", f"{b['storyboard']}: {b['shot']}")
            _sub(mk, "in", B.f(b["start"]))
            _sub(mk, "out", -1)
        for g in extra.get("gaps", []):
            mk = _sub(sq, "marker")
            _sub(mk, "name", ("MISSING: " if g["must_have"] else "MISSING (opsional): ") + g["need"][:120])
            _sub(mk, "comment", f"{g['storyboard']} / {g['beat']}")
            _sub(mk, "in", B.f(g["rec_in"]))
            _sub(mk, "out", B.f(g["rec_out"]))
    elif seq.get("markers"):
        for b in beats:
            mk = _sub(sq, "marker")
            _sub(mk, "name", b["text"][:60])
            _sub(mk, "comment", b["sentence"])
            _sub(mk, "in", B.f(b["start"]))
            _sub(mk, "out", -1)

    ET.indent(root, space="  ")
    path = out_path(cfg, f"{cfg['project'].get('sequence_name') or 'AutoCut'}.xml")
    with open(path, "wb") as fh:
        fh.write(b'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n')
        fh.write(ET.tostring(root, encoding="utf-8"))
    orient = "vertikal" if h > w else ("kotak" if h == w else "horizontal")
    log(f"    Sequence {w}x{h} ({orient}, framing={framing}) @ {fps} fps, durasi {vo['duration']:.1f} dtk, {len(shots)} shot")
    return path

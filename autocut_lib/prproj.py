"""Pembaca file project Premiere (.prproj = XML yang di-gzip).

Mengambil, untuk tiap sequence:
  - ukuran frame & fps
  - item VO: file audio-only di track audio "VO" (posisi timeline + in-point)
  - item B-roll: file video asli di track video (posisi timeline + in/out di file sumber)
Grafis (.aegraphic/MOGRT), matte, adjustment layer, nested sequence diabaikan.
"""
import collections
import gzip
import os
import xml.etree.ElementTree as ET

TPS = 254016000000  # tick Premiere per detik
VIDEO_EXT = {".mov", ".mp4", ".mxf", ".m4v", ".mts", ".avi", ".mkv", ".insv", ".lrv"}
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".aif", ".aiff"}


def _load(path):
    with open(path, "rb") as f:
        head = f.read(2)
    opener = gzip.open if head == b"\x1f\x8b" else open
    with opener(path, "rb") as f:
        return ET.parse(f).getroot()


class Project:
    def __init__(self, path):
        self.path = path
        self.root = _load(path)
        self.ID = {e.get("ObjectID"): e for e in self.root if e.get("ObjectID")}
        self.UID = {e.get("ObjectUID"): e for e in self.root if e.get("ObjectUID")}

    def ref(self, el):
        if el is None:
            return None
        if el.get("ObjectRef"):
            return self.ID.get(el.get("ObjectRef"))
        if el.get("ObjectURef"):
            return self.UID.get(el.get("ObjectURef"))
        return None

    @staticmethod
    def num(e, path, d=0):
        x = e.find(path)
        try:
            return int(x.text) if x is not None and x.text else d
        except ValueError:
            return d

    def _media(self, clip):
        src = self.ref(clip.find("Clip/Source"))
        if src is None or src.tag in ("VideoSequenceSource", "AudioSequenceSource"):
            return None
        m = self.ref(src.find("MediaSource/Media"))
        if m is None:
            return None
        return {"path": m.findtext("ActualMediaFilePath") or m.findtext("FilePath") or "",
                "rel": m.findtext("RelativePath") or "",
                "title": m.findtext("Title") or "",
                "has_video": m.find("VideoStream") is not None}

    def _items(self, group, ti):
        tracks = group.findall("TrackGroup/Tracks/Track")
        tr = self.ref(tracks[ti])
        out = []
        if tr is None:
            return out
        for x in tr.findall("ClipTrack/ClipItems/TrackItems/TrackItem"):
            it = self.ref(x)
            if it is None:
                continue
            sc = self.ref(it.find("ClipTrackItem/SubClip"))
            cl = self.ref(sc.find("Clip")) if sc is not None else None
            if cl is None:
                continue
            md = self._media(cl)
            if not md:
                continue
            s = self.num(it, "ClipTrackItem/TrackItem/Start") / TPS
            e = self.num(it, "ClipTrackItem/TrackItem/End") / TPS
            i = self.num(cl, "Clip/InPoint") / TPS
            o = self.num(cl, "Clip/OutPoint") / TPS
            if e <= s:
                continue
            out.append({"start": s, "end": e, "src_in": i, "src_out": o if o > i else i + (e - s),
                        "name": sc.findtext("Name") or md["title"], **md})
        return sorted(out, key=lambda r: r["start"])

    def sequences(self):
        res = []
        for seq in [e for e in self.root if e.tag == "Sequence"]:
            name = seq.findtext("Name") or "?"
            groups = [self.ref(g) for g in seq.findall("TrackGroups/TrackGroup/Second")]
            vg = next((g for g in groups if g is not None and g.tag == "VideoTrackGroup"), None)
            ag = next((g for g in groups if g is not None and g.tag == "AudioTrackGroup"), None)
            if vg is None:
                continue
            rect = (vg.findtext("FrameRect") or "0,0,1920,1080").split(",")
            w, h = int(rect[2]) - int(rect[0]), int(rect[3]) - int(rect[1])
            fr = self.num(vg, "TrackGroup/FrameRate")
            fps = round(TPS / fr, 3) if fr else 25.0

            broll = []
            for ti in range(len(vg.findall("TrackGroup/Tracks/Track"))):
                for it in self._items(vg, ti):
                    ext = os.path.splitext(it["path"])[1].lower()
                    if it["has_video"] and ext in VIDEO_EXT:
                        it["track"] = ti + 1
                        broll.append(it)

            vo, vo_track = [], None
            if ag is not None:
                best = None
                for ti in range(len(ag.findall("TrackGroup/Tracks/Track"))):
                    items = [it for it in self._items(ag, ti)
                             if not it["has_video"] and os.path.splitext(it["path"])[1].lower() in AUDIO_EXT]
                    if not items:
                        continue
                    cnt = collections.Counter(it["path"] for it in items)
                    # musik = 1 file diulang-ulang; VO = banyak file berbeda / 1 file panjang tanpa diulang
                    repeat = max(cnt.values())
                    score = len(cnt) * 10 + sum(it["end"] - it["start"] for it in items) / 10 - (repeat - 1) * 15
                    name_hint = " ".join(cnt).lower()
                    if any(k in name_hint for k in ("music", "musik", "loop", "bgm", "beat", "swoosh", "sfx", "transition")):
                        score -= 1000
                    if best is None or score > best[0]:
                        best = (score, ti + 1, items)
                if best and best[0] > 0:
                    vo_track, vo = best[1], best[2]
            res.append({"name": name, "width": w, "height": h, "fps": fps, "broll": broll,
                        "vo": vo, "vo_track": vo_track})
        return res


def resolve_media(it, prproj_path):
    """Cari file media di disk: path asli, lalu relatif terhadap folder project."""
    cands = [it.get("path", "")]
    base = os.path.dirname(prproj_path)
    rel = (it.get("rel") or "").replace("\\", os.sep)
    if rel:
        cands.append(os.path.normpath(os.path.join(base, rel)))
    title = it.get("title") or os.path.basename(it.get("path", "").replace("\\", "/"))
    if title:
        cands.append(os.path.join(base, title))
    for c in cands:
        if c and os.path.exists(c):
            return c
    return None


def find_projects(folder):
    out = []
    for dp, dn, fns in os.walk(folder):
        dn[:] = [d for d in dn if "auto-save" not in d.lower() and "autosave" not in d.lower()
                 and not d.startswith(".") and d != "_autocut_index"]
        for fn in fns:
            if fn.lower().endswith(".prproj") and not fn.startswith("._"):
                out.append(os.path.join(dp, fn))
    return sorted(out)

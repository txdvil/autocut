import json
import os
import shutil
import subprocess
from fractions import Fraction

from .util import die

_FFMPEG = None
_FFPROBE = None
_NO_WINDOW = 0x08000000 if os.name == "nt" else 0  # sembunyikan jendela cmd di Windows


def _find(name):
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    local = os.path.join(here, "bin", name + (".exe" if os.name == "nt" else ""))
    if os.path.exists(local):
        return local
    found = shutil.which(name)
    if not found:
        die(f"{name} tidak ditemukan. Install FFmpeg (lihat README) atau taruh {name}.exe di folder bin/.")
    return found


def ffmpeg():
    global _FFMPEG
    _FFMPEG = _FFMPEG or _find("ffmpeg")
    return _FFMPEG


def ffprobe():
    global _FFPROBE
    _FFPROBE = _FFPROBE or _find("ffprobe")
    return _FFPROBE


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", creationflags=_NO_WINDOW)


def _rate(s):
    try:
        f = Fraction(s)
        return float(f) if f > 0 else 0.0
    except Exception:
        return 0.0


def probe(path):
    r = run([ffprobe(), "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path])
    if r.returncode != 0:
        raise RuntimeError(f"ffprobe gagal untuk {path}: {r.stderr.strip()[:300]}")
    data = json.loads(r.stdout)
    fmt = data.get("format", {})
    info = {"path": path, "duration": float(fmt.get("duration") or 0), "has_video": False,
            "has_audio": False, "fps": 0.0, "width": 0, "height": 0,
            "sample_rate": 48000, "channels": 2}
    for st in data.get("streams", []):
        if st.get("codec_type") == "video" and not info["has_video"]:
            if st.get("disposition", {}).get("attached_pic"):
                continue  # cover art mp3, bukan video
            info["has_video"] = True
            info["width"] = int(st.get("width") or 0)
            info["height"] = int(st.get("height") or 0)
            info["fps"] = _rate(st.get("avg_frame_rate")) or _rate(st.get("r_frame_rate"))
            if st.get("duration") and not info["duration"]:
                info["duration"] = float(st["duration"])
            rot = 0
            for sd in st.get("side_data_list", []) or []:
                if "rotation" in sd:
                    rot = int(sd["rotation"])
            rot = int(st.get("tags", {}).get("rotate", rot) or 0)
            if abs(rot) in (90, 270):
                info["width"], info["height"] = info["height"], info["width"]
        elif st.get("codec_type") == "audio" and not info["has_audio"]:
            info["has_audio"] = True
            info["sample_rate"] = int(st.get("sample_rate") or 48000)
            info["channels"] = int(st.get("channels") or 2)
    return info


def extract_frame(path, t, out_jpg, width=640):
    os.makedirs(os.path.dirname(out_jpg), exist_ok=True)
    r = run([ffmpeg(), "-y", "-v", "error", "-ss", f"{t:.3f}", "-i", path, "-frames:v", "1",
             "-vf", f"scale={int(width)}:-2", "-q:v", "4", out_jpg])
    return r.returncode == 0 and os.path.exists(out_jpg) and os.path.getsize(out_jpg) > 0


def detect_cuts(path, threshold=0.3):
    """Cari titik cut (detik) dengan deteksi perubahan scene FFmpeg."""
    import re
    r = run([ffmpeg(), "-hide_banner", "-nostdin", "-i", path, "-an", "-sn",
             "-vf", f"scale=320:-2,select='gt(scene,{threshold})',showinfo", "-f", "null", "-"])
    return sorted(float(m) for m in re.findall(r"pts_time:([0-9.]+)", r.stderr))

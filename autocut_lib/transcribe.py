"""Transkrip VO -> daftar kata dengan timestamp.

Output: {"duration": float, "words": [{"w": "kata", "s": 0.12, "e": 0.40}, ...]}
"""
import os

import requests

from .config import out_path
from .media import probe
from .util import die, log, read_json, write_json


def _load_audio(path, sr=16000):
    """Decode audio ke float32 mono 16 kHz lewat FFmpeg (tidak tergantung PyAV)."""
    import subprocess

    import numpy as np

    from .media import _NO_WINDOW, ffmpeg
    r = subprocess.run([ffmpeg(), "-nostdin", "-v", "error", "-i", path, "-f", "s16le", "-ac", "1",
                        "-ar", str(sr), "-"], capture_output=True, creationflags=_NO_WINDOW)
    if r.returncode != 0 or not r.stdout:
        die(f"FFmpeg gagal membaca VO: {r.stderr.decode('utf-8', 'replace')[:300]}")
    return np.frombuffer(r.stdout, np.int16).astype(np.float32) / 32768.0


def _add_cuda_dlls():
    """Windows: pakai DLL CUDA dari paket pip nvidia-cublas-cu12 / nvidia-cudnn-cu12 (install-gpu.bat)."""
    if os.name != "nt":
        return
    import site
    import sys
    roots = list(getattr(site, "getsitepackages", lambda: [])()) + [site.getusersitepackages()] + sys.path
    for r in roots:
        nv = os.path.join(r, "nvidia")
        if not os.path.isdir(nv):
            continue
        for sub in os.listdir(nv):
            b = os.path.join(nv, sub, "bin")
            if os.path.isdir(b):
                try:
                    os.add_dll_directory(b)
                except Exception:
                    pass
                os.environ["PATH"] = b + os.pathsep + os.environ.get("PATH", "")


_MODELS = {}


def _local(cfg, vo, model_name=None):
    _add_cuda_dlls()
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        die("faster-whisper belum terinstall. Jalankan install.bat, atau set transcribe.engine: openai")
    t = cfg["transcribe"]
    device = t.get("device", "auto")
    compute = "int8"
    if device in ("auto", "cuda"):
        try:
            import ctranslate2
            if ctranslate2.get_cuda_device_count() > 0:
                device, compute = "cuda", "float16"
            else:
                device = "cpu"
        except Exception:
            device = "cpu"
    name = model_name or t["model"]
    audio = _load_audio(vo)
    if name in _MODELS:
        model, device = _MODELS[name]
    else:
        log(f"    Whisper lokal: model={name} device={device} (download model otomatis saat pertama kali)")
    try:
        if name not in _MODELS:
            model = WhisperModel(name, device=device, compute_type=compute)
    except Exception as e:
        if device != "cuda":
            raise
        log(f"    [!] GPU gagal dipakai ({e.__class__.__name__}: {str(e)[:120]}), pindah ke CPU")
        device = "cpu"
        model = WhisperModel(name, device="cpu", compute_type="int8")
    _MODELS[name] = (model, device)
    try:
        segments, _ = model.transcribe(audio, language=t.get("language") or None, word_timestamps=True,
                                       vad_filter=False, beam_size=5)
        segments = list(segments)
    except Exception as e:
        if device != "cuda":
            raise
        # biasanya DLL cuBLAS/cuDNN belum ada -> pakai CPU saja
        log(f"    [!] GPU error ({str(e)[:120]}), ulang dengan CPU")
        log("        (supaya lebih cepat: jalankan install-gpu.bat sekali)")
        model = WhisperModel(name, device="cpu", compute_type="int8")
        _MODELS[name] = (model, "cpu")
        segments, _ = model.transcribe(audio, language=t.get("language") or None, word_timestamps=True,
                                       vad_filter=False, beam_size=5)
        segments = list(segments)
    words = []
    for seg in segments:
        for w in seg.words or []:
            words.append({"w": w.word.strip(), "s": round(w.start, 3), "e": round(w.end, 3)})
    return words


def _openai(cfg, vo):
    key = cfg["api_keys"].get("openai")
    if not key:
        die("transcribe.engine=openai butuh api_keys.openai")
    log("    Transkrip via OpenAI whisper-1")
    with open(vo, "rb") as f:
        r = requests.post("https://api.openai.com/v1/audio/transcriptions",
                          headers={"Authorization": f"Bearer {key}"},
                          data={"model": "whisper-1", "response_format": "verbose_json",
                                "timestamp_granularities[]": "word",
                                "language": cfg["transcribe"].get("language") or ""},
                          files={"file": (os.path.basename(vo), f)}, timeout=600)
    if r.status_code >= 400:
        die(f"OpenAI transcribe error {r.status_code}: {r.text[:300]}")
    return [{"w": w["word"].strip(), "s": round(w["start"], 3), "e": round(w["end"], 3)}
            for w in r.json().get("words", [])]


def transcribe(cfg, force=False):
    path = out_path(cfg, "transcript.json")
    vo = cfg["project"]["vo"]
    if not os.path.exists(vo):
        die(f"File VO tidak ditemukan: {vo}")
    cached = read_json(path)
    stamp = [os.path.getsize(vo), int(os.path.getmtime(vo))]
    if cached and not force and cached.get("stamp") == stamp:
        log(f"    Pakai transkrip tersimpan ({len(cached['words'])} kata)")
        return cached

    info = probe(vo)
    engine = cfg["transcribe"]["engine"]
    if engine == "json":
        data = read_json(cfg["transcribe"]["json_path"])
        if not data:
            die("transcribe.json_path tidak ditemukan")
        words = data["words"]
    elif engine == "openai":
        words = _openai(cfg, vo)
    else:
        words = _local(cfg, vo)
    if not words:
        die("Transkrip kosong - cek file VO")
    result = {"vo": vo, "stamp": stamp, "duration": info["duration"], "words": words,
              "text": " ".join(w["w"] for w in words)}
    write_json(path, result)
    log(f"    {len(words)} kata, durasi VO {info['duration']:.1f} dtk")
    return result

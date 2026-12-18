import copy
import os
import re

import yaml

from .util import die

DEFAULTS = {
    "project": {
        "vo": "",
        "script": "",
        "footage_dir": "",
        "footage_dirs": [],
        "output_dir": "",
        "sequence_name": "AutoCut",
        "topic": "",
        "storyboard": "",    # storyboard.json -> Mode Shorts (kosong = mode video panjang)
        "template": "",      # full | intro | unboxing | desain | display | kamera | cpu | gaming | baterai | software | harga | shorts
    },
    "sequence": {
        "preset": "auto",     # auto | h1080 | h4k | v1080 | v4k | sq1080 | p45 | custom
        "framing": "fill",    # fill (isi penuh, crop) | fit (muat utuh) | none
        "orientation_match": "prefer",  # prefer (utamakan yg sesuai) | only (hanya yg sesuai) | any
        "fps": "auto",
        "width": "auto",
        "height": "auto",
        "min_shot": 1.5,
        "max_shot": 4.0,
        "include_broll_audio": False,
        "allow_reuse": False,
        "min_usability": 0.45,   # 0-1, makin tinggi makin ketat menolak bagian goyang/blur
        "markers": True,
    },
    # efek zoom in / zoom out pelan sepanjang durasi potongan, dipasang acak di sebagian klip
    "zoom": {
        "enabled": False,
        "ratio": 0.3,        # bagian klip yang diberi zoom (0.3 = kira-kira 3 dari 10)
        "amount": 0.08,      # besar zoom dari awal ke akhir potongan (0.08 = 8%)
        "direction": "random",  # random | in | out
        "min_sec": 1.0,      # potongan lebih pendek dari ini tidak diberi zoom
        "seed": "",          # kosong = acak tetap per nama sequence; isi angka lain untuk acakan lain
    },
    # grafis motion graphic (docs/autocut-spec/SPEC-grafis-autocut.md). Default mati: tanpa ini XML & laporan
    # identik dengan v0.9.4 dan onscreen_text storyboard tetap menjadi marker.
    "graphics": {
        "enabled": False,
        "track": 2,              # track video untuk grafis (1 = B-roll)
        "font_display": "Anton",
        "font_text": "Inter",
        "accent": "#FF8A3D",
        "ai_suggest": False,     # usulan grafis oleh AI (spesifikasi bagian 5)
        "keyword_auto_place": False,   # K2: AI vision memilih area kosong + sudut judul keyword per B-roll
        "onscreen_style": "classic",   # onscreen_text -> classic (big_number/pop_text) | keyword (judul K2)
        "font_keyword": "Archivo Black",   # judul keyword (K2); tidak terpasang -> Anton
        "keyword_color": "#FFE81A",
        "danger_color": "#E8262B",
        "danger_echo": False,          # K4a: teks raksasa buram di belakang judul keyword merah
        "cta_handle": "",              # K4a: nama akun di atas tombol FOLLOW, mis. "@gwigwicom"
    },
    "transitions": {
        "enabled": False,        # transisi video dari folder aset (lihat autocut_lib/transisi.py)
        "folder": "",            # mis. D:/Video 2026/1 Template Utama Full Review/Aset/transisi
    },
    "sfx": {
        "enabled": False,        # sound effect dari folder aset (lihat autocut_lib/sfx.py)
        "folder": "",            # mis. D:/Video 2026/1 Template Utama Full Review/Aset/sfx
    },
    "captions": {                # K1 subtitle per kata (Mode Shorts), docs/RANCANGAN-kinetik.md
        "enabled": False,
        "style": "word",         # word = 1 kata per tampilan | phrase = maks 3 kata
        "y": 0.56,               # posisi tengah teks (0 = atas, 1 = bawah)
        "size": 0.032,           # tinggi huruf relatif tinggi frame
        "font": "",              # kosong = graphics.font_text (Inter)
        "color": "#FFFFFF",
        "hook": True,            # kata di hook (rules.hook_sec) lebih besar, angka warna aksen
        "hide_during_graphics": True,
        "replace": {},           # ejaan, mis. {"airtel": "itel"}
        "srt": True,             # tulis <sequence>.srt (Captions Premiere)
    },
    "preview": {
        "height": 540,           # sisi pendek preview MP4 (--preview, autocut_lib/preview.py); Shorts = 540x960
        "gpu_decode": True,      # decode footage dengan CUDA, gagal -> CPU
        "label": True,           # cap "PREVIEW revN" di pojok kanan atas
        "auto": False,           # buat preview otomatis setelah proses AutoCut / revisi diterapkan
    },
    "revisi": {
        "learn": False,          # chat revisi: catat klip pengganti sebagai koreksi + saran default (revisi.py)
    },
    "transcribe": {
        "engine": "local",          # local | openai | json
        "model": "medium",
        "language": "id",
        "device": "auto",
        "json_path": "",
    },
    "index": {
        "frame_interval": 2.0,
        "frames_per_request": 6,
        "frame_width": 640,
        "workers": 4,
        "skip_head": 0.3,
        "usability": True,       # ukur goyang/blur & pilih detik yang layak pakai
        "shot_type": False,      # jenis shot per klip (top_down_desk, outdoor, ...) untuk mode Shorts
        "extensions": [".mp4", ".mov", ".m4v", ".mxf", ".mkv", ".avi", ".mts"],
    },
    "ai": {
        "caption": {"provider": "anthropic", "model": "claude-haiku-5-5"},
        "planner": {"provider": "anthropic", "model": "claude-sonnet-5-5"},
        "planner_batch": 80,
    },
    "style": {
        "enabled": True,          # pakai gaya editing yang sudah dipelajari saat memilih shot
        "use_tempo": True,        # durasi shot mengikuti tempo video-video lama
        "youtube": [],            # link channel / video YouTube untuk dipelajari
        "video_dirs": [],         # atau folder berisi video final (mp4)
        "prproj_dirs": [],        # folder berisi project Premiere (.prproj), dicari sampai subfolder
        "max_videos": 30,         # maksimal video per link (terbaru dulu)
        "whisper_model": "small",
        "cut_threshold": 0.3,
        "delete_videos": True,    # hapus file video setelah dipelajari (hemat disk)
        "library_dir": "",
        "cookies_browser": "",    # isi "firefox"/"edge"/"chrome" kalau YouTube minta login ("not a bot")
    },
    # Mode Shorts: grup kata tambahan yang dianggap sepadan (selain bawaan di padanan.py), mis.
    # padanan: [[kunci layar, lock screen, layar terkunci]]
    "padanan": [],
    "defaults": {"footage_dirs": []},   # folder footage yang selalu ikut di proyek baru (📌)
    "active_project": "",
    "api_keys": {
        "anthropic": "",
        "openai": "",
        "gemini": "",
        "ollama_url": "http://localhost:11434",
        # Base URL opsional untuk router pihak ketiga (kosong = API resmi). Contoh Classai:
        # anthropic_url: https://router.classai.id   (model: claude-haiku-5.5 / claude-sonnet-5.5)
        "anthropic_url": "",
        "openai_url": "",
    },
    # USD per 1 juta token [input, output] -- hanya untuk estimasi biaya di log.
    "prices": {
        "claude-haiku-5-5": [0.10, 0.50],
        "claude-sonnet-5-5": [2.00, 10.00],
        "gpt-5-nano": [0.05, 0.40],
        "gpt-5-mini": [0.25, 2.00],
        "gemini-3.6-flash": [0.75, 3.75],
        # Classai Router, tier Prime (kredit dikonversi: 1 miliar kredit = $12,48)
        "claude-haiku-5.5": [0.135, 0.412],
        "claude-sonnet-5.5": [0.329, 1.647],
    },
}

ENV_KEYS = {
    "anthropic": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
    "gemini": "GEMINI_API_KEY",
}


def _merge(base, over):
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _merge(base[k], v)
        else:
            base[k] = v
    return base


def load_config(path, need_project=True):
    if not os.path.exists(path):
        die(f"File config tidak ditemukan: {path}\nSalin config.example.yaml menjadi config.yaml lalu isi.")
    with open(path, "r", encoding="utf-8-sig") as f:
        text = f.read()
    # betulkan tanda kutip dobel hasil paste "Copy as path" ke dalam kutip: ""D:\x"" -> "D:\x"
    text = re.sub(r'(:[ \t]*)"{2,}([^"\n]+?)"+[ \t]*$', r'\1"\2"', text, flags=re.M)
    # izinkan path Windows hasil "Copy as path" ("D:\Folder\file.mp3") di dalam tanda kutip ganda
    text = re.sub(r'"([^"\n]*)"', lambda m: '"' + m.group(1).replace("\\", "/") + '"', text)
    try:
        user = yaml.safe_load(text) or {}
    except yaml.YAMLError as e:
        die(f"config.yaml tidak bisa dibaca (cek tanda kutip/spasi di awal baris):\n{e}")
    cfg = _merge(copy.deepcopy(DEFAULTS), user)

    for name, env in ENV_KEYS.items():
        if not cfg["api_keys"].get(name):
            cfg["api_keys"][name] = os.environ.get(env, "")

    base = os.path.dirname(os.path.abspath(path))

    def resolve(v):
        v = os.path.expanduser(str(v))
        return os.path.abspath(v if os.path.isabs(v) else os.path.join(base, v))

    p = cfg["project"]
    if not need_project:
        if p.get("vo"):
            p["vo"] = resolve(p["vo"])
        if p.get("output_dir"):
            p["output_dir"] = resolve(p["output_dir"])
        elif p.get("vo"):
            p["output_dir"] = os.path.join(os.path.dirname(p["vo"]), "autocut_output")
        sd = cfg["style"]
        sd["video_dirs"] = [resolve(d) for d in sd.get("video_dirs") or [] if str(d).strip()]
        sd["prproj_dirs"] = [resolve(d) for d in sd.get("prproj_dirs") or [] if str(d).strip()]
        if sd.get("library_dir"):
            sd["library_dir"] = resolve(sd["library_dir"])
        return cfg
    if not p.get("vo"):
        die("config: project.vo (file VO) wajib diisi")
    dirs = [d for d in (p.get("footage_dirs") or []) if str(d).strip()]
    if not dirs and p.get("footage_dir"):
        dirs = [p["footage_dir"]]
    if not dirs:
        die("config: folder footage wajib diisi (project.footage_dirs)")
    seen, uniq = set(), []
    for d in dirs:
        r = resolve(d)
        if r.lower() not in seen:
            seen.add(r.lower())
            uniq.append(r)
    p["footage_dirs"] = uniq
    p["footage_dir"] = uniq[0]
    p["vo"] = resolve(p["vo"])
    if p.get("script"):
        p["script"] = resolve(p["script"])
    if p.get("storyboard"):
        p["storyboard"] = resolve(p["storyboard"])
    if not p.get("output_dir"):
        p["output_dir"] = os.path.join(os.path.dirname(p["vo"]), "autocut_output")
    p["output_dir"] = resolve(p["output_dir"])
    sd = cfg["style"]
    sd["video_dirs"] = [resolve(d) for d in sd.get("video_dirs") or [] if str(d).strip()]
    sd["prproj_dirs"] = [resolve(d) for d in sd.get("prproj_dirs") or [] if str(d).strip()]
    if sd.get("library_dir"):
        sd["library_dir"] = resolve(sd["library_dir"])
    t = cfg["transcribe"]
    if t.get("json_path"):
        t["json_path"] = resolve(t["json_path"])
    if (cfg.get("transitions") or {}).get("folder"):
        cfg["transitions"]["folder"] = resolve(cfg["transitions"]["folder"])
    if (cfg.get("sfx") or {}).get("folder"):
        cfg["sfx"]["folder"] = resolve(cfg["sfx"]["folder"])
    os.makedirs(p["output_dir"], exist_ok=True)

    s = cfg["sequence"]
    s["min_shot"] = float(s["min_shot"])
    s["max_shot"] = max(float(s["max_shot"]), s["min_shot"] + 0.5)
    return cfg


def out_path(cfg, name):
    return os.path.join(cfg["project"]["output_dir"], name)

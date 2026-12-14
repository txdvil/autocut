"""Jenis shot per klip (SPEC-grafis bagian 7), opsi `index.shot_type` (default mati).

Tiap klip diklasifikasi SEKALI oleh AI vision dari 3 thumbnail yang sudah ada (awal/tengah/akhir) dan
hasilnya disimpan di entri klip di index.json (`shot_type`), jadi klip lama tidak perlu dianalisis ulang.
Klip yang berubah dianalisis ulang oleh indexer, sehingga entrinya (termasuk shot_type) ikut baru.

Dipakai mode Shorts: katalog AI menyebut tipe klip, skor pembagian klip +0,5 bila tipe klip sama dengan
yang diminta kolom `shot`, dan kotak "Footage yang belum ada" menyebut tipe yang tidak ada di katalog.
Mode panjang (planner.py) tidak memakainya.
"""
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor

from . import providers
from .util import extract_json, log, warn, write_json

TYPES = {
    "top_down_desk": "dari atas meja",
    "side_by_side": "dua perangkat berdampingan",
    "hand_closeup": "close-up tangan memegang/memakai",
    "macro_detail": "makro detail (port, engsel, kamera)",
    "measurement": "pengukuran (penggaris, timbangan)",
    "thermal": "kamera thermal",
    "screen_recording": "rekaman layar",
    "outdoor": "luar ruangan",
    "hero_rotate": "produk berputar/tergantung",
    "gameplay": "gameplay",
}
OTHER = "lainnya"

# kata di kolom `shot` storyboard yang berarti tipe tertentu (selain nama tipenya sendiri)
_WORDS = {
    "top_down_desk": r"top[ -]?down|dari atas meja|tampak atas|dari atas",
    "side_by_side": r"side[ -]by[ -]side|berdampingan|bersebelahan|dua hp|dua perangkat",
    "hand_closeup": r"close[ -]?up tangan|tangan memegang|digenggam",
    "macro_detail": r"makro|macro|extreme close[ -]?up|detail port|engsel",
    "measurement": r"penggaris|timbangan|jangka sorong|diukur|pengukuran|ditimbang",
    "thermal": r"thermal|termal|kamera panas|suhu permukaan",
    "screen_recording": r"screen ?record|rekaman layar|tangkapan layar video",
    "outdoor": r"outdoor|luar ruangan|di luar rumah|sinar matahari",
    "hero_rotate": r"berputar|diputar di|turntable|tergantung|melayang|hero shot",
    "gameplay": r"gameplay|main game|bermain game|sedang main",
}
_RX = {k: re.compile(r"\b(" + k.replace("_", "[ _-]") + "|" + v + r")\b", re.I) for k, v in _WORDS.items()}

PROMPT = """TASK:SHOT_TYPE
META:{meta}
Berikut 1-3 frame dari klip B-roll review gadget "{clip}". Ringkasan isi: {summary}
Pilih SATU jenis shot yang paling tepat untuk klip ini:
{types}
- {other}: tidak cocok dengan semua di atas
Jawab JSON: {{"shot_type": "<nama tipe>"}}"""


def wanted(text):
    """Tipe shot yang diminta teks kolom `shot` (urut seperti TYPES)."""
    return [k for k, rx in _RX.items() if rx.search(text or "")]


def label(tp):
    return f"{tp} ({TYPES[tp]})" if tp in TYPES else tp


def _thumbs(clip):
    ms = [m for m in clip.get("moments", []) if m.get("thumb") and os.path.exists(m["thumb"])]
    if len(ms) <= 3:
        return [m["thumb"] for m in ms]
    return [ms[0]["thumb"], ms[len(ms) // 2]["thumb"], ms[-1]["thumb"]]


def classify(cfg, clips, idx_path, index, state):
    """Isi clips[rel]['shot_type'] untuk klip yang belum punya. Menulis index.json."""
    need = [rel for rel, c in clips.items() if c.get("moments") and c.get("shot_type") is None]
    if not need:
        return 0
    log(f"    Jenis shot: {len(need)} klip dianalisis AI")
    if state.get("prov") is None:
        state["prov"] = providers.make(cfg["ai"]["caption"], cfg["api_keys"])
    prov = state["prov"]
    types = "\n".join(f"- {k}: {v}" for k, v in TYPES.items())

    def one(rel):
        c = clips[rel]
        imgs = _thumbs(c)
        if not imgs:
            return rel, OTHER
        clip = os.path.basename(c.get("path") or rel)
        prompt = PROMPT.format(meta=json.dumps({"clip": clip}), clip=clip, summary=(c.get("summary") or "")[:300],
                               types=types, other=OTHER)
        try:
            tp = str(extract_json(prov.chat("Jawab hanya JSON.", prompt, imgs, max_tokens=60)).get("shot_type", ""))
        except Exception as e:
            warn(f"jenis shot gagal untuk {clip}: {e}")
            return rel, None                    # dicoba lagi di run berikutnya
        tp = tp.strip().lower()
        return rel, tp if tp in TYPES else OTHER

    with ThreadPoolExecutor(max_workers=max(1, int(cfg["index"]["workers"]))) as ex:
        for rel, tp in ex.map(one, need):
            if tp is not None:
                clips[rel]["shot_type"] = tp
    write_json(idx_path, index)
    return len(need)


def mock_answer(prompt):
    """Provider mock: tebak dari nama file (kata 'meja' -> top_down_desk, dst.)."""
    meta = json.loads(prompt.split("META:", 1)[1].split("\n", 1)[0])
    name = meta["clip"].rsplit(".", 1)[0].replace("_", " ").lower()
    rules = [("meja", "top_down_desk"), ("close up", "macro_detail"), ("tangan", "hand_closeup"),
             ("outdoor", "outdoor"), ("game", "gameplay")]
    tp = next((t for w, t in rules if w in name), OTHER)
    tp = next((t for t, rx in _RX.items() if rx.search(name)), tp)
    return json.dumps({"shot_type": tp})

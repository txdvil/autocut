#!/usr/bin/env python3
"""Tes regresi AutoCut: bandingkan kode SEKARANG dengan versi lain (default: commit terakhir / HEAD).

Pemakaian (dari folder AutoCut):
    python tests/regresi.py                 # kode sekarang vs HEAD (perubahan yang belum di-commit)
    python tests/regresi.py --ref v0.9.3    # vs tag / commit / branch lain
    python tests/regresi.py --ref D:/lama/autocut   # vs folder kode lain (mis. hasil ekstrak zip)
    python tests/regresi.py --only long     # hanya mode panjang (long | short)
    python tests/regresi.py --keep          # simpan hasil di tests/_work/ untuk diperiksa

Yang dijalankan (provider AI `mock`, footage sintetis buatan FFmpeg, transkrip json, tanpa internet):
  1. mode panjang  -> transcript.json, beats.json, plan.json, XML (tanpa <uuid>) harus IDENTIK
  2. mode Shorts (storyboard itel A300+) -> idem; beda hanya boleh untuk perbaikan yang disengaja
  3. uji asap efek zoom (kode sekarang saja): XML valid dan ada keyframe Scale
  4. cek padanan kata Shorts (notifikasi ~ panggilan masuk) dan daftar padanan ada di prompt
  5. skema graphic (kode sekarang saja): validasi, konversi onscreen_text, graphic di beats.json & marker,
     dan storyboard ber-graphic dengan graphics mati tetap seperti dulu
  6. jadwal grafis (kode sekarang saja): trigger_word (meleset <= 3 frame), durasi sesuai aturan, tanpa tumpang
     tindih, kepadatan, prioritas graphic eksplisit, tabrakan digeser/dibatalkan
  7. render grafis (kode sekarang saja, butuh Chrome/Edge): nama file G01_<tipe>.mov, ProRes 4444 beralpha,
     jumlah frame, PNG frame ke-6 di area aman Shorts, klip di V2 tanpa efek, angka grafis = angka VO,
     bagian "Grafis" di laporan.html
  7b. tests.json + data_ref: nilai & format Indonesia, data storyboard menang, error file/jalur tidak ada
  7c. fase 2 di sequence horizontal (aturan video panjang): chapter + title_card menetap di V3 sampai chapter
      berikutnya, nomor bagian otomatis, spec_card di bawah, semua dirender dengan jumlah frame benar
  7d. fase 2 lainnya (render langsung, 1080x1920): compare_labels, bar_chart (data_ref -> bars), highlight,
      source_card (gambar dicari di folder storyboard) + validasi data yang salah
  7e. fase 3 (pipeline, 1920x1080): chapter + battery_hud (data_ref tests.json#battery.log) + line_chart;
      battery_hud menetap sampai akhir barisnya di track sendiri (V4, chapter V3), HUD hanya merender frame
      yang berubah
  7f. shot_type (index.shot_type): jenis shot per klip di index.json, tipe di katalog, skor +0,5 kalau tipe
      klip = tipe di kolom shot (dibandingkan dengan run tanpa shot_type), MISSING menyebut tipe yang tidak ada
  7g. transisi (transitions.enabled): aset sintetis ber-alpha (glitch, light_leaks, shape + 1 tanpa alpha),
      profil tutupan, Shorts di batas baris (hook -> glitch), panjang di jeda VO dengan jarak minimal,
      track paling atas di XML, transitions_plan.json + laporan
  7g2. frekuensi transisi: jarang <= sedang <= sering <= setiap_cut (Shorts & panjang), sering/setiap_cut memakai
      cut di dalam baris, max_ratio membatasi jumlah
  7h. SFX (sfx.enabled): aset sintetis (whoosh, glitch, pop, kecewa, meme yang tidak dipetakan, file > 8 dtk),
      profil puncak, glitch -> SFX glitch, puncak SFX tepat di titik potong / momen kunci grafis, nada VO (mock:
      kekurangan -> kecewa -> folder kecewa), track audio + Audio Levels, sfx_plan.json + laporan
  7i. revisi (chatbot R1, mock): status tersimpan -> XML dibuat ulang IDENTIK (Shorts & panjang, zoom+grafis+
      transisi+SFX); ganti shot, hapus/tambah transisi, frekuensi, larang klip, volume/ganti SFX, zoom, pertanyaan
      tanpa versi baru, usulan menunggu (--revise-apply), --revert, hasil asli tidak berubah, info panel,
      proses AutoCut baru mengarsipkan revisi lama, grafis (ubah teks -> render ulang hanya yang berubah, tampilkan
      yang dibatalkan, geser + SFX ikut, hapus, peringatan angka tidak ada di VO)
  7j. revisi R4 (style_library terpisah): klip pengganti -> koreksi di learned.json (terbaca StyleGuide), saran
      "jadikan default" volume SFX & frekuensi setelah 2x, larangan klip selamanya -> proses berikutnya tanpa klip itu;
      ganti shot lewat AI yang melihat thumbnail, klip yang ditolak diingat per shot, "tidak ditemukan" tanpa versi
      baru, thumbnail di riwayat chat, riwayat chat masuk prompt
  7k. preview P1 (panjang & Shorts): --preview -> MP4 540p, jumlah frame = sequence, ada audio, isi frame tengah
      shot = klip & detik yang benar (dibanding frame sumber), run kedua 0 potongan dirender (cache), setelah revisi
      ganti 1 shot hanya 1 potongan dirender, XML tidak berubah; P2: pemutar di laporan.html (sekali, walau 2x);
      P3: tanpa preview.auto tidak ada preview.mp4, dengan preview.auto revisi langsung punya preview
  7l. subtitle per kata K1 (captions.enabled, Shorts + grafis): token (angka kata -> digit, 5.000MAH, Rp, tahun,
      ?), klip captions/S01.mov ProRes 4444 alpha dengan jumlah frame benar, track di atas grafis, tidak tampil
      saat grafis tampil, SRT = timeline, laporan, ikut di XML revisi & preview; mode panjang tidak berubah
  7m. judul kata kunci K2 (graphics.onscreen_style keyword + keyword_auto_place): onscreen_text -> keyword
      (A / B -> sub, kata negatif -> danger, anim otomatis), validasi, posisi AI (mock), teks tegak di pita samping,
      ProRes alpha, subtitle tetap tampil saat judul di atas & tidak bertumpuk saat judul di tempat lain
  8. usulan grafis AI (kode sekarang saja, mock): pola VO -> big_number 2,01 inci (S2) & box (S6), angka dari VO
     bukan dari AI, tipe di luar pola ditolak, storyboard.suggested.json + bagian usulan di laporan
Keluar dengan kode 0 kalau semua sama.
"""
import argparse
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = os.path.join(ROOT, "tests", "_work")
FIX = os.path.join(ROOT, "tests", "fixtures")
STORYBOARD = os.path.join(FIX, "storyboard-itel-a300plus-layar-belakang.json")
sys.path.insert(0, ROOT)

# nama file = isi klip (provider mock membaca nama file sebagai "deskripsi")
CLIPS = [
    ("P1081047 hp dibalik layar belakang", "3840x2160", 7),
    ("P1081049 lagu diputar cover album layar belakang menyala tangan tombol kontrol", "3840x2160", 9),
    ("P1081026 close up sisi belakang layar kecil menyala samping modul kamera", "3840x2160", 8),
    ("P1081030 notifikasi masuk tampil layar belakang hp tertelungkup", "1080x1920", 8),
    ("P1081060 selfie kamera utama preview wajah layar belakang", "1080x1920", 8),
    ("P1081070 hp diam meja sisi belakang layar belakang menampilkan jam", "3840x2160", 8),
    ("P1081080 unboxing kotak itel", "3840x2160", 6),
]
VO_SHORT = ("HP dua jutaan... tapi punya layar di belakang! Ini Airtel A tiga ratus plus. Ada layar kecil dua koma nol "
            "satu inci, tepat di samping kamera. Ada notifikasi? Langsung kelihatan, tanpa membalik HP. Lagu diputar, "
            "cover albumnya muncul, dan bisa ganti lagu dari belakang. Yang paling berguna: selfie pakai kamera utama. "
            "Kekurangannya: layar belakangnya kadang tidak responsif, dan redup di luar ruangan. Jadi susah buat selfie. "
            "Menurutmu, layar belakang ini berguna... atau cuma gimmick?")
VO_LONG = ("Halo semua, kali ini kita review itel A300 plus. Di dalam kotak ada charger dan casing. Desainnya tipis "
           "dengan layar belakang kecil di samping kamera. Layar utamanya 6,78 inci dengan refresh rate 120 Hz. "
           "Kamera utamanya bisa dipakai selfie lewat preview di layar belakang. Notifikasi masuk juga tampil di layar "
           "belakang saat HP tertelungkup. Lagu yang diputar menampilkan cover album dan tombol kontrol. Harganya "
           "sekitar Rp 1,9 juta. Menurut saya ini HP unik di kelasnya.")
MODES = {"long": (VO_LONG, 40.0), "short": (VO_SHORT, 26.2)}
COMPARE = ["transcript.json", "beats.json", "plan.json"]


def ffmpeg():
    from autocut_lib import media
    return media.ffmpeg()


def words(text, dur):
    toks = text.split()
    w = [len(t) + (6 if re.search(r"[.,!?:]$", t) else 0) + 3 for t in toks]
    tot, t, out = sum(w), 0.0, []
    for tok, ww in zip(toks, w):
        d = dur * ww / tot
        out.append({"w": tok, "s": round(t, 3), "e": round(t + d * 0.85, 3)})
        t += d
    return out


def make_fixtures():
    """Footage sintetis + VO senyap + transkrip. Dibuat sekali, dipakai ulang."""
    base = os.path.join(WORK, "fixtures")
    stamp = os.path.join(base, "ok.txt")
    if os.path.exists(stamp):
        return base
    shutil.rmtree(base, ignore_errors=True)
    fs = os.path.join(base, "footage")
    os.makedirs(fs)
    ff = ffmpeg()
    print("Membuat footage sintetis (sekali saja)...", flush=True)
    for name, size, dur in CLIPS:
        subprocess.run([ff, "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                        f"testsrc2=size={size}:rate=25:duration={dur}", "-vf", "rotate=0.02*t*30:c=black",
                        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                        os.path.join(fs, name + ".mp4")], check=True)
    for mode, (text, dur) in MODES.items():
        subprocess.run([ff, "-loglevel", "error", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono",
                        "-t", str(dur), os.path.join(base, f"vo_{mode}.mp3")], check=True)
        with open(os.path.join(base, f"tr_{mode}.json"), "w", encoding="utf-8") as f:
            json.dump({"words": words(text, dur)}, f, ensure_ascii=False)
    open(stamp, "w").write("ok")
    return base


def write_config(path, fix, footage, mode, out, zoom=False, graphics=False, suggest=False, shot_type=False,
                 transitions=None, sfx=None, extra=None):
    p = lambda x: x.replace("\\", "/")  # noqa: E731
    cfg = {
        "project": {"vo": p(os.path.join(fix, f"vo_{mode}.mp3")), "script": "", "footage_dirs": [p(footage)],
                    "output_dir": p(out), "storyboard": "", "sequence_name": f"Tes {mode}", "topic": "itel A300+"},
        "transcribe": {"engine": "json", "json_path": p(os.path.join(fix, f"tr_{mode}.json"))},
        "ai": {"caption": {"provider": "mock", "model": "mock"}, "planner": {"provider": "mock", "model": "mock"}},
    }
    if zoom:
        cfg["zoom"] = {"enabled": True, "ratio": 0.5}
    if graphics:
        cfg["graphics"] = {"enabled": True, "ai_suggest": suggest}
    if shot_type:
        cfg["index"] = {"shot_type": True}
    if transitions:
        if isinstance(transitions, tuple):
            cfg["transitions"] = {"enabled": True, "folder": p(transitions[0]), **transitions[1]}
        else:
            cfg["transitions"] = {"enabled": True, "folder": p(transitions)}
    if sfx:
        cfg["sfx"] = {"enabled": True, "folder": p(sfx)}
    cfg.update(extra or {})
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=1)   # JSON = YAML yang sah


def run(code_dir, mode, run_dir, fix, zoom=False, graphics=False, storyboard=STORYBOARD, suggest=False,
        shot_type=False, transitions=None, sfx=None, extra=None):
    """Jalankan autocut.py dari code_dir. Footage disalin per run supaya cache index tidak terbagi."""
    shutil.rmtree(run_dir, ignore_errors=True)
    footage = os.path.join(run_dir, "footage")
    shutil.copytree(os.path.join(fix, "footage"), footage)
    out = os.path.join(run_dir, "out")
    os.makedirs(out)
    cfg = os.path.join(run_dir, "config.yaml")
    write_config(cfg, fix, footage, mode, out, zoom, graphics, suggest, shot_type, transitions, sfx, extra)
    cmd = [sys.executable, os.path.join(code_dir, "autocut.py"), "-c", cfg]
    if mode == "short":
        cmd += ["--storyboard", storyboard]
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    r = subprocess.run(cmd, cwd=run_dir, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    with open(os.path.join(run_dir, "log.txt"), "w", encoding="utf-8") as f:
        f.write(r.stdout + r.stderr)
    if r.returncode != 0:
        print((r.stdout + r.stderr)[-2500:])
        raise SystemExit(f"[X] {mode} gagal dijalankan dengan kode di {code_dir}")
    return out


def outputs(out):
    res = {}
    for name in COMPARE:
        fp = os.path.join(out, name)
        res[name] = open(fp, encoding="utf-8").read() if os.path.exists(fp) else None
    xmls = [x for x in os.listdir(out) if x.lower().endswith(".xml")]
    if xmls:
        txt = open(os.path.join(out, xmls[0]), encoding="utf-8").read()
        res["XML"] = re.sub(r"<uuid>[^<]*</uuid>", "", txt)
    return res


def normalize(text, run_dir):
    """Path folder run berbeda antara 'lama' dan 'baru' -> samakan sebelum dibandingkan."""
    if text is None:
        return None
    for v in {run_dir, run_dir.replace("\\", "/"), run_dir.replace("\\", "\\\\")}:
        text = text.replace(v, "<RUN>")
    from urllib.parse import quote
    text = text.replace(quote(run_dir.replace("\\", "/")), "<RUN>")
    return text


def prepare_ref(ref):
    if os.path.isdir(ref):
        return os.path.abspath(ref), None
    tmp = tempfile.mkdtemp(prefix="autocut_ref_")
    wt = os.path.join(tmp, "code")
    r = subprocess.run(["git", "-C", ROOT, "worktree", "add", "--detach", wt, ref], capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit(f"[X] Tidak bisa mengambil versi '{ref}' dari git:\n{r.stderr.strip()}\n"
                         "Pakai --ref <folder kode lama> kalau belum ada git/commit.")
    return wt, tmp


def cleanup_ref(tmp):
    if tmp:
        subprocess.run(["git", "-C", ROOT, "worktree", "remove", "--force", os.path.join(tmp, "code")],
                       capture_output=True)
        shutil.rmtree(tmp, ignore_errors=True)


def zoom_smoke(fix, mode):
    out = run(ROOT, mode, os.path.join(WORK, f"zoom_{mode}"), fix, zoom=True)
    xmls = [x for x in os.listdir(out) if x.lower().endswith(".xml")]
    root = ET.parse(os.path.join(out, xmls[0])).getroot()
    n_clip, n_zoom = 0, 0
    for ci in root.find("sequence/media/video/track").findall("clipitem"):
        n_clip += 1
        for p in ci.iter("parameter"):
            if p.findtext("parameterid") == "scale" and len(p.findall("keyframe")) == 2:
                n_zoom += 1
    ok = n_zoom > 0
    print(f"  zoom {mode:5s}: {'OK' if ok else 'GAGAL'} ({n_zoom} dari {n_clip} klip punya keyframe zoom)")
    return ok


def padanan_check():
    from autocut_lib import padanan, shorts_planner
    try:
        padanan._selftest()
        row = "Notifikasi masuk dan tampil di layar belakang, HP dalam posisi tertelungkup"
        clip = "panggilan masuk, ikon telepon hijau menyala di layar belakang"
        assert padanan.tags(row) & padanan.tags(clip), "notifikasi tidak sepadan dengan panggilan masuk"
        assert "{padanan}" in shorts_planner.PROMPT
        ok = True
    except AssertionError as e:
        print(f"  {e}")
        ok = False
    print(f"  padanan    : {'OK' if ok else 'GAGAL'}")
    return ok


GRAPHIC_ROWS = {   # graphic eksplisit; baris lain dikonversi dari onscreen_text
    "S2": {"type": "big_number", "trigger_word": "dua koma nol satu", "data_ref": "tests.json#layar.belakang_inci",
           "data": {"unit": "inci"}},
    "S6": {"type": "box", "duration_sec": 2.5, "data": {"text": "KADANG TIDAK RESPONSIF"}, "position": "top"},
}
GRAPHIC_EXPECT = {"S1": "big_number", "S2": "big_number", "S3": "pop_text", "S4": "pop_text",
                  "S5": "pop_text", "S6": "box", "S7": "pop_text"}


def schedule_check_plan(items, beats, fps=25):
    """Kriteria SPEC bagian 9 untuk graphics_plan.json hasil fixture itel (Shorts, 25 fps)."""
    errs = []
    live = [x for x in items if x["status"] != "dibatalkan"]
    s2 = next((x for x in items if x["row"] == "S2"), None)
    if not s2 or s2["status"] == "dibatalkan" or s2["trigger_at"] is None:
        errs.append("S2 (graphic eksplisit + trigger_word) harus tetap ada dan kata pemicunya ketemu")
    elif abs(s2["start_frame"] - s2["trigger_at"] * fps) > 3:
        errs.append(f"S2 meleset {abs(s2['start_frame'] - s2['trigger_at'] * fps):.1f} frame dari kata pemicu")
    if not any(x["row"] == "S6" and x["status"] != "dibatalkan" and abs(x["dur"] - 2.5) < 0.05 for x in items):
        errs.append("S6 (box, duration_sec 2.5) harus tetap ada dengan durasi 2,5 dtk")
    for x in live:
        if not 1.5 - 1e-6 <= x["dur"] <= 3.0 + 1e-6:
            errs.append(f"{x['row']} durasi {x['dur']} di luar 1,5-3 dtk")
    live.sort(key=lambda x: x["start"])
    for a, b in zip(live, live[1:]):
        if b["start_frame"] < a["end_frame"]:
            errs.append(f"{a['row']} dan {b['row']} tumpang tindih")
    def bi(t):
        return next(i for i, b in enumerate(beats) if b["start"] - 1e-6 <= t < b["end"] or i == len(beats) - 1)
    idx = sorted(bi(x["start"]) for x in live)
    if any(b - a < 2 for a, b in zip(idx, idx[1:])):
        errs.append(f"kepadatan dilanggar (indeks beat {idx})")
    if not any(x["status"] == "dibatalkan" and "kepadatan" in x["note"] for x in items):
        errs.append("fixture itel seharusnya punya grafis yang dibatalkan karena kepadatan")
    for e in errs:
        print("  jadwal: " + e)
    return not errs


def _alpha_bbox(png):
    import numpy as np
    raw = subprocess.run([ffmpeg(), "-v", "error", "-i", png, "-f", "rawvideo", "-pix_fmt", "rgba", "-"],
                         capture_output=True, check=True).stdout
    a = np.frombuffer(raw, np.uint8).reshape(1920, 1080, 4)[:, :, 3]
    ys, xs = np.nonzero(a > 16)
    return (int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())) if len(xs) else None


def render_check(out, plan, xml_path):
    """Kriteria SPEC bagian 9 no. 1-4 untuk hasil render Shorts itel (1080x1920, 25 fps)."""
    from autocut_lib import media
    errs = []
    live = [x for x in plan if x["status"] != "dibatalkan"]
    if any(not x.get("clip") for x in live):
        errs.append("ada grafis terjadwal yang tidak dirender: " + ", ".join(x["row"] for x in live
                                                                            if not x.get("clip")))
    for n, x in enumerate([x for x in live if x.get("clip")], 1):
        name = f"G{n:02d}_{x['type']}"
        mov, png = os.path.join(out, "graphics", name + ".mov"), os.path.join(out, "graphics", name + ".png")
        if x["clip"] != name + ".mov" or not os.path.exists(mov) or not os.path.exists(png):
            errs.append(f"{x['row']}: file {name}.mov/.png tidak ada")
            continue
        pr = subprocess.run([media.ffprobe(), "-v", "error", "-select_streams", "v", "-count_frames", "-show_entries",
                             "stream=codec_name,pix_fmt,nb_read_frames", "-of", "json", mov],
                            capture_output=True, text=True).stdout
        st = json.loads(pr)["streams"][0]
        if st["codec_name"] != "prores" or not st["pix_fmt"].startswith("yuva"):
            errs.append(f"{name}: bukan ProRes beralpha ({st['codec_name']} {st['pix_fmt']})")
        if int(st["nb_read_frames"]) != x["end_frame"] - x["start_frame"]:
            errs.append(f"{name}: {st['nb_read_frames']} frame, harusnya {x['end_frame'] - x['start_frame']}")
        bb = _alpha_bbox(png)
        if not bb:
            errs.append(f"{name}: PNG frame ke-6 kosong (belum terbaca)")
        elif bb[2] > 1080 - 140 or bb[3] > 1920 - 480 or (x["position"] == "top" and not (250 <= bb[1]
                                                                                          and bb[3] <= 770)):
            errs.append(f"{name}: di luar area aman Shorts {bb}")
    trs = ET.parse(xml_path).getroot().find("sequence/media/video").findall("track")
    gis = trs[1].findall("clipitem") if len(trs) > 1 else []
    want = [(x["clip"], x["start_frame"], x["end_frame"]) for x in sorted(live, key=lambda x: x["start_frame"])
            if x.get("clip")]
    have = [(c.findtext("name"), int(c.findtext("start")), int(c.findtext("end"))) for c in gis]
    if have != want:
        errs.append(f"XML V2: {have} harusnya {want}")
    if any(c.find("filter") is not None or c.findtext("alphatype") != "straight" for c in gis):
        errs.append("klip grafis di XML punya efek / alpha bukan straight")
    rep = open(os.path.join(out, "laporan.html"), encoding="utf-8").read()
    want_h = f"Grafis ({len(live)} dari {len(plan)} dipakai)"
    if want_h not in rep or rep.count("class=gp") != len([x for x in live if x.get("png")]):
        errs.append(f"laporan: bagian '{want_h}' / pratinjau PNG tidak lengkap")
    s2 = next((x for x in plan if x["row"] == "S2"), {})
    if s2.get("angka_vo") != "cocok":
        errs.append(f"S2 angka grafis vs VO: {s2.get('angka_vo')}")
    for e in errs:
        print("  render: " + e)
    return not errs


def schedule_unit_check():
    """Uji jadwal dengan data buatan: durasi dijepit, tabrakan digeser, kepadatan, kata pemicu tak ketemu,
    geseran yang keluar dari baris dibatalkan."""
    from autocut_lib import grafis
    words = [{"w": f"kata{i}", "s": i * 0.5, "e": i * 0.5 + 0.4} for i in range(26)]
    tr = {"words": words, "duration": 13.0}
    #          S1    S2    S3    S4    S5    S6     S7
    cuts = [0, 1.0, 2.0, 6.0, 7.0, 8.0, 10.0, 13.0]
    beats = [{"id": f"B{i + 1}", "storyboard": f"S{i + 1}", "start": cuts[i], "end": cuts[i + 1]} for i in range(7)]
    anchors = [{"id": f"S{i + 1}", "word_index": int(cuts[i] * 2), "start": cuts[i]} for i in range(7)]
    rows = [{"id": f"S{i + 1}"} for i in range(7)]
    rows[0]["graphic"] = {"type": "pop_text", "data": {"text": "a"}, "duration_sec": 9}         # 0-3 (dijepit)
    rows[2]["graphic"] = {"type": "box", "data": {"text": "b"}}                                # 2,0 -> digeser ke 3,0
    rows[3]["graphic"] = {"type": "pop_text", "data": {"text": "c"}}                           # 1 beat dari S3: batal
    rows[4]["graphic"] = {"type": "pop_text", "data": {"text": "d"}, "trigger_word": "zzz"}   # pemicu tak ketemu
    rows[5]["graphic"] = {"type": "box", "data": {"text": "e"}, "duration_sec": 3}            # bertetangga S5: batal
    rows[6]["graphic"] = {"type": "pop_text", "data": {"text": "f"}, "trigger_word": "kata21"}  # pemicu 10,5
    items = grafis.schedule({"rows": rows}, tr, beats, anchors, 25, True, lambda m: None)
    st = {x["row"]: x for x in items}
    ok = (abs(st["S1"]["dur"] - 3.0) < 1e-6 and "durasi 9" in st["S1"]["note"]
          and st["S3"]["status"] == "digeser" and abs(st["S3"]["start"] - 3.0) < 1e-6
          and st["S4"]["status"] == "dibatalkan" and "kepadatan" in st["S4"]["note"]
          and st["S5"]["status"] == "kata pemicu tidak ketemu" and abs(st["S5"]["start"] - 7.0) < 1e-6
          and st["S6"]["status"] == "dibatalkan" and st["S7"]["status"] == "ok"
          and abs(st["S7"]["trigger_at"] - 10.5) < 1e-6 and 0 < (10.5 - st["S7"]["start"]) * 25 <= 3)
    # geseran yang membuat grafis keluar dari barisnya -> dibatalkan
    rows2 = [{"id": f"S{i + 1}"} for i in range(7)]
    rows2[0]["graphic"] = {"type": "pop_text", "data": {"text": "a"}, "duration_sec": 3}       # 0-3
    rows2[2]["graphic"] = {"type": "pop_text", "data": {"text": "x"}, "trigger_word": "kata11"}  # 5,44-7,44
    rows2[4]["graphic"] = {"type": "pop_text", "data": {"text": "y"}}                          # S5 7,0-8,0: geser
    items2 = grafis.schedule({"rows": rows2}, tr, beats, anchors, 25, True, lambda m: None)   # ke 7,44 > baris
    st2 = {x["row"]: x for x in items2}
    ok = ok and st2["S5"]["status"] == "dibatalkan" and "tabrakan" in st2["S5"]["note"]
    if not ok:
        print("  jadwal (data buatan):", json.dumps([{k: x.get(k) for k in ("row", "status", "start", "dur", "note")}
                                                     for x in items + items2], ensure_ascii=False))
    return ok


def phase2_check(fix):
    from autocut_lib import media
    sb = json.load(open(STORYBOARD, encoding="utf-8"))
    sb["sequence"] = {"width": 1920, "height": 1080}
    for r in sb["storyboard"]:
        r["onscreen_text"] = ""
        if r["id"] == "S1":
            r["graphic"] = {"type": "chapter", "data": {"name": "Layar belakang", "title_card": True}}
        if r["id"] == "S3":
            r["graphic"] = {"type": "spec_card", "data": {"title": "itel A300+", "lines": ["Layar belakang 2,01\""]}}
        if r["id"] == "S6":
            r["graphic"] = {"type": "chapter", "data": {"name": "Kekurangan"}}
    rd = os.path.join(WORK, "graphic_phase2")
    os.makedirs(rd, exist_ok=True)
    sbp = os.path.join(rd, "storyboard-h.json")
    json.dump(sb, open(sbp, "w", encoding="utf-8"), ensure_ascii=False)
    out = run(ROOT, "short", os.path.join(rd, "run"), fix, graphics=True, storyboard=sbp)
    plan = {x["row"]: x for x in json.load(open(os.path.join(out, "graphics_plan.json"), encoding="utf-8"))}
    errs = []
    c1, c2, sp = plan.get("S1", {}), plan.get("S6", {}), plan.get("S3", {})
    if not (c1.get("persistent") and c2.get("persistent") and c1.get("end_frame") == c2.get("start_frame")):
        errs.append(f"chapter tidak menetap sampai chapter berikutnya: {c1.get('end_frame')} vs {c2.get('start_frame')}")
    if (c1.get("data", {}).get("index"), c1.get("data", {}).get("total"), c2.get("data", {}).get("index")) != (1, 2, 2):
        errs.append(f"nomor bagian: {c1.get('data')} {c2.get('data')}")
    if sp.get("status") == "dibatalkan" or sp.get("position") != "bottom":
        errs.append(f"spec_card: {sp.get('status')} {sp.get('position')}")
    for x in plan.values():
        if x["status"] == "dibatalkan":
            continue
        if not x.get("file") or not os.path.exists(x["file"]):
            errs.append(f"{x['row']}: tidak dirender ({x.get('render_error')})")
            continue
        n = subprocess.run([media.ffprobe(), "-v", "error", "-count_frames", "-show_entries", "stream=nb_read_frames",
                            "-of", "csv=p=0", x["file"]], capture_output=True, text=True).stdout.strip()
        if int(n) != x["end_frame"] - x["start_frame"]:
            errs.append(f"{x['clip']}: {n} frame, harusnya {x['end_frame'] - x['start_frame']}")
    xmls = [f for f in os.listdir(out) if f.lower().endswith(".xml")]
    trs = ET.parse(os.path.join(out, xmls[0])).getroot().find("sequence/media/video").findall("track")
    names = [[c.findtext("name") for c in t.findall("clipitem")] for t in trs]
    if len(trs) < 3 or [n for n in names[2]] != [c1.get("clip"), c2.get("clip")] or \
            sp.get("clip") not in names[1]:
        errs.append(f"track XML: {names[1:]}")
    for e in errs:
        print("  fase 2: " + e)
    print(f"  fase 2 (chapter + title_card, spec_card): {'OK' if not errs else 'GAGAL'}")
    return not errs


def phase3_check(fix):
    from autocut_lib import media
    sb = json.load(open(STORYBOARD, encoding="utf-8"))
    sb["sequence"] = {"width": 1920, "height": 1080}
    log = [{"activity": "Mulai", "elapsed_sec": 0, "percent": {"itel": 100, "Pembanding": 100}},
           {"activity": "Gaming", "elapsed_sec": 3600, "at_sec": 1.0, "percent": {"itel": 81, "Pembanding": 74}},
           {"activity": "YouTube", "elapsed_sec": 7200, "at_sec": 2.0, "percent": {"itel": 60, "Pembanding": 49}}]
    for r in sb["storyboard"]:
        r["onscreen_text"] = ""
        if r["id"] == "S1":
            r["graphic"] = {"type": "chapter", "data": {"name": "Baterai"}}
        if r["id"] == "S2":
            r["graphic"] = {"type": "battery_hud", "data_ref": "tests.json#battery.log"}
        if r["id"] == "S6":
            r["graphic"] = {"type": "line_chart", "data_ref": "tests.json#battery.log",
                            "data": {"title": "Daya baterai"}}
    rd = os.path.join(WORK, "graphic_phase3")
    os.makedirs(rd, exist_ok=True)
    json.dump({"battery": {"log": log}}, open(os.path.join(rd, "tests.json"), "w", encoding="utf-8"))
    sbp = os.path.join(rd, "storyboard-h.json")
    json.dump(sb, open(sbp, "w", encoding="utf-8"), ensure_ascii=False)
    out = run(ROOT, "short", os.path.join(rd, "run"), fix, graphics=True, storyboard=sbp)
    plan = {x["row"]: x for x in json.load(open(os.path.join(out, "graphics_plan.json"), encoding="utf-8"))}
    errs = []
    ch, hud, lc = plan.get("S1", {}), plan.get("S2", {}), plan.get("S6", {})
    if not (hud.get("persistent") and abs(hud["start"] + hud["dur"] - hud["row_end"]) < 0.05):
        errs.append(f"battery_hud tidak menetap sampai akhir baris: {hud}")
    if len(hud.get("data", {}).get("log", [])) != 3:
        errs.append(f"battery_hud log dari tests.json: {hud.get('data')}")
    if lc.get("status") == "dibatalkan" or lc.get("persistent"):
        errs.append(f"line_chart: {lc.get('status')} {lc.get('note')}")
    for x in (ch, hud, lc):
        if not x.get("file") or not os.path.exists(x["file"]):
            errs.append(f"{x.get('row')}: tidak dirender ({x.get('render_error')})")
            continue
        n = subprocess.run([media.ffprobe(), "-v", "error", "-count_frames", "-show_entries", "stream=nb_read_frames",
                            "-of", "csv=p=0", x["file"]], capture_output=True, text=True).stdout.strip()
        if int(n) != x["end_frame"] - x["start_frame"]:
            errs.append(f"{x['clip']}: {n} frame, harusnya {x['end_frame'] - x['start_frame']}")
    xmls = [f for f in os.listdir(out) if f.lower().endswith(".xml")]
    trs = ET.parse(os.path.join(out, xmls[0])).getroot().find("sequence/media/video").findall("track")
    names = [[c.findtext("name") for c in t.findall("clipitem")] for t in trs]
    if len(trs) < 4 or names[2] != [ch.get("clip")] or names[3] != [hud.get("clip")] or \
            lc.get("clip") not in names[1]:
        errs.append(f"track XML: {names[1:]}")
    for e in errs:
        print("  fase 3: " + e)
    print(f"  fase 3 (battery_hud V4 + chapter V3, line_chart): {'OK' if not errs else 'GAGAL'}")
    return not errs


def make_transition_assets():
    """Aset transisi sintetis: kotak warna penuh dengan fade alpha masuk/keluar (qtrle + alpha)."""
    d = os.path.join(WORK, "aset_transisi")
    if os.path.exists(os.path.join(d, "ok.txt")):
        return d
    shutil.rmtree(d, ignore_errors=True)
    spec = [("glitch", "g1", "magenta", 0.6), ("glitch", "g2", "cyan", 0.8), ("light_leaks", "l1", "orange", 1.4),
            ("light_leaks", "l2", "yellow", 1.8), ("shape", "s1", "blue", 1.2)]
    for cat, name, col, dur in spec:
        os.makedirs(os.path.join(d, cat), exist_ok=True)
        f = dur * 0.4
        subprocess.run([ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i",
                        f"color=c={col}:s=320x180:r=30:d={dur},format=rgba,fade=in:st=0:d={f}:alpha=1,"
                        f"fade=out:st={dur - f}:d={f}:alpha=1", "-c:v", "qtrle", "-pix_fmt", "argb",
                        os.path.join(d, cat, name + ".mov")], check=True)
    subprocess.run([ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=30:d=1",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", os.path.join(d, "shape", "tanpa_alpha.mp4")],
                   check=True)
    open(os.path.join(d, "ok.txt"), "w").write("ok")
    return d


def make_sfx_assets():
    d = os.path.join(WORK, "aset_sfx3")
    if os.path.exists(os.path.join(d, "ok.txt")):
        return d
    shutil.rmtree(d, ignore_errors=True)
    spec = [("whoosh", "w1", "sin(2*PI*600*t)*exp(-((t-0.4)/0.12)^2)", 0.8),
            ("whoosh", "w2", "sin(2*PI*300*t)*exp(-((t-0.2)/0.1)^2)", 1.2),
            ("whoosh", "panjang", "0.3*sin(2*PI*200*t)", 12),
            ("glitch", "gl1", "(random(0)*2-1)*exp(-((t-0.1)/0.08)^2)", 0.4),
            ("meme", "m1", "sin(2*PI*900*t)", 0.5),
            ("pop", "p1", "sin(2*PI*1200*t)*exp(-((t-0.05)/0.03)^2)", 0.3),
            ("pop", "p2", "sin(2*PI*1500*t)*exp(-((t-0.12)/0.05)^2)", 0.4),
            ("kecewa", "k1", "sin(2*PI*(400-300*t)*t)*exp(-((t-0.3)/0.2)^2)", 0.9)]
    for sub, name, expr, dur in spec:
        os.makedirs(os.path.join(d, sub), exist_ok=True)
        subprocess.run([ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", f"aevalsrc='{expr}':s=44100:d={dur}",
                        os.path.join(d, sub, name + ".wav")], check=True)
    open(os.path.join(d, "ok.txt"), "w").write("ok")
    return d


def frequency_check(fix):
    errs, res = [], {}
    d = make_transition_assets()
    for mode in ("short", "long"):
        for f, extra in (("jarang", {}), ("sedang", {}), ("sering", {}), ("setiap_cut", {}),
                         ("setiap_cut+30%", {"max_ratio": 0.3})):
            out = run(ROOT, mode, os.path.join(WORK, "freq", mode, f.replace("+", "_").replace("%", "")), fix,
                      transitions=(d, {"frequency": f.split("+")[0], **extra}))
            plan = json.load(open(os.path.join(out, "transitions_plan.json"), encoding="utf-8"))
            shots = json.load(open(os.path.join(out, "plan.json"), encoding="utf-8"))["shots"]
            res[(mode, f)] = plan
            if any(a["end"] > b["start"] + 1e-6 for a, b in zip(plan, plan[1:])):
                errs.append(f"{mode} {f}: transisi bertumpuk")
        n = [len(res[(mode, f)]) for f in ("jarang", "sedang", "sering", "setiap_cut")]
        if not n[0] <= n[1] <= n[2] <= n[3] or n[3] <= n[1]:
            errs.append(f"{mode}: jumlah per frekuensi tidak naik {n}")
        cuts = sum(1 for a, b in zip(shots, shots[1:]) if abs(a["rec_out"] - b["rec_in"]) < 0.02)
        if len(res[(mode, "setiap_cut+30%")]) > round(0.3 * cuts):
            errs.append(f"{mode}: max_ratio 0.3 dari {cuts} cut tapi {len(res[(mode, 'setiap_cut+30%')])} transisi")
        res[mode] = n
    if not any("cut dalam baris" in x["reason"] for x in res[("short", "setiap_cut")]):
        errs.append("short setiap_cut: tidak ada cut dalam baris")
    for e in errs:
        print("  frekuensi: " + e)
    print(f"  frekuensi transisi (jarang/sedang/sering/setiap_cut, max_ratio): {'OK' if not errs else 'GAGAL'}"
          f"  [short {res.get('short')}, long {res.get('long')}]")
    return not errs


def revisi_check(fix):
    import hashlib
    import re as _re
    sys.path.insert(0, ROOT)
    from autocut_lib import revisi
    from autocut_lib.config import load_config
    errs = []
    d, sx = make_transition_assets(), make_sfx_assets()
    env = dict(os.environ, PYTHONIOENCODING="utf-8")

    def norm(path):
        t = open(path, encoding="utf-8").read()
        name = os.path.basename(path)[:-4]
        return _re.sub(r"<uuid>.*?</uuid>", "", t).replace(name, "SEQ")

    def cli(rd, *a):
        r = subprocess.run([sys.executable, os.path.join(ROOT, "autocut.py"), "-c", os.path.join(rd, "config.yaml"), *a],
                           cwd=rd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
        if r.returncode != 0:
            errs.append(f"--revise {a}: gagal\n{(r.stdout + r.stderr)[-1500:]}")
        return r.stdout

    def latest(out):
        return revisi.load_state(out)

    res = {}
    for mode in ("short", "long"):
        rd = os.path.join(WORK, "revisi", mode)
        shutil.rmtree(rd, ignore_errors=True)
        out = run(ROOT, mode, rd, fix, zoom=True, graphics=mode == "short", transitions=d, sfx=sx,
                  extra={"style": {"library_dir": os.path.join(WORK, "revisi", "lib_" + mode).replace("\\", "/")}})
        orig = [x for x in os.listdir(out) if x.lower().endswith(".xml")][0]
        h0 = hashlib.md5(open(os.path.join(out, orig), "rb").read()).hexdigest()
        cfg = load_config(os.path.join(rd, "config.yaml"))
        st = revisi.load_state(out)
        xml = revisi.rebuild(cfg, st, 99, [])
        if norm(os.path.join(out, orig)) != norm(xml):
            errs.append(f"{mode}: XML dibuat ulang dari status tidak identik")
        shutil.rmtree(os.path.join(out, "revisi"))
        s1 = latest(out)
        ntr1 = len(s1["transitions"] or [])
        if mode == "short":
            cli(rd, "--revise", "ganti shot #2 jadi close up layar belakang. hapus transisi T1")
            if latest(out)["rev"] != 1 or not os.path.exists(os.path.join(out, "revisi", "pending.json")):
                errs.append("short: usulan langsung diterapkan tanpa --revise-apply")
            cli(rd, "--revise-apply")
            s2 = latest(out)
            if s2["rev"] != 2:
                errs.append(f"short: rev2 tidak dibuat (rev {s2['rev']})")
            else:
                if (s2["shots"][1]["clip"], s2["shots"][1]["src_in"]) == (s1["shots"][1]["clip"], s1["shots"][1]["src_in"]):
                    errs.append("short: shot #2 tidak berganti footage")
                if any(a["clip"] != b["clip"] for k, (a, b) in enumerate(zip(s1["shots"], s2["shots"])) if k != 1):
                    errs.append("short: shot lain ikut berubah")
                if any((a["rec_in"], a["rec_out"]) != (b["rec_in"], b["rec_out"]) for a, b in zip(s1["shots"], s2["shots"])):
                    errs.append("short: waktu shot berubah")
                if len(s2["transitions"]) != ntr1 - 1:
                    errs.append(f"short: transisi {ntr1} -> {len(s2['transitions'])} (harus -1)")
                if not os.path.exists(os.path.join(out, "revisi", "rev2", "Tes short rev2.xml")):
                    errs.append("short: XML rev2 tidak ada")
            g2 = [x["sfx"]["gain_db"] for x in (s2["transitions"] or []) + (s2["graphics"] or []) if x.get("sfx")]
            cli(rd, "--revise", "sfx terlalu keras. zoom in #1", "--yes")
            s3 = latest(out)
            g3 = [x["sfx"]["gain_db"] for x in (s3["transitions"] or []) + (s3["graphics"] or []) if x.get("sfx")]
            if not g2 or any(abs(b - max(-30, a - 4)) > 0.01 for a, b in zip(g2, g3)):
                errs.append(f"short: volume SFX tidak turun 4 dB {g2} -> {g3}")
            if s3["shots"][0].get("zoom") != "in":
                errs.append("short: zoom in #1 tidak terpasang")
            gr = [g for g in s3["graphics"] if g.get("sfx")][::-1]     # grafis paling akhir (whoosh butuh ruang)
            cli(rd, "--revise", f"sfx {gr[0]['row']} ganti whoosh", "--yes")
            s4 = latest(out)
            g4 = [g for g in s4["graphics"] if g["row"] == gr[0]["row"] and g.get("sfx")]
            if not g4 or g4[0]["sfx"]["kind"] != "whoosh":
                errs.append(f"short: SFX {gr[0]['row']} tidak berganti ke whoosh ({g4[0]['sfx']['kind'] if g4 else '-'})")
            # grafis: ubah teks, tampilkan yang dibatalkan, geser, hapus, angka tidak ada di VO
            gon = [g for g in s4["graphics"] if g.get("status") != "dibatalkan"]
            goff = [g for g in s4["graphics"] if g.get("status") == "dibatalkan"]
            ge, gm, gd = gon[1], gon[2], gon[-1]
            cli(rd, "--yes", "--revise", f'grafis {ge["row"]} jadi "TES *REVISI*". tampilkan grafis {goff[0]["row"]}. '
                f'grafis {gm["row"]} muncul di detik {gm["start"] + 0.4:.2f}. hapus grafis {gd["row"]}')
            sg = latest(out)
            G = {g["row"]: g for g in sg["graphics"]}
            if G[ge["row"]]["data"].get("text") != "TES *REVISI*" or "revisi" not in (G[ge["row"]].get("file") or ""):
                errs.append(f"short: grafis {ge['row']} tidak diubah / tidak dirender ulang")
            if G[goff[0]["row"]].get("status") == "dibatalkan" or not G[goff[0]["row"]].get("file"):
                errs.append(f"short: grafis {goff[0]['row']} tidak ditampilkan")
            if abs(G[gm["row"]]["start"] - (gm["start"] + 0.4)) > 0.05 or G[gm["row"]]["file"] != gm["file"]:
                errs.append(f"short: grafis {gm['row']} tidak tergeser (atau ikut dirender ulang)")
            if abs(G[gm["row"]]["sfx"]["key"] - G[gm["row"]]["start"] - (gm["sfx"]["key"] - gm["start"])) > 0.01:
                errs.append(f"short: SFX grafis {gm['row']} tidak ikut bergeser")
            if G[gd["row"]].get("status") != "dibatalkan" or G[gd["row"]].get("sfx"):
                errs.append(f"short: grafis {gd['row']} tidak terhapus")
            xmlg = open(sg["xml"], encoding="utf-8").read()
            if "TES" not in json.dumps(sg["graphics"]) or f"{ge['row']}_{ge['type']}.mov" not in xmlg:
                errs.append("short: XML revisi tidak memakai grafis hasil render ulang")
            out_n = cli(rd, "--revise", f"angka grafis {gon[0]['row']} jadi 7")
            if "tidak diucapkan di VO" not in out_n:
                errs.append("short: angka grafis yang tidak ada di VO tidak diperingatkan")
            cli(rd, "--yes", "--revise", f"tampilkan grafis {gon[1]['row']}")
            if latest(out)["rev"] != sg["rev"]:
                errs.append("short: menampilkan grafis yang sudah tampil membuat versi baru")
            s4 = latest(out)
            ban = s4["shots"][2]["clip"]
            cli(rd, "--revise", f"jangan pakai klip {ban}", "--yes")
            s5 = latest(out)
            if any(x["clip"] == ban for x in s5["shots"]) or ban not in s5["bans"]:
                errs.append(f"short: klip {ban} masih dipakai setelah dilarang")
            cli(rd, "--revise", "kenapa shot #3 dipilih?")
            if latest(out)["rev"] != s5["rev"]:
                errs.append("short: pertanyaan membuat versi baru")
            res[mode] = f"rev{s5['rev']}"
            info = revisi.info(out)
            if info["rev"] != s5["rev"] or len(info["versions"]) != s5["rev"] or not info["chat"]:
                errs.append("short: info panel revisi tidak sesuai")
            copy_cfg = json.loads(json.dumps(s5["cfg"]))
            copy_cfg["project"]["output_dir"] = out
            revisi.save_state(copy_cfg, "shorts", s5["sb_path"], s5["shots"], s5["clips"], s5["extra"], s5["beats"],
                              s5["graphics"], s5["transitions"], s5["sfx_rows"], s5["xml"])
            if os.path.isdir(os.path.join(out, "revisi")) or not any(x.startswith("revisi_lama_") for x in os.listdir(out)):
                errs.append("short: proses baru tidak mengarsipkan folder revisi lama")
            if revisi.load_state(out)["rev"] != 1:
                errs.append("short: setelah proses baru, versi terbaru bukan rev1")
        else:
            cli(rd, "--revise", "transisinya kebanyakan", "--yes")
            s2 = latest(out)
            if not len(s2["transitions"] or []) < ntr1:
                errs.append(f"long: transisi tidak berkurang ({ntr1} -> {len(s2['transitions'] or [])})")
            if s2["cfg"]["transitions"].get("frequency") != "jarang":
                errs.append("long: frekuensi tidak jadi jarang")
            from autocut_lib.transisi import _cuts
            free = [t for t, _ in _cuts(s2["shots"]) if all(abs(t - x["time"]) > 3 for x in s2["transitions"])
                    and 2 < t < s2["shots"][-1]["rec_out"] - 2]
            if free:
                cli(rd, "--revise", f"tambah transisi di detik {free[0]:.2f} shape", "--yes")
                s3 = latest(out)
                hit = [x for x in s3["transitions"] if abs(x["time"] - free[0]) < 0.05]
                if not hit or hit[0]["category"] != "shape" or not hit[0].get("locked"):
                    errs.append(f"long: transisi shape di {free[0]:.2f} tidak ditambahkan")
                elif not hit[0].get("sfx"):
                    errs.append("long: transisi tambahan tanpa SFX")
            else:
                errs.append("long: tidak ada titik potong bebas untuk tes tambah transisi")
            cli(rd, "--revise", "ganti shot #3")
            cli(rd, "--revise-apply")
            s4 = latest(out)
            cli(rd, "--revert", "1")
            s5 = latest(out)
            if s5["rev"] != s4["rev"] + 1 or [x["clip"] for x in s5["shots"]] != [x["clip"] for x in s1["shots"]] \
                    or len(s5["transitions"] or []) != ntr1:
                errs.append("long: --revert 1 tidak mengembalikan isi rev1")
            if s4["shots"][2]["clip"] == s1["shots"][2]["clip"] and s4["shots"][2]["src_in"] == s1["shots"][2]["src_in"]:
                errs.append("long: shot #3 tidak berganti")
            res[mode] = f"rev{s4['rev']}"
        if hashlib.md5(open(os.path.join(out, orig), "rb").read()).hexdigest() != h0:
            errs.append(f"{mode}: XML asli ikut berubah")
        rdir = "revisi" if os.path.isdir(os.path.join(out, "revisi")) else \
            sorted(x for x in os.listdir(out) if x.startswith("revisi_lama_"))[-1]
        chat = json.load(open(os.path.join(out, rdir, "chat.json"), encoding="utf-8"))
        if not chat:
            errs.append(f"{mode}: chat.json kosong")
    for e in errs:
        print("  revisi: " + e)
    print(f"  revisi (buat ulang identik, klip/transisi/SFX/zoom/larang klip/pertanyaan): {'OK' if not errs else 'GAGAL'}"
          f"  [{', '.join(f'{k} {v}' for k, v in res.items())}]")
    return not errs


def _frame(path, n, size, seek=None):
    """Frame ke-n (atau detik `seek`) sebagai array RGB WxH."""
    import numpy as np
    w, h = size
    if seek is None:
        args = ["-i", path, "-vf", f"select=eq(n\\,{n}),scale={w}:{h}", "-frames:v", "1"]
    else:
        args = ["-ss", f"{seek:.4f}", "-i", path, "-vf", f"scale={w}:{h}:force_original_aspect_ratio=increase,"
                f"crop={w}:{h}", "-frames:v", "1"]
    r = subprocess.run([ffmpeg(), "-v", "error", *args, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                       capture_output=True)
    return np.frombuffer(r.stdout, dtype=np.uint8).reshape(h, w, 3).astype(float) if len(r.stdout) == w * h * 3 \
        else None


def captions_check(fix):
    """K1: subtitle per kata (Shorts)."""
    sys.path.insert(0, ROOT)
    from autocut_lib import captions as C
    from autocut_lib.beats import merge_number_tokens
    from autocut_lib.media import ffprobe
    errs, info = [], ""
    fake = [{"w": "lima", "s": .35, "e": .5}, {"w": "ribu", "s": .5, "e": .7}, {"w": "mAh,", "s": .75, "e": 1.0},
            {"w": "Rp", "s": 1.45, "e": 1.5}, {"w": "2,5", "s": 1.5, "e": 1.7}, {"w": "juta.", "s": 1.7, "e": 1.9},
            {"w": "2026", "s": 2, "e": 2.2}, {"w": "kenapa?", "s": 2.3, "e": 2.6}, {"w": "Airtel", "s": 2.7, "e": 3}]
    got = [t["text"] for t in C.tokens(merge_number_tokens(fake), {"airtel": "itel"})]
    if got != ["5.000MAH", "RP 2,5 JUTA", "2026", "KENAPA?", "ITEL"]:
        errs.append(f"token: {got}")
    tl = C.timeline([{"text": "A", "s": 0, "e": .3, "num": False}, {"text": "B", "s": .5, "e": .8, "num": False},
                     {"text": "C", "s": 2, "e": 2.2, "num": False}], 3.0, 25, 1.0, [(30, 40)])
    if [(u["text"], u["f0"], u["f1"], u["hook"]) for u in tl] != [("A", 0, 12, True), ("B", 12, 24, True),
                                                                    ("C", 50, 59, False)]:
        errs.append(f"timeline: {[(u['text'], u['f0'], u['f1'], u['hook']) for u in tl]}")
    rd = os.path.join(WORK, "captions", "short")
    out = run(ROOT, "short", rd, fix, graphics=True, extra={"captions": {"enabled": True}})
    plan = json.load(open(os.path.join(out, "captions_plan.json"), encoding="utf-8"))
    gplan = json.load(open(os.path.join(out, "graphics_plan.json"), encoding="utf-8"))
    shown = [(g["start_frame"], g["end_frame"]) for g in gplan if g["status"] != "dibatalkan"]
    srt = open(os.path.join(out, "Tes short.srt"), encoding="utf-8").read().strip().split("\n\n")
    nwords = sum(len(x["words"]) for x in plan)
    if len(srt) != nwords:
        errs.append(f"SRT {len(srt)} cue, timeline {nwords}")
    for x in plan:
        f = os.path.join(out, "captions", x["row"] + ".mov")
        if not os.path.exists(f):
            errs.append(f"{x['row']}.mov tidak ada")
            continue
        r = subprocess.run([ffprobe(), "-v", "error", "-count_frames", "-show_entries",
                            "stream=codec_name,pix_fmt,nb_read_frames", "-of", "json", f], capture_output=True, text=True)
        stv = json.loads(r.stdout)["streams"][0]
        if stv["codec_name"] != "prores" or "yuva" not in stv["pix_fmt"] or \
                int(stv["nb_read_frames"]) != x["end_frame"] - x["start_frame"]:
            errs.append(f"{x['row']}: {stv} vs {x['end_frame'] - x['start_frame']} frame")
    st = json.load(open(os.path.join(out, "autocut_state.json"), encoding="utf-8"))
    for c in st.get("captions") or []:
        for u in c["words"]:
            a, b = c["start_frame"] + u["f0"], c["start_frame"] + u["f1"]
            if any(a < h1 and b > h0 for h0, h1 in shown):
                errs.append(f"'{u['text']}' tampil bersama grafis ({a}-{b})")
    xml = open(os.path.join(out, "Tes short.xml"), encoding="utf-8").read()
    root = ET.fromstring(xml.split("\n", 2)[2])
    tracks = root.findall("sequence/media/video/track")
    names = [[ci.findtext("name") for ci in t.findall("clipitem")] for t in tracks]
    ci = next((i for i, n in enumerate(names) if n and n[0].startswith("S01")), None)
    gi = next((i for i, n in enumerate(names) if n and n[0].startswith("G01")), None)
    if ci is None or gi is None or ci <= gi or len(names[ci]) != len(plan):
        errs.append(f"track subtitle salah: {names}")
    if "Subtitle per kata" not in open(os.path.join(out, "laporan.html"), encoding="utf-8").read():
        errs.append("laporan tanpa bagian subtitle")
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    r = subprocess.run([sys.executable, os.path.join(ROOT, "autocut.py"), "-c", os.path.join(rd, "config.yaml"),
                        "--revise", "ganti shot #2 jadi close up layar", "--yes"], cwd=rd, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env=env)
    rx = [os.path.join(out, "revisi", "rev2", x) for x in os.listdir(os.path.join(out, "revisi", "rev2"))
          if x.endswith(".xml")] if os.path.isdir(os.path.join(out, "revisi", "rev2")) else []
    if not rx or "S01.mov" not in open(rx[0], encoding="utf-8").read():
        errs.append("XML revisi tanpa subtitle: " + (r.stdout + r.stderr)[-600:])
    r = subprocess.run([sys.executable, os.path.join(ROOT, "autocut.py"), "-c", os.path.join(rd, "config.yaml"),
                        "--preview"], cwd=rd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    pv = os.path.join(out, "revisi", "rev2", "preview.mp4")
    if r.returncode != 0 or not os.path.exists(pv):
        errs.append("preview gagal: " + (r.stdout + r.stderr)[-600:])
    else:
        x = next(x for x in st["captions"] if len(x["words"]) > 2)
        u = x["words"][1]
        t = (x["start_frame"] + (u["f0"] + u["f1"]) / 2) / 25.0
        a = _frame(pv, 1, (540, 960), seek=t)
        y0, y1 = int(960 * 0.50), int(960 * 0.62)
        band = a[y0:y1, 40:500]
        if not ((band > 240).all(axis=2).sum() > 150):
            errs.append(f"preview: teks subtitle tidak terlihat di {t:.2f} dtk")
    lo = run(ROOT, "long", os.path.join(WORK, "captions", "long"), fix, extra={"captions": {"enabled": True}})
    if os.path.isdir(os.path.join(lo, "captions")) or "S01.mov" in open(os.path.join(lo, "Tes long.xml"),
                                                                       encoding="utf-8").read():
        errs.append("mode panjang ikut diberi subtitle")
    info = f"{len(plan)} klip, {nwords} kata"
    for e in errs:
        print("  subtitle: " + e)
    print(f"  subtitle per kata K1 (token, timeline, render, track, tanpa tabrakan grafis, SRT, revisi, preview): "
          f"{'OK' if not errs else 'GAGAL'}  [{info}]")
    return not errs


def keyword_check(fix):
    """K2: judul kata kunci (graphics.onscreen_style keyword + keyword_auto_place, Shorts)."""
    sys.path.insert(0, ROOT)
    from autocut_lib import grafis as G, sfx as X
    from autocut_lib.media import ffprobe
    errs = []
    g = G.from_onscreen_text("HP 2 Juta / Layar di belakang?!", "keyword")
    if g["type"] != "keyword" or g["data"] != {"text": "HP 2 Juta", "sub": "Layar di belakang?!",
                                                "anim": "slide_cross", "color": "accent"}:
        errs.append(f"konversi: {g}")
    if G.from_onscreen_text("Sayangnya lemot", "keyword")["data"].get("color") != "danger":
        errs.append("kata negatif tidak jadi danger")
    if G.from_onscreen_text("90Hz", "keyword")["data"]["anim"] != "zoom_blur":
        errs.append("angka pendek tidak zoom_blur")
    if G.from_onscreen_text("5000 mAh")["type"] != "big_number":
        errs.append("gaya classic berubah")
    _, e = G.validate("S1", {"type": "keyword", "data": {"text": "X", "anim": "spin", "color": "ungu", "angle": 120}})
    if len(e) != 3:
        errs.append(f"validasi: {e}")
    if X.key_offset({"type": "keyword", "data": {"anim": "slide_cross"}}) != 0.4 or \
            X.graphic_kinds(X.scfg({})["graphics"], {"type": "keyword", "data": {"color": "danger"}})[0] != "impact":
        errs.append("SFX keyword")
    g = G.from_onscreen_text("3 Jutaan -> Aman?", "keyword")["data"]
    if (g["anim"], g["from"], g["text"]) != ("scramble", "3 Jutaan", "Aman?"):
        errs.append(f"konversi scramble: {g}")
    st_g = {"type": "keyword", "dur": 2.0, "data": G.from_onscreen_text("Siang / Malam / Zoom", "keyword")["data"]}
    if st_g["data"].get("anim") != "stack" or X.repeats(st_g) != [0.3, 0.6]:
        errs.append(f"stack: {st_g['data']} {X.repeats(st_g)}")
    ex = X.expand([{"start": 1.0, "end": 1.2, "key": 1.05, "repeat": [0.3, 0.6]}])
    if [round(x["start"], 2) for x in ex] != [1.0, 1.3, 1.6]:
        errs.append(f"expand: {ex}")
    if X.key_offset({"type": "keyword", "data": {"anim": "scramble", "from": "A"}}) != 0.35:
        errs.append("kunci scramble")
    _, e = G.validate("S1", {"type": "keyword", "data": {"text": "X", "anim": "stack", "items": ["a"]}})
    if len(e) != 1:
        errs.append(f"validasi stack: {e}")
    from autocut_lib import motion as M
    kd = os.path.join(WORK, "keyword", "anim")
    its = []
    c = G.from_onscreen_text("Follow @gwigwicom", "keyword")
    if c != {"type": "cta", "data": {"text": "FOLLOW", "handle": "@gwigwicom"}, "position": "bottom", "converted": True} \
            or G.from_onscreen_text("Follow", "classic")["type"] != "pop_text":
        errs.append(f"konversi cta: {c}")
    if X.key_offset({"type": "cta", "data": {}}) != 0.7:
        errs.append("kunci SFX cta")
    pd = os.path.join(WORK, "keyword", "foto")
    os.makedirs(os.path.join(pd, "sampel"), exist_ok=True)
    for i in range(3):
        subprocess.run([ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=800x600", "-vf", f"hue=h={i * 90}",
                        "-frames:v", "1", os.path.join(pd, "sampel", f"s{i}.jpg")], check=True)
    _, e = G.validate("S1", {"type": "photo_cards", "data": {"images": ["a.jpg"]}})
    if len(e) != 1:
        errs.append(f"validasi photo_cards: {e}")
    pc, miss = G.photo_paths({"folder": "sampel"}, [pd])
    if len(pc) != 3 or miss or G.photo_paths({"images": ["sampel/s0.jpg", "zzz.jpg"]}, [pd])[1] != "zzz.jpg":
        errs.append(f"photo_paths: {pc} {miss}")
    if G.card_step({"image_paths": pc}, 1.2) != 0.3 or \
            X.repeats({"type": "photo_cards", "dur": 1.2, "data": {"image_paths": pc}}) != [0.3, 0.6]:
        errs.append("jeda/SFX photo_cards")
    raws = [{"type": "keyword", "data": {"text": "AMAN?", "from": "3 JUTAAN", "anim": "scramble"}},
            {"type": "photo_cards", "data": {"images": ["x"], "image_paths": pc, "caption": "Kamera"}},
            {"type": "window", "data": {"image": "x", "image_path": pc[0], "title": "AnTuTu"}},
            {"type": "keyword", "data": st_g["data"]}, c,
            {"type": "keyword", "data": {"text": "LEMOT", "color": "danger", "anim": "pop", "echo": True}},
            {"type": "label", "data": {"items": ["itel A300", "Redmi A5"]}}]
    for i, raw in enumerate(raws):
        gg, e = G.validate(f"K{i}", raw)
        its.append({"row": f"K{i}", "status": "ok", "start": 0, "dur": 1.2, "start_frame": 0, "end_frame": 30,
                    "position": "top", **gg})
    for x in M.render_graphics({"graphics": {}}, its, 1080, 1920, 25, kd):
        f = os.path.join(kd, x["file"])
        a0, a1 = _frame(f, 1, (108, 192), seek=0.0), _frame(f, 1, (108, 192), seek=1.1)
        if a0 is None or a1 is None or (a0 == a1).all():
            errs.append(f"{x['type']} {x['data'].get('anim', '')}: frame awal = akhir (tidak beranimasi)")
        if x["type"] in ("photo_cards", "window") and (a1 is None or (a1[60:130, 20:90] > 40).any(axis=2).sum() < 1500):
            errs.append(f"{x['type']}: gambar tidak terlihat")
        if x["data"].get("echo"):                         # gema merah lebar di luar huruf judul
            a2 = _frame(f, 1, (108, 192), seek=0.6)
            if a2 is None or (a2[:, :8, 0] > 25).sum() < 3:
                errs.append("gema danger tidak terlihat di tepi frame")
    lb = G.from_onscreen_text("itel A300 vs Redmi A5", "keyword")
    if lb != {"type": "label", "data": {"items": [{"text": "itel A300"}, {"text": "Redmi A5"}]}, "converted": True}:
        errs.append(f"konversi label: {lb}")
    _, e = G.validate("S1", {"type": "label", "data": {"items": [{"text": "A", "x": 2}]}})
    if len(e) != 1:
        errs.append(f"validasi label: {e}")
    if X.repeats({"type": "label", "dur": 2, "data": {"items": [{"text": "a"}, {"text": "b"}, {"text": "c"}]}}) != [0.12, 0.24]:
        errs.append("SFX label per item")
    rd = os.path.join(WORK, "keyword", "short")
    sbk = json.load(open(STORYBOARD, encoding="utf-8"))
    sbk["storyboard"][4]["onscreen_text"] = "itel vs Redmi"          # S5 -> label di atas 2 objek
    os.makedirs(os.path.join(WORK, "keyword"), exist_ok=True)
    sbp = os.path.join(WORK, "keyword", "storyboard_label.json")      # di luar rd (run() mengosongkan rd)
    json.dump(sbk, open(sbp, "w", encoding="utf-8"), ensure_ascii=False)
    out = run(ROOT, "short", rd, fix, storyboard=sbp, extra={
        "graphics": {"enabled": True, "onscreen_style": "keyword", "keyword_auto_place": True},
        "captions": {"enabled": True}})
    gplan = json.load(open(os.path.join(out, "graphics_plan.json"), encoding="utf-8"))
    shown = [x for x in gplan if x["status"] != "dibatalkan"]
    lab = [x for x in shown if x["type"] == "label"]
    if len(lab) != 1 or [(i.get("x"), i.get("y")) for i in lab[0]["data"]["items"]] != [(0.33, 0.45), (0.67, 0.45)] \
            or not os.path.exists(os.path.join(out, "label_layout.json")):
        errs.append(f"label S5 (posisi vision mock): {lab}")
    elif not (lab[0].get("sfx") or {}).get("repeat") and os.path.isdir(str((json.load(open(os.path.join(
            out, "autocut_state.json"), encoding="utf-8")).get("config") or {}).get("sfx", {}).get("folder") or "-")):
        errs.append("SFX label tanpa bunyi per item")
    if not shown or any(x["type"] not in ("keyword", "label") for x in gplan):
        errs.append(f"tipe grafis: {[x['type'] for x in gplan]}")
    if not os.path.exists(os.path.join(out, "keyword_layout.json")) or \
            any(x.get("position") not in ("top", "center", "bottom", "left", "right") for x in shown
                if x["type"] == "keyword"):
        errs.append(f"posisi: {[x.get('position') for x in shown]}")
    if any(x["type"] == "keyword" and abs(x["data"].get("angle") or 0) > 45 and x["position"] not in ("left", "right") for x in shown):
        errs.append("teks tegak tidak di pita samping")
    for x in shown:
        f = os.path.join(out, x.get("file") or "-")
        r = subprocess.run([ffprobe(), "-v", "error", "-show_entries", "stream=codec_name,pix_fmt", "-of", "json", f],
                           capture_output=True, text=True)
        stv = (json.loads(r.stdout or "{}").get("streams") or [{}])[0]
        if stv.get("codec_name") != "prores" or "yuva" not in stv.get("pix_fmt", ""):
            errs.append(f"{x['row']}: {stv}")
    st = json.load(open(os.path.join(out, "autocut_state.json"), encoding="utf-8"))
    cap = [(c["start_frame"] + u["f0"], c["start_frame"] + u["f1"]) for c in st.get("captions") or [] for u in c["words"]]
    top = [x for x in shown if x["position"] == "top"]
    if top and not any(a < x["end_frame"] and b > x["start_frame"] for x in top for a, b in cap):
        errs.append("subtitle hilang saat judul di atas")
    for x in shown:
        if x["position"] != "top" and any(a < x["end_frame"] and b > x["start_frame"] for a, b in cap):
            errs.append(f"subtitle bertumpuk dengan judul {x['row']} ({x['position']})")
    if "G01_keyword.mov" not in open(os.path.join(out, "Tes short.xml"), encoding="utf-8").read():
        errs.append("XML tanpa klip keyword")
    info = ", ".join(f"{x['row']} {x['data'].get('anim', x['type'])}/{x['position']}" for x in shown)
    for e in errs:
        print("  keyword: " + e)
    print(f"  judul kata kunci K2-K4c (konversi, validasi, posisi AI, scramble/stack/cta/gema/label/kartu foto/jendela, subtitle, SFX): "
          f"{'OK' if not errs else 'GAGAL'}  [{info}]")
    return not errs


def preview_check(fix):
    """P1: preview MP4 dari status (rev1 & revisi): frame = sequence, isi frame dari klip & detik yang benar,
    cache potongan, revisi hanya merender shot yang berubah, XML tidak berubah."""
    sys.path.insert(0, ROOT)
    from autocut_lib.export_xml import XmlBuilder
    from autocut_lib.media import ffprobe, probe
    errs = []
    d, sx = make_transition_assets(), make_sfx_assets()
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    info = []
    for mode in ("long", "short"):
        rd = os.path.join(WORK, "preview", mode)
        out = run(ROOT, mode, rd, fix, zoom=mode == "short", graphics=mode == "short", transitions=d, sfx=sx)
        xml = [x for x in os.listdir(out) if x.lower().endswith(".xml")][0]
        xml_before = open(os.path.join(out, xml), "rb").read()

        def cli(*a):
            r = subprocess.run([sys.executable, os.path.join(ROOT, "autocut.py"), "-c", os.path.join(rd, "config.yaml"),
                                *a], cwd=rd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
            if r.returncode != 0:
                errs.append(f"{mode} {a}: gagal\n{(r.stdout + r.stderr)[-1500:]}")
            return r.stdout
        pv = os.path.join(out, "preview.mp4")
        if os.path.exists(pv):
            errs.append(f"{mode}: preview dibuat padahal preview.auto mati")
        log1 = cli("--preview")
        if not os.path.exists(pv):
            errs.append(f"{mode}: preview.mp4 tidak dibuat")
            continue
        st = json.load(open(os.path.join(out, "autocut_state.json"), encoding="utf-8"))
        fps = 25.0
        B = XmlBuilder(fps)
        total = B.f(MODES[mode][1])
        p = probe(pv)
        r = subprocess.run([ffprobe(), "-v", "error", "-count_frames", "-select_streams",
                            "v:0", "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", pv],
                           capture_output=True, text=True)
        nf = int((r.stdout.strip() or "0").split(",")[0])
        W, H = p["width"], p["height"]
        if nf != total or not p["has_audio"] or min(W, H) != 540:
            errs.append(f"{mode}: {nf} frame (harus {total}), audio {p['has_audio']}, ukuran {W}x{H}")
        if open(os.path.join(out, xml), "rb").read() != xml_before:
            errs.append(f"{mode}: XML berubah setelah preview")
        if mode == "long":                         # isi frame = klip & detik yang benar (shot tanpa zoom/transisi)
            busy = [(t["start"] - 0.1, t["end"] + 0.1) for t in st.get("transitions") or []]
            ok = 0
            for s in st["shots"]:
                rin, rout = B.f(s["rec_in"]), B.f(s["rec_out"])
                fi = (rin + rout) // 2
                if s.get("zoom") or rout - rin < 10 or any(a <= fi / fps <= b for a, b in busy):
                    continue
                c = st["clips"][s["clip"]]
                sin = max(0, min(B.f(s["src_in"]), B.f(c["duration"]) - (rout - rin)))
                src_t = (sin + fi - rin) / fps
                got = _frame(pv, fi, (W, H))
                want = _frame(s["path"], 0, (W, H), seek=src_t)
                other = _frame(s["path"], 0, (W, H), seek=max(0.0, src_t + (3 if src_t + 3 < c["duration"] else -3)))
                if got is None or want is None or other is None:
                    errs.append(f"long: frame shot {s['clip']} tidak terbaca")
                    break
                y0 = H // 6                         # tanpa cap PREVIEW di atas
                e1 = abs(got[y0:] - want[y0:]).mean()
                e2 = abs(got[y0:] - other[y0:]).mean()
                if not (e1 < 12 and e1 < e2 * 0.6):
                    errs.append(f"long: frame {fi} bukan {s['clip']} detik {src_t:.2f} (beda {e1:.1f} vs {e2:.1f})")
                ok += 1
                if ok >= 3:
                    break
            if ok == 0:
                errs.append("long: tidak ada shot yang bisa dicek isinya")
        log2 = cli("--preview")
        if "Potongan: 0 dirender" not in log2:
            errs.append(f"{mode}: preview kedua tidak memakai cache: {log2[-300:]}")
        rep = open(os.path.join(out, "laporan.html"), encoding="utf-8").read()
        if rep.count("<!--autocut-preview-->") != 1 or 'src="preview.mp4"' not in rep:
            errs.append(f"{mode}: pemutar preview di laporan.html tidak ada / dobel ({rep.count('<!--autocut-preview-->')})")
        cli("--yes", "--revise", "ganti shot #2 jadi close up layar")
        log3 = cli("--preview")
        n_rev = json.load(open(os.path.join(out, "revisi", "rev2", "autocut_state.json"), encoding="utf-8"))["rev"]
        if not os.path.exists(os.path.join(out, "revisi", "rev2", "preview.mp4")) or n_rev != 2 \
                or "Potongan: 1 dirender" not in log3:
            errs.append(f"{mode}: preview revisi tidak hanya merender shot yang berubah: {log3[-300:]}")
        # P3: preview.auto -> revisi berikutnya langsung punya preview.mp4 (tanpa --preview)
        cpath = os.path.join(rd, "config.yaml")
        c = json.load(open(cpath, encoding="utf-8"))
        c["preview"] = {"auto": True}
        json.dump(c, open(cpath, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        log4 = cli("--yes", "--revise", "ganti shot #3 jadi close up layar")
        if not os.path.exists(os.path.join(out, "revisi", "rev3", "preview.mp4")) or "Preview :" not in log4:
            errs.append(f"{mode}: preview.auto tidak membuat preview rev3: {log4[-300:]}")
        info.append(f"{mode} {W}x{H} {nf} frame")
    for e in errs:
        print("  preview: " + e)
    print(f"  preview P1-P3 (frame = sequence, isi frame benar, cache, revisi 1 shot, XML tetap): "
          f"{'OK' if not errs else 'GAGAL'}  [{', '.join(info)}]")
    return not errs


def learn_check(fix):
    """R4: larangan klip permanen + belajar dari revisi (revisi.learn)."""
    sys.path.insert(0, ROOT)
    from autocut_lib import revisi
    from autocut_lib.config import load_config
    errs = []
    d, sx = make_transition_assets(), make_sfx_assets()
    rd = os.path.join(WORK, "revisi_learn")
    lib = os.path.join(WORK, "revisi_learn_lib")
    shutil.rmtree(lib, ignore_errors=True)
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    out = run(ROOT, "long", rd, fix, transitions=d, sfx=sx,
              extra={"style": {"library_dir": lib.replace("\\", "/")}, "revisi": {"learn": True}})

    def cli(*a):
        r = subprocess.run([sys.executable, os.path.join(ROOT, "autocut.py"), "-c", os.path.join(rd, "config.yaml"), *a],
                           cwd=rd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
        if r.returncode != 0:
            errs.append(f"{a}: gagal\n{(r.stdout + r.stderr)[-1500:]}")
        return r.stdout
    cfg = load_config(os.path.join(rd, "config.yaml"))
    s1 = revisi.load_state(out)
    cli("--yes", "--revise", "ganti shot #3 jadi close up layar belakang")
    L = json.load(open(os.path.join(lib, "learned.json"), encoding="utf-8")) if os.path.exists(os.path.join(lib, "learned.json")) else {}
    cors = (L.get("corrections") or {}).get("revisi:Tes long", [])
    if len(cors) != 1 or cors[0]["vo"] != s1["shots"][2]["text"][:160] or "close up" not in cors[0]["editor_desc"]:
        errs.append(f"koreksi dari revisi tidak tercatat benar: {cors}")
    from autocut_lib.learn import StyleGuide
    if not StyleGuide(cfg, "h").corrections_for(s1["shots"][2]["text"]):
        errs.append("koreksi dari revisi tidak terbaca StyleGuide (pemilih shot video panjang)")
    if revisi.suggestions(cfg):
        errs.append("saran default muncul sebelum ada pola")
    cli("--yes", "--revise", "sfx terlalu keras")
    cli("--yes", "--revise", "sfx terlalu keras")
    cli("--yes", "--revise", "transisinya kebanyakan")
    cli("--yes", "--revise", "transisinya kebanyakan")
    sg = {x["kind"]: x for x in revisi.suggestions(cfg)}
    if (sg.get("sfx_gain") or {}).get("delta") != -4 or sg["sfx_gain"]["config"]["sfx"]["level_db"] != -16:
        errs.append(f"saran volume SFX salah: {sg.get('sfx_gain')}")
    if (sg.get("frequency") or {}).get("value") != "jarang":
        errs.append(f"saran frekuensi salah: {sg.get('frequency')}")
    revisi.clear_pref(cfg, "sfx_gain")
    if any(x["kind"] == "sfx_gain" for x in revisi.suggestions(cfg)):
        errs.append("saran volume SFX tidak hilang setelah diabaikan")
    # pilih footage pengganti dengan gambar (v0.9.25): kandidat -> AI vision, klip yang ditolak diingat per shot
    st0 = revisi.load_state(out)
    first = [st0["shots"][1]["clip"], round(st0["shots"][1]["src_in"], 2)]
    cli("--yes", "--revise", "ganti shot #2 jadi close up layar")
    h = json.load(open(os.path.join(out, "revisi", "chat.json"), encoding="utf-8"))[-1]
    o = h["ops"][0]
    if not (o.get("_vision") and o.get("thumb") and o.get("at_t") is not None) or "terlihat:" not in " ".join(h["changes"]):
        errs.append(f"replace_shot tidak lewat pilihan dengan gambar: {o} {h['changes']}")
    cli("--yes", "--revise", "ganti shot #2 jadi close up layar")
    cli("--yes", "--revise", "ganti shot #2 jadi close up layar")
    s2 = revisi.load_state(out)["shots"][1]
    L2 = s2["rec_out"] - s2["rec_in"]
    rj = s2.get("rejected") or []
    if first not in rj or len(rj) != 3 or any(c == s2["clip"] and abs(t - s2["src_in"]) < L2 + 2 for c, t in rj) \
            or len({tuple(x) for x in rj}) != 3:
        errs.append(f"momen yang ditolak tidak diingat: sekarang {s2['clip']}@{s2['src_in']}, ditolak {rj}")
    n_rev = revisi.load_state(out)["rev"]
    cli("--yes", "--revise", "ganti shot #2 jadi zzz")
    h = json.load(open(os.path.join(out, "revisi", "chat.json"), encoding="utf-8"))[-1]
    if revisi.load_state(out)["rev"] != n_rev or "tidak ditemukan" not in " ".join(h.get("problems") or []):
        errs.append(f"footage tidak cocok tetap dipasang / tanpa pesan: {h.get('problems')}")
    inf = revisi.info(out)
    if not any(x.get("pics") for x in inf["chat"]):
        errs.append("thumbnail klip pengganti tidak ada di riwayat chat")
    from autocut_lib import providers as P
    seen = {}
    orig = P.Mock.chat if hasattr(P, "Mock") else None
    if orig:
        def spy(self, system, prompt, images=None, max_tokens=2000):
            if "TASK:REVISE" in prompt:
                seen["p"] = prompt
            return orig(self, system, prompt, images, max_tokens)
        P.Mock.chat = spy
        try:
            revisi.propose(cfg, out, "kenapa shot #2 begitu?")
        finally:
            P.Mock.chat = orig
        if "PERCAKAPAN SEBELUMNYA" not in seen.get("p", "") or "zzz" not in seen.get("p", ""):
            errs.append("riwayat chat tidak masuk ke prompt revisi")
    ban = revisi.load_state(out)["shots"][0]
    cli("--yes", "--revise", f"jangan pakai klip {ban['clip']} selamanya")
    bl = revisi.blocklist(cfg)
    if len(bl) != 1 or next(iter(bl.values()))["path"] != ban["path"]:
        errs.append(f"larangan permanen tidak tersimpan: {bl}")
    log = cli()                                   # proses AutoCut biasa lagi
    plan = json.load(open(os.path.join(out, "plan.json"), encoding="utf-8"))
    if any(x["path"] == ban["path"] for x in plan["shots"]) or "daftar larangan permanen" not in log:
        errs.append("proses berikutnya masih memakai klip yang dilarang selamanya")
    if not revisi.unblock_clip(cfg, next(iter(bl))) or revisi.blocklist(cfg):
        errs.append("larangan permanen tidak bisa dihapus")
    for e in errs:
        print("  belajar: " + e)
    print(f"  revisi R4 (koreksi -> learned.json/StyleGuide, saran default SFX & frekuensi, larangan permanen): "
          f"{'OK' if not errs else 'GAGAL'}")
    return not errs


def sfx_check(fix):
    from autocut_lib import sfx as sfxmod
    errs = []
    d = make_sfx_assets()
    if sfxmod.kinds_of("popclicktick", {"pop", "click", "tick", "whoosh"}) != ["click", "pop", "tick"] or \
            sfxmod.kinds_of("230 mixed sound effcts", set(sfxmod.DEFAULTS["graphics"]["pop_text"]) | {"whoosh"}):
        errs.append("nama subfolder gabungan (popclicktick) tidak dikenali / pack lain ikut terpakai")
    lib = sfxmod.load(d, {"whoosh", "glitch"}, force=True)
    names = {k: sorted(x["name"] for x in v) for k, v in lib.items()}
    if names != {"glitch": ["gl1"], "whoosh": ["w1", "w2"]}:
        errs.append(f"pustaka SFX: {names}")
    w1 = next((x for x in lib.get("whoosh", []) if x["name"] == "w1"), {})
    if abs(w1.get("peak", 0) - 0.4) > 0.03 or not w1.get("onset", 1) < 0.4 < w1.get("end", 0):
        errs.append(f"profil w1: {w1}")
    sb = json.load(open(STORYBOARD, encoding="utf-8"))
    for r in sb["storyboard"]:
        if r["id"] == "S5":                  # transisi S5 (14,7 dtk): VO sekitarnya memuat "Kekurangannya"
            r["transition"] = "shape"          # -> nada kecewa (mock) -> SFX dari folder kecewa
            r["onscreen_text"] = ""
    os.makedirs(os.path.join(WORK, "sfx"), exist_ok=True)
    sbp = os.path.join(WORK, "sfx", "storyboard-sfx.json")
    json.dump(sb, open(sbp, "w", encoding="utf-8"), ensure_ascii=False)
    out = run(ROOT, "short", os.path.join(WORK, "sfx", "short"), fix, transitions=make_transition_assets(), sfx=d,
              graphics=True, storyboard=sbp)
    plan = json.load(open(os.path.join(out, "transitions_plan.json"), encoding="utf-8"))
    if not plan or not all(x.get("sfx") for x in plan):
        errs.append(f"transisi tanpa SFX: {[(x['time'], bool(x.get('sfx'))) for x in plan]}")
    for x in plan:
        s = x.get("sfx") or {}
        if "meme" in s.get("rel", ""):
            errs.append("SFX meme dipakai")
        if x["category"] == "glitch" and s.get("kind") != "glitch":
            errs.append(f"glitch {x['time']} dapat {s.get('kind')}")
        prof = lib.get(s.get("kind"), [])
        p = next((q for q in prof if q["rel"] == s.get("rel")), None)
        if p and abs((s["start"] - p["onset"] + p["peak"]) - x["time"]) > 0.005:
            errs.append(f"puncak SFX tidak di titik potong {x['time']}: {s}")
    xmls = [f for f in os.listdir(out) if f.lower().endswith(".xml")]
    atr = ET.parse(os.path.join(out, xmls[0])).getroot().find("sequence/media/audio").findall("track")
    sx = [c for t in atr[1:] for c in t.findall("clipitem")]
    if any(c.find(".//effectid").text != "audiolevels" for c in sx):
        errs.append("XML: klip SFX tanpa Audio Levels")
    if "SFX</th>" not in open(os.path.join(out, "laporan.html"), encoding="utf-8").read():
        errs.append("laporan tanpa kolom SFX")
    # tahap 3: grafis
    from autocut_lib.sfx import KEY
    gp = json.load(open(os.path.join(out, "graphics_plan.json"), encoding="utf-8"))
    rows = json.load(open(os.path.join(out, "sfx_plan.json"), encoding="utf-8"))
    g_sfx = [r for r in rows if not r["for"].startswith("transisi")]
    rendered = [g for g in gp if g["status"] != "dibatalkan" and g.get("file")]
    if len(g_sfx) != len(rendered):
        errs.append(f"SFX grafis {len(g_sfx)}, grafis dirender {len(rendered)}")
    allp = {x["rel"]: x for v in sfxmod.load(d, {"pop", "kecewa", "whoosh", "glitch"}).values() for x in v}
    for r in g_sfx:
        row, tp = r["for"].split(" ", 1)
        g = next(g for g in gp if g["row"] == row and g["type"] == tp)
        if abs(r["key"] - (g["start"] + KEY.get(tp, 0.1))) > 0.002:
            errs.append(f"{row}: momen kunci {r['key']} vs grafis {g['start']}")
        p_ = allp[r["rel"]]
        if abs(r["start"] - p_["onset"] + p_["peak"] - r["key"]) > 0.005:
            errs.append(f"{row}: puncak SFX tidak di momen kunci")
        if r["tone"] == "kecewa" and r["kind"] != "kecewa":
            errs.append(f"{row}: nada kecewa tapi SFX {r['kind']}")
        if r["tone"] != "kecewa" and r["kind"] not in ("pop", "click"):
            errs.append(f"{row}: {tp} dapat {r['kind']}")
    if not any(r["tone"] == "kecewa" for r in rows):
        errs.append(f"tidak ada titik bernada kecewa (mock): {[(r['for'], r['tone']) for r in rows]}")
    xsfx = sum(len(t.findall("clipitem")) for t in atr[1:])
    if xsfx != len(rows):
        errs.append(f"XML {xsfx} klip SFX, sfx_plan {len(rows)}")
    if "Sound effect (" not in open(os.path.join(out, "laporan.html"), encoding="utf-8").read():
        errs.append("laporan tanpa bagian Sound effect")
    for e in errs:
        print("  sfx: " + e)
    print(f"  SFX transisi + grafis (profil, pilihan, puncak, nada VO, XML, laporan): {'OK' if not errs else 'GAGAL'}")
    return not errs


def transitions_check(fix):
    from autocut_lib import transisi
    errs = []
    d = make_transition_assets()
    assets = transisi.load_assets(d, force=True)
    if sorted(assets) != ["glitch", "light_leaks", "shape"] or len(assets["shape"]) != 1:
        errs.append(f"aset: { {k: [a['name'] for a in v] for k, v in assets.items()} }")
    g1 = next(a for a in assets["glitch"] if a["name"] == "g1")
    if not g1["full"] or not g1["full_from"] <= g1["align"] <= g1["full_to"] or not 0 <= g1["in"] < g1["align"]:
        errs.append(f"profil g1: {g1}")
    rd = os.path.join(WORK, "transitions")
    res = {}
    for mode in ("short", "long"):
        out = run(ROOT, mode, os.path.join(rd, mode), fix, transitions=d, graphics=(mode == "short"))
        plan = json.load(open(os.path.join(out, "transitions_plan.json"), encoding="utf-8"))
        shots = json.load(open(os.path.join(out, "plan.json"), encoding="utf-8"))["shots"]
        res[mode] = plan
        if not plan:
            errs.append(f"{mode}: tidak ada transisi")
            continue
        cuts = {round(s["rec_in"], 3) for s in shots}
        for x in plan:
            if round(x["time"], 3) not in cuts:
                errs.append(f"{mode}: {x['time']} bukan titik potong")
            if not x["start"] < x["time"] < x["end"]:
                errs.append(f"{mode}: jendela {x['start']}-{x['end']} tidak mengapit {x['time']}")
        gap = 4.0 if mode == "short" else 12.0
        ts = [x["time"] for x in plan]
        if any(b - a < gap - 1e-6 for a, b in zip(ts, ts[1:])):
            errs.append(f"{mode}: jarak antartransisi < {gap}: {ts}")
        if any(a["end"] > b["start"] + 1e-6 for a, b in zip(plan, plan[1:])):
            errs.append(f"{mode}: transisi bertumpuk")
        xmls = [f for f in os.listdir(out) if f.lower().endswith(".xml")]
        trs = ET.parse(os.path.join(out, xmls[0])).getroot().find("sequence/media/video").findall("track")
        top = trs[-1].findall("clipitem")
        if len(top) != len(plan) or any(c.findtext("alphatype") != "straight" for c in top):
            errs.append(f"{mode}: track atas XML {len(top)} klip, rencana {len(plan)}")
        if mode == "short":
            sc = top[0].find(".//parameter[parameterid='scale']/value") if top else None
            if sc is None or abs(float(sc.text) - 1066.667) > 0.01:
                errs.append(f"short: scale transisi {None if sc is None else sc.text} (harus 1066.667)")
            if "Transisi (" not in open(os.path.join(out, "laporan.html"), encoding="utf-8").read():
                errs.append("short: laporan tanpa bagian Transisi")
    sh = res.get("short") or []
    if sh and not (sh[0]["row"] == "S2" and sh[0]["category"] == "glitch"):
        errs.append(f"short: transisi pertama {sh[0]['row']} {sh[0]['category']} (harus S2 glitch setelah hook)")
    for e in errs:
        print("  transisi: " + e)
    print(f"  transisi (aset, titik, jenis, XML, laporan): {'OK' if not errs else 'GAGAL'}"
          + f"  [short {len(res.get('short') or [])}, long {len(res.get('long') or [])}]")
    return not errs


def shot_type_check(fix):
    sb = json.load(open(STORYBOARD, encoding="utf-8"))
    for r in sb["storyboard"]:
        if r["id"] == "S7":
            r["shot"] = "top_down_desk: " + r["shot"]
    rd = os.path.join(WORK, "shot_type")
    os.makedirs(rd, exist_ok=True)
    sbp = os.path.join(rd, "storyboard-st.json")
    json.dump(sb, open(sbp, "w", encoding="utf-8"), ensure_ascii=False)
    errs = []
    on = run(ROOT, "short", os.path.join(rd, "on"), fix, storyboard=sbp, shot_type=True)
    off = run(ROOT, "short", os.path.join(rd, "off"), fix, storyboard=sbp)
    idx = json.load(open(os.path.join(rd, "on", "footage", "_autocut_index", "index.json"), encoding="utf-8"))
    st = {os.path.basename(k).split(" ")[0]: c.get("shot_type") for k, c in idx["clips"].items()}
    if st.get("P1081070") != "top_down_desk" or st.get("P1081026") != "macro_detail" or None in st.values():
        errs.append(f"index.json shot_type: {st}")
    idx_off = json.load(open(os.path.join(rd, "off", "footage", "_autocut_index", "index.json"), encoding="utf-8"))
    if any("shot_type" in c for c in idx_off["clips"].values()):
        errs.append("opsi mati tapi index.json punya shot_type")
    p_on = json.load(open(os.path.join(on, "plan.json"), encoding="utf-8"))
    p_off = json.load(open(os.path.join(off, "plan.json"), encoding="utf-8"))
    cid = next(k for k, c in p_on["clips"].items() if os.path.basename(c["path"]).startswith("P1081070"))
    f_on = p_on["allocation"]["fit"].get(f"S7|{cid}")
    f_off = p_off["allocation"]["fit"].get(f"S7|{cid}")
    if f_on is None or f_off is None or abs(f_on - f_off - 0.5) > 1e-6:
        errs.append(f"skor S7|{cid}: dengan shot_type {f_on}, tanpa {f_off} (harus +0,5)")
    if p_on["clips"][cid].get("shot_type") != "top_down_desk":
        errs.append("plan.json clips tanpa shot_type")
    s6 = next((m for m in p_on["missing"] if m["storyboard"] == "S6"), {})
    if s6.get("shot_type") != ["outdoor"] or "outdoor" not in s6.get("need", ""):
        errs.append(f"MISSING S6 tidak menyebut outdoor: {s6}")
    if any("jenis shot" in m.get("need", "") for m in p_off["missing"]):
        errs.append("opsi mati tapi MISSING menyebut jenis shot")
    for e in errs:
        print("  shot_type: " + e)
    print(f"  shot_type (index, katalog, skor +0,5, MISSING): {'OK' if not errs else 'GAGAL'}")
    return not errs


def phase2b_check():
    from autocut_lib import grafis, media, motion
    rd = os.path.join(WORK, "graphic_phase2b")
    os.makedirs(rd, exist_ok=True)
    subprocess.run([ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=800x1000", "-frames:v", "1",
                    os.path.join(rd, "bukti.png")], check=True)
    json.dump({"benchmarks": {"antutu": [{"name": "itel A300+", "value": 412345, "highlight": True},
                                         {"name": "Pembanding", "value": 389000}]}},
              open(os.path.join(rd, "tests.json"), "w", encoding="utf-8"))
    src = {
        "S1": {"type": "compare_labels", "data": {"items": [{"value": "199 g", "sub": "itel", "x": 0.3},
                                                            {"value": "205 g", "sub": "Pembanding", "x": 0.7}],
                                                  "highlight": 0}},
        "S2": {"type": "bar_chart", "data_ref": "tests.json#benchmarks.antutu", "data": {"title": "AnTuTu",
                                                                                        "unit": "poin"}},
        "S3": {"type": "highlight", "data": {"x": 0.6, "y": 0.4, "r": 0.1, "label": "LAYAR 2,01 INCI"}},
        "S4": {"type": "source_card", "data": {"image": "bukti.png", "marks": [{"x": 0.1, "y": 0.4, "w": 0.5,
                                                                              "h": 0.08}], "stamp": "Sumber"}},
        "S5": {"type": "source_card", "data": {"image": "tidak_ada.png"}},
        "S6": {"type": "compare_labels", "data": {"items": [{"value": "1", "x": 2}]}},
        "S7": {"type": "bar_chart", "data": {"bars": [{"name": "a", "value": "banyak"}]}},
    }
    sb = {"path": os.path.join(rd, "sb.json"), "rows": [{"id": k, "onscreen_text": ""} for k in src],
          "graphic_src": src}
    errs = []
    e = grafis.apply_to_storyboard({"graphics": {"enabled": True}, "project": {}}, sb, lambda m: None)
    for rid, msg in (("S5", "tidak ditemukan"), ("S6", "compare_labels.items"), ("S7", "bar_chart.bars")):
        if not any(x.startswith(rid) and msg in x for x in e):
            errs.append(f"{rid}: harusnya error '{msg}', dapat {e}")
    g = {r["id"]: r.get("graphic") for r in sb["rows"]}
    if len((g["S2"] or {}).get("data", {}).get("bars", [])) != 2:
        errs.append(f"S2 bars dari tests.json: {g['S2']}")
    items = []
    for k in ("S1", "S2", "S3", "S4"):
        items.append({"row": k, "type": g[k]["type"], "data": g[k]["data"], "status": "ok", "position": "top",
                      "start": 0.0, "dur": 2.0, "start_frame": 0, "end_frame": 50, "trigger_at": None})
    done = motion.render_graphics({"graphics": {"enabled": True}}, items, 1080, 1920, 25, rd)
    if len(done) != 4:
        errs.append("gagal render: " + "; ".join(f"{x['row']}: {x.get('render_error')}" for x in items
                                                 if not x.get("file")))
    for x in done:
        n = subprocess.run([media.ffprobe(), "-v", "error", "-count_frames", "-show_entries", "stream=nb_read_frames",
                            "-of", "csv=p=0", x["file"]], capture_output=True, text=True).stdout.strip()
        bb = _alpha_bbox(x["png"])
        if int(n) != 50 or not bb:
            errs.append(f"{x['clip']}: {n} frame, isi {bb}")
        elif x["type"] != "highlight" and (bb[2] > 1080 - 140 or bb[3] > 1920 - 480):
            errs.append(f"{x['clip']}: di luar area aman {bb}")
    for x in errs:
        print("  fase 2b: " + x)
    print(f"  fase 2b (compare_labels, bar_chart, highlight, source_card): {'OK' if not errs else 'GAGAL'}")
    return not errs


def suggest_check(fix):
    from autocut_lib import providers, storyboard, usulan
    rd = os.path.join(WORK, "graphic_suggest")
    out = run(ROOT, "short", rd, fix, graphics=True, suggest=True)
    errs = []
    doc = json.load(open(os.path.join(out, "storyboard.suggested.json"), encoding="utf-8"))
    got = {r["id"]: r["graphic"] for r in doc["storyboard"] if r.get("graphic")}
    s2, s6 = got.get("S2") or {}, got.get("S6") or {}
    if set(got) != {"S2", "S6"}:
        errs.append(f"usulan untuk baris {sorted(got)}, harusnya S2 & S6")
    if (s2.get("type"), (s2.get("data") or {}).get("value"), (s2.get("data") or {}).get("unit")) != \
            ("big_number", "2,01", "inci") or s2.get("trigger_word") != "dua koma nol satu":
        errs.append(f"S2: {s2}")
    if s6.get("type") != "box" or not (s6.get("data") or {}).get("text"):
        errs.append(f"S6: {s6}")
    if "Usulan grafis AI (2, belum disetujui)" not in open(os.path.join(out, "laporan.html"), encoding="utf-8").read():
        errs.append("laporan tanpa bagian usulan")
    # AI nakal: mengarang angka, tipe di luar pola, baris tanpa pola -> kode yang menentukan
    tr = json.load(open(os.path.join(out, "transcript.json"), encoding="utf-8"))
    beats = json.load(open(os.path.join(out, "beats.json"), encoding="utf-8"))
    anchors = json.load(open(os.path.join(out, "storyboard_anchors.json"), encoding="utf-8"))
    sb = storyboard.load_storyboard(STORYBOARD)

    class Fake:
        def chat(self, *a, **k):
            return json.dumps({"suggestions": [
                {"row": "S2", "type": "big_number", "value": "9.999", "label": "LAYAR 5 INCI", "confidence": 0.9},
                {"row": "S3", "type": "big_number", "confidence": 0.9},
                {"row": "S6", "type": "from_to", "confidence": 0.9},
                {"row": "S7", "type": "box", "confidence": 0.9}]})
    orig = providers.make
    providers.make = lambda *a, **k: Fake()
    try:
        items = usulan.suggest({"ai": {"planner": "mock"}, "api_keys": {}}, sb, tr, anchors, beats)
    finally:
        providers.make = orig
    by = {x["row"]: x["graphic"] for x in items}
    if set(by) != {"S2"} or by["S2"]["data"]["value"] != "2,01" or "5" in by["S2"]["data"]["label"]:
        errs.append(f"AI nakal tidak disaring: {by}")
    for e in errs:
        print("  usulan: " + e)
    print(f"  usulan grafis AI: {'OK' if not errs else 'GAGAL'} (pola VO, angka dari VO, saring tipe, "
          "storyboard.suggested.json, laporan)")
    return not errs


def data_ref_check(rd):
    """tests.json + data_ref (SPEC bagian 6): nilai, format Indonesia, data storyboard menang, pesan error."""
    from autocut_lib import grafis
    errs = []
    sb = {"path": os.path.join(rd, "storyboard-graphic.json"), "rows": [{"id": f"S{i}", "onscreen_text": ""}
                                                                        for i in range(1, 6)],
          "graphic_src": {
              "S1": {"type": "counter", "data_ref": "tests.json#battery.total", "data": {"label": "TOTAL"}},
              "S2": {"type": "big_number", "data_ref": "tests.json#battery.capacity_mah", "data": {"unit": "mAh"}},
              "S3": {"type": "big_number", "data_ref": "tests.json#battery.sot"},
              "S4": {"type": "big_number", "data_ref": "tidak_ada.json#a"},
              "S5": {"type": "from_to", "data_ref": "tests.json#layar"}}}
    e = grafis.apply_to_storyboard({"graphics": {"enabled": True}, "project": {}}, sb, lambda m: None)
    g = {r["id"]: r.get("graphic") for r in sb["rows"]}
    if not (g["S1"] and g["S1"]["data"]["format"] == "duration" and abs(g["S1"]["data"]["value"] - 37.2667) < 1e-3
            and g["S1"]["data"]["label"] == "TOTAL"):
        errs.append(f"S1 counter dari 37:16: {g['S1']}")
    if not (g["S2"] and g["S2"]["data"]["value"] == "10.000" and g["S2"]["data"]["unit"] == "mAh"
            and g["S2"].get("data_ref")):
        errs.append(f"S2 big_number 10.000 mAh: {g['S2']}")
    for rid, msg in (("S3", "battery.sot tidak ada"), ("S4", "tidak_ada.json tidak ditemukan"),
                     ("S5", "belum punya from, to")):
        if not any(x.startswith(rid) and msg in x for x in e):
            errs.append(f"{rid}: harusnya error '{msg}', dapat {e}")
    for x in errs:
        print("  data_ref: " + x)
    return not errs


def graphic_schema_check(fix):
    from autocut_lib import grafis
    ok = True
    bad = [({"type": "angka"}, "tidak dikenal"), ({"type": "from_to", "data": {"from": "1"}}, "belum punya to"),
           ({"type": "counter", "data": {"value": "x"}}, "harus angka"),
           ({"type": "box", "data": {"text": "a"}, "position": "kiri"}, "position"),
           ({"type": "bar_chart", "data_ref": "tests.json"}, "data_ref")]
    for g, msg in bad:
        _, errs = grafis.validate("SX", g)
        if not any(msg in e for e in errs):
            print(f"  validasi {g} -> {errs} (harusnya ada '{msg}')")
            ok = False
    good, errs = grafis.validate("SX", {"type": "from_to", "trigger_word": "dua puluh enam", "duration_sec": 2.5,
                                        "data": {"from": "61%/jam", "to": "26%/jam"}})
    ok = ok and not errs and good["duration_sec"] == 2.5
    conv = grafis.from_onscreen_text("2,01 INCI")
    ok = ok and conv["type"] == "big_number" and conv["data"]["value"] == "2,01" and conv["data"]["unit"] == "INCI"
    ok = ok and grafis.from_onscreen_text("BERGUNA atau GIMMICK?")["type"] == "pop_text"

    sb = json.load(open(STORYBOARD, encoding="utf-8"))
    for r in sb["storyboard"]:
        if r["id"] in GRAPHIC_ROWS:
            r["graphic"] = GRAPHIC_ROWS[r["id"]]
    rd = os.path.join(WORK, "graphic_schema")
    os.makedirs(rd, exist_ok=True)
    sbp = os.path.join(rd, "storyboard-graphic.json")
    json.dump(sb, open(sbp, "w", encoding="utf-8"), ensure_ascii=False)
    tests_json = {"device": "itel A300+", "layar": {"belakang_inci": 2.01},
                  "battery": {"capacity_mah": 10000, "total": "37:16", "log": []}}
    json.dump(tests_json, open(os.path.join(rd, "tests.json"), "w", encoding="utf-8"))
    ok = data_ref_check(rd) and ok

    def check(on):
        out = run(ROOT, "short", os.path.join(rd, "on" if on else "off"), fix, zoom=on, graphics=on, storyboard=sbp)
        beats = json.load(open(os.path.join(out, "beats.json"), encoding="utf-8"))
        got = {b["storyboard"]: b["graphic"]["type"] for b in beats if b.get("graphic")}
        xmls = [x for x in os.listdir(out) if x.lower().endswith(".xml")]
        names = [m.findtext("name") for m in ET.parse(os.path.join(out, xmls[0])).getroot().iter("marker")]
        if on:
            plan_ok = schedule_check_plan(json.load(open(os.path.join(out, "graphics_plan.json"), encoding="utf-8")),
                                          beats)
            plan = json.load(open(os.path.join(out, "graphics_plan.json"), encoding="utf-8"))
            rend_ok = render_check(out, plan, os.path.join(out, xmls[0]))
            return (got == GRAPHIC_EXPECT and any(n.startswith("[box] KADANG") for n in names) and plan_ok
                    and rend_ok), got
        return not got and not any(n.startswith("[") for n in names), got

    ok = schedule_unit_check() and ok
    on_ok, got = check(True)
    off_ok, _ = check(False)
    if not on_ok:
        print(f"  grafis menyala: dapat {got}")
    ok = ok and on_ok and off_ok
    print(f"  skema, jadwal & render graphic: {'OK' if ok else 'GAGAL'} (validasi, konversi onscreen_text, beats & "
          f"marker, jadwal, render + XML V2; mati = seperti dulu: {'OK' if off_ok else 'GAGAL'})")
    return ok


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ref", default="HEAD", help="git ref (default HEAD) atau folder kode pembanding")
    ap.add_argument("--only", choices=["long", "short"], help="hanya satu mode")
    ap.add_argument("--keep", action="store_true", help="jangan hapus tests/_work/ (untuk diperiksa)")
    a = ap.parse_args()

    fix = make_fixtures()
    ref_dir, tmp = prepare_ref(a.ref)
    all_same = True
    try:
        for mode in ([a.only] if a.only else ["long", "short"]):
            print(f"\n== Mode {'panjang' if mode == 'long' else 'Shorts'}: {a.ref} vs kode sekarang", flush=True)
            # lama & baru dijalankan bergantian di folder YANG SAMA (nama cache thumbnail bergantung pada path)
            rd = os.path.join(WORK, f"{mode}_run")
            old = outputs(run(ref_dir, mode, rd, fix))
            if a.keep:
                shutil.rmtree(rd + "_lama", ignore_errors=True)
                shutil.copytree(rd, rd + "_lama")
            new = outputs(run(ROOT, mode, rd, fix))
            for name in COMPARE + ["XML"]:
                o, n = normalize(old.get(name), rd), normalize(new.get(name), rd)
                if o == n:
                    print(f"  SAMA  {name}")
                    continue
                all_same = False
                print(f"  BEDA  {name}")
                diff = difflib.unified_diff((o or "").splitlines(), (n or "").splitlines(), "lama", "baru", n=1,
                                            lineterm="")
                for line in list(diff)[:40]:
                    print("        " + line)
        print("\n== Uji asap efek zoom (kode sekarang)")
        zoom_ok = all(zoom_smoke(fix, m) for m in ([a.only] if a.only else ["long", "short"]))
        print("\n== Cek padanan kata Shorts")
        zoom_ok = padanan_check() and zoom_ok
        if a.only in (None, "short"):
            print("\n== Skema graphic (kode sekarang)")
            zoom_ok = graphic_schema_check(fix) and zoom_ok
            zoom_ok = suggest_check(fix) and zoom_ok
            zoom_ok = phase2_check(fix) and zoom_ok
            zoom_ok = phase2b_check() and zoom_ok
            zoom_ok = phase3_check(fix) and zoom_ok
            zoom_ok = shot_type_check(fix) and zoom_ok
            zoom_ok = transitions_check(fix) and zoom_ok
            zoom_ok = frequency_check(fix) and zoom_ok
            zoom_ok = revisi_check(fix) and zoom_ok
            zoom_ok = learn_check(fix) and zoom_ok
            zoom_ok = preview_check(fix) and zoom_ok
            zoom_ok = captions_check(fix) and zoom_ok
            zoom_ok = keyword_check(fix) and zoom_ok
            zoom_ok = sfx_check(fix) and zoom_ok
    finally:
        cleanup_ref(tmp)
        if not a.keep:
            for d in os.listdir(WORK) if os.path.isdir(WORK) else []:
                if d != "fixtures":
                    shutil.rmtree(os.path.join(WORK, d), ignore_errors=True)
    print("\nHASIL: " + ("SEMUA SAMA" if all_same else "ADA PERBEDAAN (periksa: disengaja atau bug?)")
          + ("" if zoom_ok else " · uji zoom GAGAL"))
    sys.exit(0 if all_same and zoom_ok else 1)


if __name__ == "__main__":
    main()

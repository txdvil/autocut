"""Template video: aturan visual & tempo per jenis video/bagian review, dipelajari dari editan sendiri.

Bagian dikenali dari nama file VO di project Premiere (mis. "desain - POCO F9 Pro.mp3") dan,
untuk contoh lain, dari kata kunci di kalimat VO.
"""
import collections
import os
import statistics

from . import providers
from .util import extract_json, log, normalize_words, read_json, warn, write_json

# id, nama, kata kunci (nama file VO / kalimat), aturan dasar (dipakai sampai terlatih), orientasi default
SECTIONS = [
    ("full", "Full review", [], [
        "Ikuti urutan bagian review: tiap kalimat pakai visual yang sesuai bagiannya (desain, layar, kamera, performa, baterai, harga).",
        "Pembuka: beauty shot produk paling menarik; penutup: shot produk utuh / wide."], "h"),
    ("intro", "Intro / pembuka", ["intro", "pembuka", "opening", "hook"], [
        "Pakai beauty shot paling sinematik: orbit, slider, close-up logo/kamera, produk berputar.",
        "Tempo sedikit lebih cepat dari bagian lain."], "h"),
    ("unboxing", "Unboxing / isi kotak", ["unboxing", "isi kotak", "kotak", "box", "kelengkapan", "paket penjualan"], [
        "Top-down / close-up kotak, tangan membuka segel, mengeluarkan HP, charger, kabel, casing, buku manual.",
        "Urut sesuai isi yang disebut di VO."], "h"),
    ("desain", "Desain & build", ["desain", "design", "bodi", "body", "build", "material", "frame", "warna", "bobot", "ketebalan", "ip68", "ip69"], [
        "Close-up material: sisi bodi, frame, tombol, back panel, modul kamera, pantulan cahaya.",
        "Tangan memutar/memegang HP untuk menunjukkan ketebalan dan genggaman."], "h"),
    ("display", "Display / layar", ["display", "layar", "screen", "amoled", "oled", "lcd", "refresh", "hz", "nits", "kecerahan", "bezel", "hdr"], [
        "Layar menyala dengan konten warna-warni, scroll UI/sosmed untuk refresh rate, video HDR.",
        "Close-up bezel & sudut pandang; outdoor/terik untuk kecerahan."], "h"),
    ("kamera", "Kamera", ["kamera", "camera", "lensa", "foto", "video", "selfie", "ois", "zoom", "megapiksel", "mp"], [
        "Close-up modul kamera belakang, membuka aplikasi kamera, memotret, hasil foto/sampel.",
        "Saat VO membahas hasil, pakai sampel foto/video kalau ada."], "h"),
    ("cpu", "CPU, memori & performa", ["cpu", "chipset", "prosesor", "snapdragon", "dimensity", "helio", "exynos", "tensor", "ram", "memori",
                                        "memory", "storage", "penyimpanan", "antutu", "geekbench", "benchmark", "skor", "performa", "spek", "spesifikasi"], [
        "Layar aplikasi benchmark (AnTuTu/Geekbench) & skor, layar info spesifikasi/about phone.",
        "Membuka banyak aplikasi / multitasking untuk RAM; pengaturan penyimpanan untuk storage."], "h"),
    ("gaming", "Gaming", ["gaming", "game", "main", "fps", "genshin", "honkai", "wuwa", "pubg", "mlbb", "mobile legends", "suhu", "panas", "throttl"], [
        "Gameplay di layar HP (tangan memegang landscape), close-up layar game, overlay FPS.",
        "Saat membahas suhu: shot thermal / tangan menyentuh bodi."], "h"),
    ("baterai", "Baterai & charging", ["baterai", "battery", "mah", "charging", "charger", "pengisian", "watt", "fast charging", "daya tahan", "sot"], [
        "Indikator baterai di layar, mencolok charger, animasi charging, close-up port USB-C & kepala charger.",
        "Hasil tes daya tahan / persentase."], "h"),
    ("software", "Software / fitur", ["software", "hyperos", "android", "ui", "fitur", "ai", "update", "os", "launcher"], [
        "Rekaman layar / tangan menavigasi UI, membuka fitur yang disebut, close-up layar.",
        "Pakai screen recording kalau tersedia."], "h"),
    ("harga", "Harga & kesimpulan", ["harga", "kesimpulan", "verdict", "worth", "beli", "penutup", "outro", "kekurangan", "kelebihan", "price"], [
        "Beauty shot produk utuh, wide shot tenang, produk di meja; shot pembuka bisa diulang sebagai penutup.",
        "Tempo lebih lambat dan tenang."], "h"),
    ("shorts", "Shorts (vertikal)", [], [
        "Format vertikal: shot paling kuat di 2 detik pertama, tempo cepat, close-up yang jelas di layar kecil.",
        "Utamakan footage vertikal; hindari wide shot yang detailnya hilang di layar HP."], "v"),
]
SECTION_BY_ID = {s[0]: s for s in SECTIONS}


def detect_section(name_or_text):
    """Tebak bagian dari nama file VO / kalimat. -> id atau ''."""
    t = " ".join(normalize_words(name_or_text or ""))
    if not t:
        return ""
    best, bs = "", 0
    for sid, _, kws, _, _ in SECTIONS:
        sc = sum(len(k) for k in kws if (" " + k + " ") in (" " + t + " ") or (len(k) > 4 and k in t))
        if sc > bs:
            best, bs = sid, sc
    return best


def _path(cfg):
    from .learn import library_dir
    return os.path.join(library_dir(cfg), "templates.json")


def load_templates(cfg):
    data = read_json(_path(cfg), {}) or {}
    out = []
    for sid, name, kws, rules, orient in SECTIONS:
        t = data.get(sid, {})
        out.append({"id": sid, "name": name, "orient": orient, "rules": t.get("rules") or rules,
                    "trained": bool(t.get("rules")), "n_examples": t.get("n_examples", 0),
                    "tempo": t.get("tempo"), "visuals": t.get("visuals", [])})
    return out


def get_template(cfg, tid):
    for t in load_templates(cfg):
        if t["id"] == tid:
            return t
    return None


PROMPT = """Berikut contoh dari video review gadget seorang editor, khusus bagian "{name}":
apa yang diucapkan VO selama sebuah shot -> visual B-roll yang ia pilih (durasi).
{extra}
CONTOH:
{examples}

Tulis 5-8 aturan praktis dan spesifik tentang cara editor ini memilih B-roll untuk bagian "{name}"
(jenis shot, framing, gerak kamera, peran tangan, urutan, tempo, apa yang dihindari), Bahasa Indonesia.
Sebutkan juga 4-8 jenis visual yang paling sering ia pakai di bagian ini (singkat).
Jawab JSON: {{"rules": ["..."], "visuals": ["..."]}}"""


def build_templates(cfg, examples, corrections=None):
    """Kelompokkan contoh per bagian lalu minta AI merangkum aturan per template."""
    groups = collections.defaultdict(list)
    for e in examples:
        if not (e.get("text") and e.get("desc") and e.get("quality", "ok") == "ok"):
            continue
        sid = detect_section(e.get("section", "")) if e.get("section") else ""
        if not sid:
            sid = detect_section(e["text"])
        if sid:
            groups[sid].append(e)
        if e.get("orient") == "v":
            groups["shorts"].append(e)
    cor = collections.defaultdict(list)
    for v in (corrections or {}).values():
        for c in v:
            sid = detect_section(c.get("vo", ""))
            if sid:
                cor[sid].append(c)

    data = read_json(_path(cfg), {}) or {}
    prov = None
    import random
    for sid, name, kws, base, orient in SECTIONS:
        ex = groups.get(sid, [])
        if sid == "full" or len(ex) < 8:
            if sid != "full" and ex:
                log(f"    Template {name}: baru {len(ex)} contoh (perlu >= 8), pakai aturan dasar")
            continue
        durs = [e["dur"] for e in ex if e["dur"] < 30]
        tempo = None
        if len(durs) >= 4:
            q = statistics.quantiles(durs, n=4)
            tempo = {"p25": round(q[0], 2), "median": round(q[1], 2), "p75": round(q[2], 2), "n": len(durs)}
        random.seed(11)
        sample = random.sample(ex, min(70, len(ex)))
        ex_txt = "\n".join(f"\"{e['text'][:130]}\" -> {e['desc'][:150]} ({e['dur']:.1f}s)" for e in sample)
        extra = ""
        if cor.get(sid):
            extra = "KOREKSI editor terhadap AI (AI memilih yang pertama, editor menggantinya):\n" + "\n".join(
                f"- \"{c['vo'][:90]}\": AI {c['ai_desc'][:90]} => EDITOR {c['editor_desc'][:90]}" for c in cor[sid][:25]) + "\n"
        prov = prov or providers.make(cfg["ai"]["planner"], cfg["api_keys"])
        try:
            res = extract_json(prov.chat("Kamu editor video senior. Jawab hanya JSON.",
                                         PROMPT.format(name=name, examples=ex_txt, extra=extra), max_tokens=1500))
            rules = [str(r) for r in res.get("rules", [])][:10]
            visuals = [str(v) for v in res.get("visuals", [])][:10]
        except Exception as e:
            warn(f"Template {name}: gagal dirangkum ({e})")
            continue
        if rules:
            data[sid] = {"rules": rules, "visuals": visuals, "tempo": tempo, "n_examples": len(ex)}
            log(f"    Template {name}: terlatih dari {len(ex)} contoh"
                + (f", median shot {tempo['median']} dtk" if tempo else ""))
    write_json(_path(cfg), data)
    return data

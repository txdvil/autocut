"""Padanan kata (sinonim) untuk mencocokkan storyboard dengan deskripsi footage.

Contoh kasus: baris storyboard "Notifikasi masuk dan tampil di layar belakang", footage yang ada
"panggilan masuk, ikon telepon hijau di layar belakang". Secara kata tidak sama, tapi untuk Shorts
keduanya sepadan (sama-sama "ada yang masuk dan tampil di layar belakang").

Tiap grup = daftar kata/frasa yang dianggap sepadan. Frasa dicocokkan sebagai urutan kata utuh
setelah normalisasi (huruf kecil, tanpa tanda baca). Grup tambahan bisa diisi di config:
    padanan:
      - [kunci layar, lock screen, layar terkunci]
"""
from .util import normalize_words

GROUPS = {
    "notif": ["notifikasi", "notif", "pemberitahuan", "pesan masuk", "chat masuk", "sms masuk", "wa masuk",
              "whatsapp masuk", "panggilan masuk", "telepon masuk", "telpon masuk", "incoming call",
              "ikon telepon", "panggilan"],
    "musik": ["lagu", "musik", "music", "cover album", "pemutar musik", "spotify", "kontrol musik"],
    "selfie": ["selfie", "swafoto", "foto diri"],
    "outdoor": ["luar ruangan", "outdoor", "sinar matahari", "matahari", "terik", "di luar"],
    "jam": ["jam", "always on display", "aod"],
    "cas": ["dicas", "dicharge", "charging", "mengisi daya", "ngecas", "cas", "charger"],
    "unboxing": ["unboxing", "buka kotak", "isi kotak", "kotak", "dus"],
}


def _norm(text):
    return " " + " ".join(normalize_words(text or "")) + " "


def groups(extra=None):
    g = {k: list(v) for k, v in GROUPS.items()}
    for n, grp in enumerate(extra or []):
        words = [str(x) for x in (grp or []) if str(x).strip()]
        if len(words) >= 2:
            g[f"user{n + 1}"] = words
    return g


def tags(text, extra=None):
    """Kunci grup padanan yang muncul di teks, mis. {'~notif'} (awalan ~ supaya tidak bentrok dengan kata biasa)."""
    t = _norm(text)
    out = set()
    for key, words in groups(extra).items():
        for w in words:
            if _norm(w) != "  " and _norm(w) in t:
                out.add("~" + key)
                break
    return out


def prompt_lines(extra=None):
    """Daftar padanan untuk ditulis di prompt AI."""
    return "\n".join(f"   - {' ≈ '.join(words)}" for words in groups(extra).values())


def _selftest():
    assert "~notif" in tags("Notifikasi masuk dan tampil di layar belakang")
    assert "~notif" in tags("panggilan masuk, ikon telepon hijau di layar belakang")
    assert tags("hp diam di meja") == set()
    assert prompt_lines().startswith("   - ")
    assert "~user1" in tags("layar terkunci", [["kunci layar", "layar terkunci"]])

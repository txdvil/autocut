"""Ukur kualitas teknis footage per jendela 0,5 detik (tanpa AI, gratis).

Per jendela:
  shake  : goyangan = gerak kamera frekuensi tinggi (px/frame di skala 160 px)
  pan    : gerak kamera halus (panning/slider)
  blur   : ketajaman relatif terhadap median klip (1.0 = setajam rata-rata klip)
  sharp  : ketajaman absolut (log varians Laplacian)
  bright : kecerahan 0..1
  change : perubahan gambar besar (whip pan / benda lewat / cut di dalam klip)
"""
import subprocess

import numpy as np

from .media import _NO_WINDOW, ffmpeg

W, H, FPS, WIN = 160, 90, 10, 0.5
FIELDS = ["t", "shake", "pan", "blur", "sharp", "bright", "change"]


def _frames(path, max_seconds=1800):
    cmd = [ffmpeg(), "-nostdin", "-v", "error", "-t", str(max_seconds), "-i", path, "-an", "-sn",
           "-vf", f"fps={FPS},scale={W}:{H},format=gray", "-f", "rawvideo", "-"]
    r = subprocess.run(cmd, capture_output=True, creationflags=_NO_WINDOW)
    n = len(r.stdout) // (W * H)
    if n < 2:
        return None
    return np.frombuffer(r.stdout[:n * W * H], np.uint8).reshape(n, H, W).astype(np.float32)


def _shift(a, b, win):
    """Pergeseran global antar dua frame (phase correlation)."""
    fa = np.fft.rfft2((a - a.mean()) * win)
    fb = np.fft.rfft2((b - b.mean()) * win)
    r = fa * np.conj(fb)
    r /= np.abs(r) + 1e-6
    c = np.fft.irfft2(r, s=a.shape)
    y, x = np.unravel_index(np.argmax(c), c.shape)
    if y > H // 2:
        y -= H
    if x > W // 2:
        x -= W
    return float(x), float(y), float(c.max())


def _med3(v):
    if len(v) < 3:
        return v
    p = np.pad(v, 1, mode="edge")
    return np.median(np.stack([p[:-2], p[1:-1], p[2:]]), axis=0)


def _smooth(v, k):
    if len(v) < k:
        return np.full_like(v, v.mean())
    pad = np.pad(v, (k // 2, k - 1 - k // 2), mode="edge")
    return np.convolve(pad, np.ones(k) / k, mode="valid")


def analyze(path):
    """-> list baris [t, shake, pan, blur, sharp, bright, change] per 0,5 dtk, atau None."""
    fr = _frames(path)
    if fr is None:
        return None
    n = len(fr)
    win = np.outer(np.hanning(H), np.hanning(W)).astype(np.float32)
    dx, dy, conf = np.zeros(n), np.zeros(n), np.ones(n)
    for i in range(1, n):
        dx[i], dy[i], conf[i] = _shift(fr[i - 1], fr[i], win)
    # abaikan estimasi yang tidak yakin (area polos / gambar terlalu berubah)
    low = conf < 0.04
    dx[low], dy[low] = 0.0, 0.0
    sx, sy = _smooth(dx, 9), _smooth(dy, 9)
    shake = np.hypot(dx - sx, dy - sy)
    pan = np.hypot(sx, sy)
    lap = 4 * fr[:, 1:-1, 1:-1] - fr[:, :-2, 1:-1] - fr[:, 2:, 1:-1] - fr[:, 1:-1, :-2] - fr[:, 1:-1, 2:]
    sharp = np.log1p(lap.reshape(n, -1).var(axis=1))
    bright = fr.reshape(n, -1).mean(axis=1) / 255.0
    diff = np.zeros(n)
    diff[1:] = np.abs(fr[1:] - fr[:-1]).reshape(n - 1, -1).mean(axis=1) / 255.0
    med_sharp = float(np.median(sharp)) or 1.0

    per = int(FPS * WIN)
    rows = []
    for k in range(0, n, per):
        sl = slice(k, min(n, k + per))
        rows.append([round(k / FPS, 2),
                     round(float(np.mean(shake[sl])), 3),
                     round(float(np.mean(pan[sl])), 3),
                     round(float(np.mean(sharp[sl]) / med_sharp), 3),
                     round(float(np.mean(sharp[sl])), 3),
                     round(float(np.mean(bright[sl])), 3),
                     round(float(np.max(diff[sl])), 3)])
    return rows


# ---------------------------------------------------------------- fitur & skor
def features(rows, duration):
    """Matriks fitur per jendela untuk model kelayakan."""
    a = np.array(rows, dtype=np.float64)
    if a.ndim != 2 or len(a) == 0:
        return np.zeros((0, 11))
    t, shake, pan, blur, sharp, bright, change = a.T
    # goyangan di sekitar jendela (editor menghindari shot yang 'hampir' goyang juga)
    shake_nb = _smooth(shake, 3) if len(shake) >= 3 else shake
    from_start = np.minimum(t, 10.0)
    to_end = np.minimum(np.maximum(duration - (t + WIN), 0), 10.0)
    return np.column_stack([
        np.log1p(shake), np.log1p(shake_nb), np.log1p(pan), np.minimum(blur, 2.0), sharp,
        bright, (bright < 0.08).astype(float), np.log1p(change * 20),
        np.log1p(from_start), np.log1p(to_end), (from_start < 1.0).astype(float),
    ])


FEATURE_NAMES = ["goyang", "goyang_sekitar", "panning", "ketajaman_relatif", "ketajaman", "kecerahan",
                 "gelap", "perubahan_mendadak", "jarak_dari_awal", "jarak_ke_akhir", "detik_pertama"]


def heuristic(rows, duration):
    """Skor kelayakan default (dipakai kalau belum ada model dari project)."""
    a = np.array(rows, dtype=np.float64)
    if a.ndim != 2 or len(a) == 0:
        return np.zeros(0)
    t, shake, pan, blur, sharp, bright, change = a.T
    shake_nb = _smooth(shake, 3) if len(shake) >= 3 else shake
    s = np.exp(-np.maximum(shake_nb - 3.5, 0) / 3.0)
    s *= np.exp(-np.maximum(pan - 8, 0) / 8)
    s *= np.clip(blur / 0.75, 0, 1)
    s *= np.where(bright < 0.06, 0.2, 1.0)
    s *= np.where(change > 0.25, 0.4, 1.0)
    s *= np.where(t < 0.5, 0.3, np.where(t < 1.0, 0.7, 1.0))
    s *= np.where(duration - (t + WIN) < 0.3, 0.5, 1.0)
    return np.clip(s, 0, 1)


class UsabilityModel:
    """Logistic regression kecil: P(jendela ini dipakai editor)."""

    def __init__(self, data=None):
        self.d = data or {}

    @property
    def trained(self):
        return bool(self.d.get("w"))

    def score(self, rows, duration):
        if not rows:
            return np.zeros(0)
        if not self.trained:
            return heuristic(rows, duration)
        X = features(rows, duration)
        Z = (X - np.array(self.d["mean"])) / np.array(self.d["std"])
        p = 1 / (1 + np.exp(-(Z @ np.array(self.d["w"]) + self.d["b"])))
        # gabung dengan heuristik supaya tetap aman untuk kasus ekstrem
        return np.clip(0.75 * p + 0.25 * heuristic(rows, duration), 0, 1)

    @staticmethod
    def train(X, y, epochs=600, lr=0.3, l2=0.01):
        X, y = np.asarray(X, float), np.asarray(y, float)
        mean, std = X.mean(0), X.std(0) + 1e-6
        Z = (X - mean) / std
        pos = y.mean()
        sw = np.where(y == 1, 0.5 / max(pos, 1e-3), 0.5 / max(1 - pos, 1e-3))
        w, b = np.zeros(Z.shape[1]), 0.0
        for _ in range(epochs):
            p = 1 / (1 + np.exp(-(Z @ w + b)))
            g = (p - y) * sw
            w -= lr * (Z.T @ g / len(y) + l2 * w)
            b -= lr * g.mean()
        p = 1 / (1 + np.exp(-(Z @ w + b)))
        return {"mean": mean.tolist(), "std": std.tolist(), "w": w.tolist(), "b": float(b), "auc": _auc(y, p)}


def _auc(y, p):
    order = np.argsort(p)
    y = np.asarray(y)[order]
    npos, nneg = y.sum(), len(y) - y.sum()
    if npos == 0 or nneg == 0:
        return 0.5
    ranks = np.arange(1, len(y) + 1)
    return float((ranks[y == 1].sum() - npos * (npos + 1) / 2) / (npos * nneg))


def window_mean(score, start, length):
    """Rata-rata skor pada [start, start+length]."""
    if len(score) == 0:
        return 0.5
    a = int(max(0, start) / WIN)
    b = int(np.ceil((start + length) / WIN))
    seg = score[a:max(a + 1, b)]
    return float(seg.mean()) if len(seg) else 0.0


def best_window(score, duration, t, length, before=2.0, after=1.5, step=0.25, head=0.0):
    """Cari start terbaik di sekitar momen t untuk shot sepanjang length. -> (start, skor)."""
    lo = max(head, t - before)
    hi = min(t + after, duration - length - 0.05)
    if hi < lo:
        s = max(0.0, min(lo, duration - length - 0.05))
        return s, window_mean(score, s, min(length, duration - s))
    best = (lo, -1.0)
    x = lo
    while x <= hi + 1e-6:
        m = window_mean(score, x, length) - 0.02 * abs(x - t)
        if m > best[1]:
            best = (x, m)
        x += step
    return round(best[0], 2), window_mean(score, best[0], length)

"""Penghubung ke model AI. Semua lewat HTTP biasa (requests) supaya tidak butuh SDK.

Setiap provider punya method:
    chat(system, prompt, images=None, max_tokens=2000) -> str
images = list path file .jpg
"""
import base64
import hashlib
import json
import random
import re
import threading
import time

import requests

from .util import warn

TIMEOUT = 180


def _b64(path):
    with open(path, "rb") as f:
        return base64.b64encode(f.read()).decode("ascii")


class Usage:
    def __init__(self):
        self.lock = threading.Lock()
        self.data = {}

    def add(self, model, tin, tout):
        with self.lock:
            d = self.data.setdefault(model, [0, 0, 0])
            d[0] += int(tin or 0)
            d[1] += int(tout or 0)
            d[2] += 1

    def report(self, prices):
        lines, total = [], 0.0
        for model, (tin, tout, calls) in self.data.items():
            p = prices.get(model)
            cost = (tin * p[0] + tout * p[1]) / 1e6 if p else None
            if cost is not None:
                total += cost
            c = f"~${cost:.4f}" if cost is not None else "(harga tidak ada di config)"
            lines.append(f"    {model}: {calls} panggilan, {tin:,} token masuk, {tout:,} token keluar {c}")
        return lines, total


USAGE = Usage()


class Provider:
    name = "base"

    def __init__(self, model, keys):
        self.model = model
        self.keys = keys

    def _post(self, url, **kw):
        delay = 2.0
        for attempt in range(6):
            try:
                r = requests.post(url, timeout=TIMEOUT, **kw)
            except requests.RequestException as e:
                if attempt == 5:
                    raise
                warn(f"koneksi gagal ({e.__class__.__name__}), coba lagi {delay:.0f} dtk...")
                time.sleep(delay)
                delay *= 2
                continue
            if r.status_code in (429, 500, 502, 503, 504, 529):
                if attempt == 5:
                    break
                wait = float(r.headers.get("retry-after") or delay)
                warn(f"{self.name} sibuk/limit ({r.status_code}), tunggu {wait:.0f} dtk...")
                time.sleep(wait + random.random())
                delay *= 2
                continue
            if r.status_code >= 400:
                raise RuntimeError(f"{self.name} error {r.status_code}: {r.text[:500]}")
            return r.json()
        raise RuntimeError(f"{self.name} gagal terus: {r.status_code} {r.text[:300]}")


def _base_url(url, default, suffix):
    """Base URL opsional (mis. router pihak ketiga seperti https://router.classai.id).
    Boleh ditulis dengan/tanpa /v1 atau endpoint lengkap; hasilnya selalu <base>/v1/<suffix>."""
    u = (url or "").strip().rstrip("/")
    if not u:
        return default
    if not re.match(r"^https?://", u, re.I):
        u = "https://" + u
    for tail in ("/" + suffix, "/v1"):
        if u.lower().endswith(tail):
            u = u[: -len(tail)]
    return u + "/v1/" + suffix


class Anthropic(Provider):
    name = "anthropic"

    def chat(self, system, prompt, images=None, max_tokens=2000):
        key = self.keys.get("anthropic")
        if not key:
            raise RuntimeError("API key Anthropic kosong (api_keys.anthropic atau env ANTHROPIC_API_KEY)")
        content = []
        for p in images or []:
            content.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": _b64(p)}})
        content.append({"type": "text", "text": prompt})
        # Model Claude baru (5.x) "berpikir" dulu secara default, dan token berpikir ikut dihitung di max_tokens.
        # Beri ruang lega (yang ditagih hanya yang terpakai), dan matikan thinking di Haiku (lebih murah & cepat).
        body = {"model": self.model, "max_tokens": min(16000, max_tokens + 8000), "system": system,
                "messages": [{"role": "user", "content": content}]}
        if "haiku" in (self.model or "") and not getattr(self, "_no_disable", False):
            body["thinking"] = {"type": "disabled"}
        headers = {"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"}
        url = _base_url(self.keys.get("anthropic_url"), "https://api.anthropic.com/v1/messages", "messages")
        try:
            data = self._post(url, headers=headers, json=body)
        except RuntimeError as e:
            if "thinking" in body and "thinking" in str(e).lower():
                self._no_disable = True
                body.pop("thinking")
                data = self._post(url, headers=headers, json=body)
            else:
                raise
        u = data.get("usage", {})
        USAGE.add(self.model, u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0), u.get("output_tokens"))
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        if not text.strip():
            raise RuntimeError(f"Claude tidak memberi teks (stop_reason={data.get('stop_reason')}, "
                               f"blok={[b.get('type') for b in data.get('content', [])]})")
        return text


class OpenAI(Provider):
    name = "openai"

    def chat(self, system, prompt, images=None, max_tokens=2000):
        key = self.keys.get("openai")
        if not key:
            raise RuntimeError("API key OpenAI kosong (api_keys.openai atau env OPENAI_API_KEY)")
        content = [{"type": "text", "text": prompt}]
        for p in images or []:
            content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{_b64(p)}", "detail": "low"}})
        body = {"model": self.model,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}],
                "max_completion_tokens": max_tokens + 4000,  # model reasoning butuh ruang ekstra
                "response_format": {"type": "json_object"}}
        url = _base_url(self.keys.get("openai_url"), "https://api.openai.com/v1/chat/completions",
                        "chat/completions")
        data = self._post(url, headers={"Authorization": f"Bearer {key}"}, json=body)
        u = data.get("usage", {})
        USAGE.add(self.model, u.get("prompt_tokens"), u.get("completion_tokens"))
        return data["choices"][0]["message"].get("content") or ""


class Gemini(Provider):
    name = "gemini"

    def chat(self, system, prompt, images=None, max_tokens=2000):
        key = self.keys.get("gemini")
        if not key:
            raise RuntimeError("API key Gemini kosong (api_keys.gemini atau env GEMINI_API_KEY)")
        parts = [{"inline_data": {"mime_type": "image/jpeg", "data": _b64(p)}} for p in images or []]
        parts.append({"text": prompt})
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        data = self._post(url, headers={"x-goog-api-key": key},
                          json={"system_instruction": {"parts": [{"text": system}]},
                                "contents": [{"role": "user", "parts": parts}],
                                "generationConfig": {"responseMimeType": "application/json",
                                                     "maxOutputTokens": max_tokens + 4000}})
        u = data.get("usageMetadata", {})
        USAGE.add(self.model, u.get("promptTokenCount"),
                  (u.get("candidatesTokenCount") or 0) + (u.get("thoughtsTokenCount") or 0))
        cands = data.get("candidates") or []
        if not cands:
            raise RuntimeError(f"Gemini tidak memberi jawaban: {json.dumps(data)[:300]}")
        return "".join(p.get("text", "") for p in cands[0].get("content", {}).get("parts", []))


class Ollama(Provider):
    name = "ollama"

    def chat(self, system, prompt, images=None, max_tokens=2000):
        url = self.keys.get("ollama_url", "http://localhost:11434").rstrip("/") + "/api/chat"
        msg = {"role": "user", "content": prompt}
        if images:
            msg["images"] = [_b64(p) for p in images]
        data = self._post(url, json={"model": self.model, "stream": False, "format": "json",
                                     "options": {"num_predict": max_tokens, "temperature": 0.2},
                                     "messages": [{"role": "system", "content": system}, msg]})
        USAGE.add(self.model, data.get("prompt_eval_count"), data.get("eval_count"))
        return data.get("message", {}).get("content", "")


class Mock(Provider):
    """Provider palsu untuk uji coba tanpa API (deskripsi diambil dari nama file)."""
    name = "mock"

    def chat(self, system, prompt, images=None, max_tokens=2000):
        USAGE.add("mock", len(prompt) // 4 + 500 * len(images or []), 100)
        if "TASK:CAPTION" in prompt:
            meta = json.loads(prompt.split("META:", 1)[1].split("\n", 1)[0])
            words = meta["clip"].rsplit(".", 1)[0].replace("_", " ").replace("-", " ")
            return json.dumps({"frames": [{"t": t, "desc": f"{words} detik {t}", "quality": "ok"}
                                          for t in meta["times"]]})
        if "TASK:SUBJECT" in prompt:
            meta = prompt.split("META:", 1)[1].split("\n", 1)[0]
            x = 0.2 + (int(hashlib.md5(meta.encode()).hexdigest(), 16) % 61) / 100
            return json.dumps({"x": round(x, 2)})
        if "TASK:LABEL_PLACE" in prompt:
            n = int(json.loads(prompt.split("META:", 1)[1].split("\n", 1)[0]).get("n", 2))
            return json.dumps({"items": [{"text": "", "x": round((i + 1) / (n + 1), 2), "y": 0.45, "found": True}
                                         for i in range(n)]})
        if "TASK:KEYWORD_PLACE" in prompt:
            meta = prompt.split("META:", 1)[1].split("\n", 1)[0]
            k = int(hashlib.md5(meta.encode()).hexdigest(), 16)
            return json.dumps({"area": ("top", "bottom", "top")[k % 3], "angle": (0, 0, -80)[k // 3 % 3],
                               "why": "mock"})
        if "TASK:PICK_SHOT" in prompt:
            if 'dicari: "zzz' in prompt:
                return json.dumps({"pick": 0, "why": "mock: tidak ada yang sesuai", "confidence": 0.9})
            return json.dumps({"pick": 1, "why": "mock: kandidat pertama", "confidence": 0.7})
        if "TASK:REVISE" in prompt:
            from .revisi import mock_answer as revise_answer
            return revise_answer(prompt)
        if "TASK:VO_TONE" in prompt:
            from .sfx import mock_tone
            return mock_tone(prompt)
        if "TASK:SHOT_TYPE" in prompt:
            from .shottype import mock_answer as shot_answer
            return shot_answer(prompt)
        if "TASK:GRAPHIC_SUGGEST" in prompt:
            from .usulan import mock_answer
            return mock_answer(prompt)
        if "TASK:PLAN_SHORTS" in prompt:
            beats = json.loads(prompt.split("BEATS_JSON:", 1)[1].split("\nEND_BEATS", 1)[0])
            cat = prompt.split("CATALOG:", 1)[1]
            stop = {"dan", "di", "ke", "yang", "atau", "hp", "dengan", "dari", "untuk", "ada", "detik"}
            out = []
            for b in beats:
                want = {w for w in re.findall(r"\w+", b["shot"].lower()) if len(w) > 3 and w not in stop}
                scored = []
                for ln in cat.splitlines():
                    head = ln.split(":", 1)[0].strip()
                    if "@" not in head:
                        continue
                    words = set(re.findall(r"\w+", ln.lower()))
                    sc = len(want & words)
                    if b.get("hook") and "[statis]" in ln:
                        sc -= 5
                    h = int(hashlib.md5((b["id"] + head).encode()).hexdigest(), 16) % 100 / 1000
                    scored.append((sc + h, head))
                scored.sort(reverse=True)
                good, seen_c = [], set()
                for sc, hd in scored:          # kandidat dari klip berbeda
                    if sc >= 3 and hd.split("@")[0] not in seen_c:
                        good.append(hd)
                        seen_c.add(hd.split("@")[0])
                good = good[:3]
                out.append({"beat": b["id"], "candidates": good, "reason": "mock: kata kunci shot cocok" if good else "",
                            "need": "" if good else ("rekam: " + b["shot"])})
            # clip_rows: baris storyboard paling cocok per klip (kata kunci shot vs nama klip)
            rows, clip_rows = {}, {}
            for b in beats:
                rows.setdefault(b["storyboard"], {w for w in re.findall(r"\w+", b["shot"].lower())
                                                  if len(w) > 3 and w not in stop})
            for ln in cat.splitlines():
                if ln.startswith("# C"):
                    cid = ln[2:].split("|", 1)[0].strip()
                    words = set(re.findall(r"\w+", ln.split("|", 2)[1].lower()))
                    best = max(((len(w & words), r) for r, w in rows.items()), default=(0, None),
                               key=lambda x: x[0])
                    if best[0] >= 3:
                        clip_rows[cid] = best[1]
            return json.dumps({"plan": out, "clip_rows": clip_rows})
        if "TASK:PLAN" in prompt:
            beats = json.loads(prompt.split("BEATS_JSON:", 1)[1].split("\nEND_BEATS", 1)[0])
            cat = prompt.split("CATALOG:", 1)[1]
            ids = [ln.split(":", 1)[0].strip() for ln in cat.splitlines() if "@" in ln.split(":", 1)[0]]
            out = []
            for b in beats:
                words = set(b["text"].lower().split())
                scored = []
                for ln in cat.splitlines():
                    head = ln.split(":", 1)[0].strip()
                    if "@" not in head:
                        continue
                    score = len(words & set(ln.lower().split()))
                    h = int(hashlib.md5((b["id"] + head).encode()).hexdigest(), 16) % 100 / 1000
                    scored.append((score + h, head))
                scored.sort(reverse=True)
                out.append({"beat": b["id"], "candidates": [s[1] for s in scored[:3]] or ids[:3]})
            return json.dumps({"plan": out})
        return "{}"


PROVIDERS = {"anthropic": Anthropic, "claude": Anthropic, "openai": OpenAI, "gpt": OpenAI,
             "gemini": Gemini, "google": Gemini, "ollama": Ollama, "local": Ollama, "mock": Mock}


def make(spec, keys):
    name = (spec.get("provider") or "").lower()
    if name not in PROVIDERS:
        raise RuntimeError(f"Provider '{name}' tidak dikenal. Pilihan: anthropic, openai, gemini, ollama, mock")
    # base_url / api_key boleh ditulis per AI (mis. analisis footage ke API resmi, pemilih shot ke router)
    if spec.get("base_url") or spec.get("api_key"):
        keys = dict(keys)
        if spec.get("base_url"):
            keys[f"{name}_url"] = spec["base_url"]
        if spec.get("api_key"):
            keys[name] = spec["api_key"]
    return PROVIDERS[name](spec.get("model"), keys)

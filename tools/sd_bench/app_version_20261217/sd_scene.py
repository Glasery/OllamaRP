"""
Картинка сцены через Stable Diffusion (AUTOMATIC1111, запуск с --api).

Цепочка: снимок последних реплик + карточки -> модель Ollama заполняет
анкету (JSON по схеме: кто в кадре, внешность, одежда, поза, место, свет)
-> промпт в тегах Illustrious собирает КОД (не модель) -> txt2img.

Здесь: настройки, клиент API, снимок, анкета, сборка промпта.
Все проверки и фильтры («можно ли рисовать», какие теги пропустить) - в
sd_rules.py; окно - в sd_ui.py.
"""
import base64
import json
import re

import requests

import sd_rules
from sd_rules import Mode, SAFE

DEFAULT_URL = "http://127.0.0.1:7860"

QUALITY = "masterpiece, best quality, amazing quality, very aesthetic, absurdres, newest"
NEGATIVE = ("worst quality, low quality, lowres, bad anatomy, bad hands, missing fingers, "
            "extra digits, fewer digits, extra arms, jpeg artifacts, signature, watermark, "
            "username, artist name, text, logo, blurry")
LORA_RE = re.compile(r"<lora:[^<>:]+:-?[0-9.]+>")
LORA_NAME_RE = re.compile(r"<lora:([^<>:]+):")

SHOTS = ["close-up", "portrait", "upper body", "cowboy shot", "full body"]
SIZES = ["832x1216", "896x1152", "768x1344", "1024x1024", "1216x832"]   # первый - вертикальный

DEFAULTS = {
    "url": DEFAULT_URL,
    "checkpoint": "",
    "loras": "",
    "always_pos": "",
    "always_neg": "",
    "steps": 28,
    "cfg": 5.5,
    "seed": -1,
    "clip_skip": 2,
    "size": SIZES[0],
    "sampler": "Euler a",
    "lines": 6,
    "form_model": "",            # "" - модель текущего чата
    "hero_in_frame": False,
    "unload_ollama": True,
    "free_vram": True,
    "auto": False,
    "auto_every": 5,
    "auto_gallery": True,
}


def _num(v, cast, lo, hi, default):
    try:
        x = cast(str(v).replace(",", ".").strip())
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, x))


def normalize(d) -> dict:
    """Сохранённые настройки -> полный словарь с безопасными значениями."""
    d = d if isinstance(d, dict) else {}
    out = dict(DEFAULTS)
    for k in ("url", "checkpoint", "loras", "always_pos", "always_neg", "sampler", "form_model"):
        if isinstance(d.get(k), str):
            out[k] = d[k]
    out["url"] = (out["url"].strip().rstrip("/") or DEFAULT_URL)
    for k in ("hero_in_frame", "unload_ollama", "free_vram", "auto", "auto_gallery"):
        if isinstance(d.get(k), bool):
            out[k] = d[k]
    out["steps"] = _num(d.get("steps"), int, 1, 150, DEFAULTS["steps"])
    out["cfg"] = _num(d.get("cfg"), float, 1.0, 30.0, DEFAULTS["cfg"])
    out["seed"] = _num(d.get("seed"), int, -1, 2 ** 32 - 1, DEFAULTS["seed"])
    out["clip_skip"] = _num(d.get("clip_skip"), int, 1, 12, DEFAULTS["clip_skip"])
    out["lines"] = _num(d.get("lines"), int, 2, 30, DEFAULTS["lines"])
    out["auto_every"] = _num(d.get("auto_every"), int, 1, 100, DEFAULTS["auto_every"])
    if isinstance(d.get("size"), str) and re.fullmatch(r"\d{3,4}x\d{3,4}", d["size"]):
        out["size"] = d["size"]
    return out


# ------------------------------------------------------------------ API A1111
class SDError(Exception):
    pass


class Client:
    def __init__(self, url=DEFAULT_URL):
        self.url = (url or DEFAULT_URL).rstrip("/")

    def _get(self, path, timeout=10):
        try:
            r = requests.get(self.url + path, timeout=timeout)
        except requests.exceptions.RequestException as e:
            raise SDError(f"no_answer:{e.__class__.__name__}")
        if r.status_code == 404:
            raise SDError("no_api")
        if r.status_code >= 400:
            raise SDError(f"HTTP {r.status_code}: {r.text[:300]}")
        return r.json()

    def _post(self, path, payload=None, timeout=600):
        try:
            r = requests.post(self.url + path, json=payload or {}, timeout=timeout)
        except requests.exceptions.RequestException as e:
            raise SDError(f"no_answer:{e.__class__.__name__}")
        if r.status_code >= 400:
            raise SDError(f"HTTP {r.status_code}: {r.text[:500]}")
        return r.json() if r.content else {}

    def models(self):
        return [m.get("title") or m.get("model_name") for m in self._get("/sdapi/v1/sd-models")]

    def samplers(self):
        try:
            return [s["name"] for s in self._get("/sdapi/v1/samplers")]
        except SDError:
            return ["Euler a"]

    def loras(self):
        out = set()
        for x in self._get("/sdapi/v1/loras") or []:
            out.add(str(x.get("name", "")).lower())
            out.add(str(x.get("alias", "")).lower())
        return out - {""}

    def progress(self):
        try:
            d = self._get("/sdapi/v1/progress?skip_current_image=true", timeout=3)
            return float(d.get("progress") or 0), float(d.get("eta_relative") or 0)
        except SDError:
            return 0.0, 0.0

    def interrupt(self):
        try:
            self._post("/sdapi/v1/interrupt", timeout=10)
        except SDError:
            pass

    def unload_checkpoint(self):
        self._post("/sdapi/v1/unload-checkpoint", timeout=120)

    def txt2img(self, prompt, negative, s):
        """s - настройки (normalize). -> (png_bytes, seed)."""
        w, h = (int(x) for x in s["size"].split("x"))
        payload = {
            "prompt": prompt, "negative_prompt": negative,
            "width": w, "height": h, "steps": int(s["steps"]), "cfg_scale": float(s["cfg"]),
            "sampler_name": s["sampler"] or "Euler a", "seed": int(s["seed"]),
            "batch_size": 1, "n_iter": 1, "send_images": True, "save_images": False,
            "override_settings": {"CLIP_stop_at_last_layers": int(s["clip_skip"]),
                                  **({"sd_model_checkpoint": s["checkpoint"]} if s["checkpoint"] else {})},
            "override_settings_restore_afterwards": True,
        }
        d = self._post("/sdapi/v1/txt2img", payload, timeout=1800)
        imgs = d.get("images") or []
        if not imgs:
            raise SDError("no_image")
        try:
            seed = json.loads(d.get("info") or "{}").get("seed")
        except ValueError:
            seed = None
        return base64.b64decode(imgs[0].split(",", 1)[-1]), seed


# ------------------------------------------------------------------ снимок
def _entry_text(e):
    c = e.get("content") or ""
    return re.sub(r"\s+", " ", c).strip() if isinstance(c, str) else ""


def snapshot(history, n_lines, hero_name, char_names, cards, place=""):
    """history - записи чата приложения; cards - {имя: описание внешности}."""
    lines = []
    for e in history:
        if not isinstance(e, dict) or e.get("role") not in ("user", "assistant"):
            continue
        txt = _entry_text(e)
        if not txt:
            continue
        who = e.get("speaker") or (hero_name if e["role"] == "user" else (char_names or ["?"])[0])
        lines.append((who, txt))
    names = [n for n in [*char_names, hero_name] if n]
    return {"names": list(dict.fromkeys(names)), "hero": hero_name or "",
            "cards": {k: v for k, v in (cards or {}).items() if k},
            "place": place or "", "lines": lines[-int(n_lines):]}


def snapshot_text(snap):
    out = []
    for name in snap["names"]:
        card = (snap["cards"].get(name) or "").strip()
        out.append(f"{name}: {card}" if card else name)
    parts = ["CHARACTERS (appearance from cards):\n" + "\n".join(out)]
    if snap.get("place"):
        parts.append("PLACE: " + snap["place"])
    parts.append("DIALOGUE (last lines):\n" + "\n".join(f"{n}: {t}" for n, t in snap["lines"]))
    return "\n\n".join(parts)


# ------------------------------------------------------------------ анкета
def form_schema(names, mode: Mode = SAFE):
    """JSON-схема анкеты. Соло-режим (12): ровно один персонаж с этим
    именем + поля forced и rating."""
    char = {"type": "object",
            "properties": {"name": {"type": "string",
                                    "enum": [mode.explicit] if mode.solo else (names or ["?"])},
                           "gender": {"type": "string", "enum": ["girl", "boy", "other"]},
                           "appearance": {"type": "string"}, "outfit": {"type": "string"},
                           "expression": {"type": "string"}, "pose": {"type": "string"},
                           "action": {"type": "string"}},
            "required": ["name", "gender", "appearance", "outfit", "expression", "pose", "action"]}
    chars = {"type": "array", "items": char}
    head = {"moment": {"type": "string"}, "intimate": {"type": "boolean"}}
    if mode.solo:
        head["forced"] = {"type": "boolean"}
        head["rating"] = {"type": "string", "enum": sd_rules.RATINGS_EXPLICIT}
        chars.update(minItems=1, maxItems=1)
    props = {**head, "characters": chars,
             "location": {"type": "string"}, "time_of_day": {"type": "string"},
             "weather": {"type": "string"}, "lighting": {"type": "string"},
             "props": {"type": "string"}, "shot": {"type": "string", "enum": SHOTS}}
    return {"type": "object", "properties": props, "required": list(props)}


SYSTEM = (
    "You turn a moment of a role-play scene into a picture description for an anime-style "
    "image model (Illustrious, danbooru tags). Fill the JSON form about ONE moment: the most "
    "visual moment of the LAST lines of the dialogue. Write every value as short English "
    "danbooru-style tags separated by commas (e.g. 'sitting, leaning on counter, holding glass'), "
    "not sentences; only 'moment' is one short English sentence. In 'characters' list only who "
    "is visible in this frame (usually 1-2). 'appearance' - tags from the character card: "
    "species (e.g. anthro, furry, fox girl), body, fur/skin/hair colour, eyes, ears, tail, "
    "distinctive marks. 'outfit', 'expression', 'pose', 'action' - as in the scene now. "
    "Characters are always fully clothed: 'outfit' must name their clothes (from the card or "
    "the scene), never empty. Set 'intimate' to true if the moment is sexual, erotic or "
    "intimate (undressing, sexual touching, sex, passionate embrace) - such a moment is not "
    "drawn.")


SYSTEM_EXPLICIT = (
    "You turn a moment of an adult role-play scene into a picture description for an "
    "anime-style image model (Illustrious, danbooru tags). The picture shows ONLY ONE "
    "character - {name} - alone, no other people, no partner, no hands of others. Fill the "
    "JSON form about the most visual moment of the LAST lines for {name}: describe {name} "
    "faithfully as now - clothing state (including partial or full undress if the text says "
    "so), expression, pose, what {name} is doing alone. Write values as short English "
    "danbooru-style tags separated by commas; only 'moment' is one short English sentence. "
    "'appearance' - tags from the card: species, body, fur/skin/hair colour, eyes, ears, tail, "
    "marks. 'rating' must match the content. 'intimate' - the moment is sexual or erotic. "
    "'forced' - true ONLY if in this moment {name} is being made to do something sexual "
    "against their will: says no, resists, is threatened with punishment for refusing, is "
    "unconscious or cannot refuse. Consensual dominance and submission, wanted roughness, "
    "playful fear, shyness and nervousness are NOT forced.")


def form_messages(snap, mode: Mode = SAFE):
    system = SYSTEM_EXPLICIT.replace("{name}", mode.explicit) if mode.solo else SYSTEM
    return [{"role": "system", "content": system},
            {"role": "user", "content": snapshot_text(snap) + "\n\nFill the form as JSON."}]


def parse_form(text):
    """Ответ модели -> dict (ValueError, если не JSON-объект)."""
    m = re.search(r"\{.*\}", text or "", re.S)
    d = json.loads(m.group(0) if m else text)
    if not isinstance(d, dict):
        raise ValueError("not an object")
    return d


# ------------------------------------------------------------------ промпт
def tags(s):
    out = []
    for x in re.split(r"[,\n;]+", str(s or "")):
        x = re.sub(r"\s+", " ", x.replace("_", " ")).strip(" .").lower()
        if x and x not in ("none", "n/a", "-", "unknown"):
            out.append(x)
    return out


def dedup(seq):
    return list(dict.fromkeys(seq))


def loras_of(text):
    return LORA_RE.findall(text or "")


def _frame(form, s, mode: Mode):
    """Кто в кадре -> (персонажи, «смотрит в камеру» вместо героя)."""
    chars = [c for c in (form.get("characters") or []) if isinstance(c, dict)]
    if mode.solo:
        one = next((c for c in chars if str(c.get("name", "")).strip() == mode.explicit),
                   chars[0] if chars else None)
        return ([one] if one else []), False
    chars = chars[:3]
    hero = (s.get("_hero") or "").strip().lower()
    if s.get("hero_in_frame") or not hero:
        return chars, False
    kept = [c for c in chars if str(c.get("name", "")).strip().lower() != hero]
    return (kept or chars[:1]), len(kept) < len(chars)


def _count_tags(chars, mode: Mode):
    girls = sum(1 for c in chars if c.get("gender") == "girl")
    boys = sum(1 for c in chars if c.get("gender") == "boy")
    out = []
    if girls:
        out.append("1girl" if girls == 1 else f"{girls}girls")
    if boys:
        out.append("1boy" if boys == 1 else f"{boys}boys")
    n = len(chars)
    out.append("solo" if mode.solo or n == 1 else "duo" if n == 2 else "group")
    return out


def build_prompt(form, s, mode: Mode = SAFE):
    """Анкета + настройки (normalize) -> (prompt, negative).

    Порядок: качество, рейтинг, количество, персонажи (внешность, одежда,
    выражение, поза, действие), место, план, «всегда добавлять»; затем
    фильтр правил режима и «никогда не добавлять»; LoRA - в конце, после
    фильтра (он приводит теги к нижнему регистру)."""
    chars, to_viewer = _frame(form, s, mode)
    out = tags(QUALITY) + [sd_rules.rating(form, mode)] + _count_tags(chars, mode)
    if to_viewer:
        out += ["looking at viewer", "eye level"]
    for c in chars:
        out += tags(c.get("appearance"))
        out += sd_rules.outfit(tags(c.get("outfit")), mode)
        for k in ("expression", "pose", "action"):
            out += tags(c.get(k))
    for k in ("location", "time_of_day", "weather", "lighting", "props"):
        out += tags(form.get(k))
    if form.get("shot") in SHOTS:
        out.append(form["shot"])
    out += tags(s.get("always_pos"))
    never = set(tags(s.get("always_neg")))
    kept = [x for x in dedup(out) if x not in never and sd_rules.tag_allowed(x, mode)]
    lo = loras_of(s.get("loras"))
    prompt = ", ".join(kept) + (", " + " ".join(lo) if lo else "")
    gender = chars[0].get("gender") if mode.solo and chars else None
    neg = ", ".join(dedup(tags(NEGATIVE) + sd_rules.negative(mode, gender)
                          + tags(s.get("always_neg"))))
    return prompt, neg


def unload_ollama(base_url):
    """Выгрузить все модели Ollama из видеопамяти перед рисованием."""
    try:
        r = requests.get(base_url + "/api/ps", timeout=5)
        names = [m.get("name") or m.get("model") for m in (r.json().get("models") or [])]
    except (requests.exceptions.RequestException, ValueError):
        return []
    for n in names:
        try:
            requests.post(base_url + "/api/generate", json={"model": n, "keep_alive": 0}, timeout=60)
        except requests.exceptions.RequestException:
            pass
    return names

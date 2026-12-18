"""
Клиент API AUTOMATIC1111 (нужен запуск с --api, см. run_a1111_api.bat).
"""
import base64

import requests

URL = "http://127.0.0.1:7860"


class SDError(Exception):
    pass


def _get(path, timeout=10):
    try:
        r = requests.get(URL + path, timeout=timeout)
    except requests.exceptions.RequestException as e:
        raise SDError(f"Stable Diffusion не отвечает ({e.__class__.__name__}). "
                      "Запустите run_a1111_api.bat и дождитесь строки «Running on local URL».")
    if r.status_code == 404:
        raise SDError("Stable Diffusion запущен без API. Перезапустите его через run_a1111_api.bat.")
    if r.status_code >= 400:
        raise SDError(f"HTTP {r.status_code}: {r.text[:300]}")
    return r.json()


def _post(path, payload=None, timeout=600):
    try:
        r = requests.post(URL + path, json=payload or {}, timeout=timeout)
    except requests.exceptions.RequestException as e:
        raise SDError(f"Stable Diffusion не отвечает ({e.__class__.__name__}).")
    if r.status_code >= 400:
        raise SDError(f"HTTP {r.status_code}: {r.text[:500]}")
    return r.json() if r.content else {}


def alive():
    try:
        _get("/sdapi/v1/sd-models", timeout=3)
        return True
    except SDError:
        return False


def models():
    """-> [(title, model_name)] - title вида 'name.safetensors [hash]'."""
    return [(m.get("title") or m.get("model_name"), m.get("model_name"))
            for m in _get("/sdapi/v1/sd-models")]


def loras():
    """Имена и псевдонимы LoRA, которые видит AUTOMATIC1111."""
    out = set()
    for x in _get("/sdapi/v1/loras") or []:
        out.add(str(x.get("name", "")).lower())
        out.add(str(x.get("alias", "")).lower())
    return out - {""}


def samplers():
    try:
        return [s["name"] for s in _get("/sdapi/v1/samplers")]
    except SDError:
        return ["Euler a"]


def progress():
    """-> (0..1, eta_seconds) текущей генерации."""
    try:
        d = _get("/sdapi/v1/progress?skip_current_image=true", timeout=3)
        return float(d.get("progress") or 0), float(d.get("eta_relative") or 0)
    except SDError:
        return 0.0, 0.0


def interrupt():
    try:
        _post("/sdapi/v1/interrupt", timeout=10)
    except SDError:
        pass


def unload_checkpoint():
    """Выгрузить чекпоинт из видеопамяти (чтобы модели Ollama хватило места)."""
    _post("/sdapi/v1/unload-checkpoint", timeout=120)


def reload_checkpoint():
    _post("/sdapi/v1/reload-checkpoint", timeout=600)


def txt2img(prompt, negative, checkpoint, width, height, steps, cfg, sampler, seed,
            clip_skip=2):
    """-> (png_bytes, info_dict)."""
    payload = {
        "prompt": prompt, "negative_prompt": negative,
        "width": int(width), "height": int(height), "steps": int(steps),
        "cfg_scale": float(cfg), "sampler_name": sampler, "seed": int(seed),
        "batch_size": 1, "n_iter": 1, "send_images": True, "save_images": False,
        "override_settings": {"sd_model_checkpoint": checkpoint,
                              "CLIP_stop_at_last_layers": int(clip_skip)},
        "override_settings_restore_afterwards": True,
    }
    d = _post("/sdapi/v1/txt2img", payload, timeout=1800)
    imgs = d.get("images") or []
    if not imgs:
        raise SDError("Stable Diffusion не вернул картинку.")
    import json
    try:
        info = json.loads(d.get("info") or "{}")
    except ValueError:
        info = {}
    return base64.b64decode(imgs[0].split(",", 1)[-1]), info

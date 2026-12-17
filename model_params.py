"""
Рекомендованные параметры генерации для конкретных моделей.

Таблица лежит в `model_params.json` рядом с приложением (её обновляет стенд
tools/model_bench/export_params.py по итогам прогонов). Если в Settings
включено «Рекомендованные параметры модели» и для выбранной модели есть
запись, её ручки семплинга (SAMPLING_KEYS) заменяют значения из Settings -
только в запросах, сами Settings и settings.json не меняются. Остальное
(num_ctx, num_predict, стоп-строки, think, таймауты, память) всегда берётся
из Settings.

Чистый модуль без tkinter - импортируется и в GUI, и в тестах.
"""
import json
from dataclasses import replace
from pathlib import Path

# Какие поля InferenceConfig подменяет запись модели. Ключа нет в записи ->
# поле не отправляется (решает модель/Ollama), а не берётся из Settings:
# набор проверяется стендом целиком, смешивать его с чужими ручками нельзя.
SAMPLING_KEYS = ("temperature", "top_p", "top_k", "min_p", "repeat_penalty",
                 "repeat_last_n", "presence_penalty")

PARAMS_FILE = Path(__file__).resolve().parent / "model_params.json"

_cache = {"mtime": None, "data": {}}


def _norm(tag: str) -> str:
    tag = (tag or "").strip().lower()
    return tag[:-len(":latest")] if tag.endswith(":latest") else tag


def load(path: Path = None) -> dict:
    """{нормализованный тег: запись}. Файл перечитывается, если изменился;
    нет файла / битый JSON -> пусто (приложение просто работает по Settings)."""
    p = Path(path) if path else PARAMS_FILE
    try:
        mtime = p.stat().st_mtime
    except OSError:
        return {}
    if path is None and _cache["mtime"] == mtime:
        return _cache["data"]
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = {}
    data = {}
    for tag, rec in (raw.get("models") or {}).items() if isinstance(raw, dict) else []:
        if isinstance(rec, dict) and isinstance(rec.get("params"), dict):
            params = {k: v for k, v in rec["params"].items()
                      if k in SAMPLING_KEYS and isinstance(v, (int, float))
                      and not isinstance(v, bool)}
            think = rec.get("think")
            rec = {**rec, "params": params}
            if not isinstance(think, bool):
                rec.pop("think", None)
            if params or "think" in rec:
                data[_norm(tag)] = rec
    if path is None:
        _cache.update(mtime=mtime, data=data)
    return data


def lookup(model: str, path: Path = None):
    """Запись для модели (dict с name / source / params) или None."""
    return load(path).get(_norm(model))


def think_pref(model: str, path: Path = None):
    """Размышления модели по записи: True/False - модель понимает официальный
    think (даже без capability "thinking" у Ollama), значение - что слать при
    Reasoning «как у модели». None - записи нет, решает capability.
    Это факт о модели, а не ручка семплинга: от галочки не зависит."""
    rec = lookup(model, path)
    v = rec.get("think") if rec else None
    return v if isinstance(v, bool) else None


def think_locked(model: str, path: Path = None) -> bool:
    """Запись велит выключать размышления ВСЕГДА (think_lock: true), что бы
    ни стояло в Reasoning у Settings. Omega-Arsenal: с размышлениями пишет
    длинный английский план (30-90 с), иногда вместо ответа."""
    rec = lookup(model, path)
    return bool(rec) and rec.get("think_lock") is True and rec.get("think") is False


def vision_num_gpu(model: str, path: Path = None):
    """Сколько слоёв держать на видеокарте, когда в запросе есть картинки.
    У Omega-Arsenal со зрением (Gemma 4, Ollama 0.40.4) при ПОЛНОЙ выгрузке
    на видеокарту (49/49) картинка даёт мусор <unused50>, при 48/49 - верный
    ответ. None - записи нет, Ollama решает сама."""
    rec = lookup(model, path)
    v = rec.get("vision_num_gpu") if rec else None
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


def apply(cfg, model: str, path: Path = None):
    """-> (InferenceConfig для запроса, запись | None). Без записи или при
    выключенной галочке возвращает cfg как есть."""
    if not getattr(cfg, "use_model_params", False):
        return cfg, None
    rec = lookup(model, path)
    if not rec or not rec.get("params"):
        return cfg, None
    p = rec["params"]
    return replace(cfg, **{k: p.get(k) for k in SAMPLING_KEYS}), rec


INT_KEYS = ("top_k", "repeat_last_n")


def clean_params(d) -> dict:
    """Только известные ручки семплинга с числовыми значениями (top_k и
    repeat_last_n - целые). Мусор и bool отбрасываются."""
    out = {}
    for k, v in (d or {}).items() if isinstance(d, dict) else []:
        if k in SAMPLING_KEYS and isinstance(v, (int, float)) and not isinstance(v, bool):
            out[k] = int(v) if k in INT_KEYS else float(v)
    return out


def apply_overrides(cfg, overrides: dict):
    """Свои параметры персонажа поверх уже собранного cfg (Settings или
    запись модели): заменяются только заданные ключи."""
    o = clean_params(overrides)
    return replace(cfg, **o) if o else cfg


def describe(params: dict) -> str:
    """Короткая строка вида «temperature 0.8 · top_p 0.92 · …»."""
    return " · ".join(f"{k} {params[k]:g}" for k in SAMPLING_KEYS if k in params)

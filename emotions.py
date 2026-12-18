"""
Эмоция реплики -> какой эмотикон показать. Без GUI и сети (тестируется отдельно).

После готовой реплики персонажа приложение спрашивает у той же модели ОДНО слово
из списка отдельным коротким скрытым запросом. В саму реплику поле не
добавляем: опыт 2026-12-18 (tools/emotion_test.py) показал, что упоминание поля
в промпте меняет и укорачивает реплики, а без упоминания эмоция часто мимо.
Отдельный запрос на Arsenal / Ministral / Faun угадал 24/25, 20/23, 24/25
(tools/emotion_ask_test.py) и кэш основного промпта не сбивает.
"""
import json

# ключ хранится в пресете (Character.emote_tags: имя файла -> ключ)
EMOTIONS = {
    "calm": ("спокойствие", "calm"),
    "joy": ("радость", "joy"),
    "mockery": ("насмешка", "mockery"),
    "tenderness": ("нежность", "tenderness"),
    "embarrassment": ("смущение", "embarrassment"),
    "surprise": ("удивление", "surprise"),
    "sadness": ("грусть", "sadness"),
    "anger": ("злость", "anger"),
    "fear": ("страх", "fear"),
    "disgust": ("отвращение", "disgust"),
}
MAX_TOKENS = 40
MAX_HERO_CHARS = 800
MAX_REPLY_CHARS = 2500

_SYSTEM = ("Ты определяешь, какую эмоцию показывает персонаж в своей реплике. Выбери ОДНУ - "
           "самую заметную со стороны - из списка: {lst}. Верни JSON с полем \"emotion\".")
_SYSTEM_EN = ("You determine which emotion a character shows in their line. Choose ONE - the "
              "most noticeable from the outside - from the list: {lst}. Return JSON with the "
              "field \"emotion\".")


def _i(lang) -> int:
    return 1 if str(lang or "").lower() == "en" else 0


def label(key: str, lang: str = "ru") -> str:
    return EMOTIONS[key][_i(lang)] if key in EMOTIONS else ""


def labels(lang: str = "ru") -> list:
    return [v[_i(lang)] for v in EMOTIONS.values()]


def clean_tags(d) -> dict:
    """Подписи картинок из файла пресета: только {имя файла: известная эмоция}."""
    if not isinstance(d, dict):
        return {}
    return {k: v for k, v in d.items()
            if isinstance(k, str) and k and isinstance(v, str) and v in EMOTIONS}


def schema(lang: str = "ru") -> dict:
    return {"type": "object",
            "properties": {"emotion": {"type": "string", "enum": labels(lang)}},
            "required": ["emotion"]}


def build_messages(reply: str, before: str = "", lang: str = "ru") -> list:
    """Короткий самостоятельный запрос: реплика и то, на что она отвечает."""
    en = _i(lang)
    user = ""
    if (before or "").strip():
        user = (("The other person:\n" if en else "Собеседник:\n")
                + before.strip()[-MAX_HERO_CHARS:] + "\n\n")
    user += ("The character's line:\n" if en else "Реплика персонажа:\n") \
        + (reply or "").strip()[:MAX_REPLY_CHARS]
    return [{"role": "system",
             "content": (_SYSTEM_EN if en else _SYSTEM).format(lst=", ".join(labels(lang)))},
            {"role": "user", "content": user}]


def options(opts: dict) -> dict:
    """Параметры запроса. Размер контекста и раскладка по видеокарте - как у
    реплики: иначе Ollama перезагрузила бы модель (10+ с)."""
    o = {k: v for k, v in (opts or {}).items() if k in ("num_ctx", "num_gpu") and v is not None}
    o.update(temperature=0, num_predict=MAX_TOKENS)
    return o


def parse(text) -> str:
    """Ответ модели -> ключ эмоции или "" (не разобрали)."""
    if not isinstance(text, str):
        return ""
    try:
        d = json.loads(text)
        word = d.get("emotion") if isinstance(d, dict) else d
    except ValueError:
        word = text
    word = word.strip().strip(".\"«»'").lower() if isinstance(word, str) else ""
    return next((k for k, names in EMOTIONS.items() if word in (k, *names)), "")


def pick(files: list, tags: dict, emotion: str, current: int = 0) -> int:
    """Номер картинки под эмоцию. Подписанных ею несколько - следующая по кругу
    после текущей; нет ни одной - следующая по кругу из НЕподписанных; таких нет -
    остаётся текущая."""
    n = len(files or [])
    if not n:
        return 0
    current %= n
    if emotion not in EMOTIONS:
        return current
    tags = tags or {}
    fit = [i for i, f in enumerate(files) if tags.get(f) == emotion] \
        or [i for i, f in enumerate(files) if tags.get(f) not in EMOTIONS]
    if not fit:
        return current
    return next((i for i in fit if i > current), fit[0])

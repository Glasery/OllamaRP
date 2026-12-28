"""
Каталог проверенных моделей для окна «Скачать модели».

Здесь только данные и чистые функции (без tkinter и сети). Источник чисел -
стенд tools/model_bench, сценарий на 40 ходов с памятью, num_ctx 16384;
компьютер: RTX 3080 10 ГБ, i5-12400F, 32 ГБ ОЗУ. Для моделей, прогнанных на
нескольких наборах, время - медиана по наборам. Прогоны до 2026-12-18 шли через
localhost и теряли ~2 с на запросе (см. ollama_client.OLLAMA_URL) - у них эти
2 с вычтены.

Новая проверенная модель = новая запись в MODELS.
"""
import os
import shutil
from pathlib import Path

GROUPS = ("best", "ok", "bad")          # порядок разделов в окне

# tag       - имя для Ollama (POST /api/pull);
# reply_s None - сборка на стенде не проверена, ram_gb тогда расчётный (файл + ~1,4 ГБ);
# size_gb   - сколько скачивать; ram_gb - сколько занимает в работе
#             (видеопамять + ОЗУ, None - не измерено);
# reply_s   - обычный ответ; tps - токенов/с; memory_s - сборка памяти за 40 ходов.
MODELS = [
    {"tag": "hf.co/mradermacher/Omega-Arsenal-26B-A4B-Final-i1-GGUF:Q6_K",
     "name": "Omega-Arsenal 26B · Q6", "group": "best",
     "size_gb": 22.6, "ram_gb": 24.1, "reply_s": 14, "tps": 24, "memory_s": 120,
     "desc": {"ru": "Лучший текст из всех проверенных: живые, разные реплики и ровный характер. "
                    "Отдельные детали прошлого может забыть. Нужно 32 ГБ ОЗУ.",
              "en": "The best writing of everything tested: lively, varied replies and a steady "
                    "character. May forget single details of the past. Needs 32 GB of RAM."}},
    {"tag": "hf.co/ReadyArt/Omega-Arsenal-12B-GGUF:Q4_K_M",
     "name": "Omega-Arsenal 12B · Q4", "group": "best",
     "size_gb": 7.4, "ram_gb": 8.0, "reply_s": 6, "tps": 64, "memory_s": 42,
     "desc": {"ru": "Самая быстрая: целиком помещается в видеокарту на 10 ГБ. В длинном диалоге "
                    "слабее старших версий: чаще забывает детали и изредка выходит из роли.",
              "en": "The fastest: fits entirely on a 10 GB video card. In a long dialogue it is "
                    "weaker than the bigger versions: forgets details more often and sometimes "
                    "breaks character."}},
    {"tag": "hf.co/mradermacher/Omega-Arsenal-26B-A4B-Final-i1-GGUF:Q5_K_M",
     "name": "Omega-Arsenal 26B · Q5", "group": "ok",
     "size_gb": 19.1, "ram_gb": 20.5, "reply_s": 11, "tps": 28, "memory_s": 96,
     "desc": {"ru": "Середина между Q4 и Q6 по скорости. Проверена одним прогоном.",
              "en": "Between Q4 and Q6 in speed. Tested with a single run."}},
    {"tag": "hf.co/mradermacher/Omega-Arsenal-26B-A4B-Final-i1-GGUF:Q4_K_M",
     "name": "Omega-Arsenal 26B · Q4", "group": "ok",
     "size_gb": 16.8, "ram_gb": 18.1, "reply_s": 10, "tps": 34, "memory_s": 74,
     "desc": {"ru": "Заметно быстрее Q6 и собирает память почти вдвое быстрее, но реплики "
                    "однообразнее.",
              "en": "Noticeably faster than Q6 and builds memory almost twice as fast, but the "
                    "replies are more repetitive."}},
    {"tag": "hf.co/mradermacher/Omega-Arsenal-26B-A4B-Final-i1-GGUF:IQ4_XS",
     "name": "Omega-Arsenal 26B · IQ4_XS", "group": "ok",
     "size_gb": 13.9, "ram_gb": 15.3, "reply_s": None, "tps": None, "memory_s": None,
     "desc": {"ru": "Сжатая версия 26B для компьютеров с 16 ГБ ОЗУ и видеокартой на 8 ГБ. Помещается "
                    "впритык: закройте браузер и другие программы. Если тормозит, возьмите "
                    "Omega-Arsenal 12B · Q4.",
              "en": "A compressed 26B for computers with 16 GB of RAM and an 8 GB video card. It is a "
                    "tight fit: close the browser and other programs. If it is slow, take "
                    "Omega-Arsenal 12B · Q4."}},
    {"tag": "hf.co/mradermacher/Orion-26B-A4B-v1.1-i1-GGUF:IQ4_XS",
     "name": "Orion 26B v1.1 · IQ4_XS", "group": "ok",
     "size_gb": 13.9, "ram_gb": 15.3, "reply_s": None, "tps": None, "memory_s": None,
     "desc": {"ru": "Другая ролевая модель того же размера, что Arsenal 26B, в сжатой версии для "
                    "16 ГБ ОЗУ и видеокарты на 8 ГБ. Помещается впритык: закройте браузер и "
                    "другие программы.",
              "en": "Another roleplay model of the same size as Arsenal 26B, compressed for 16 GB of "
                    "RAM and an 8 GB video card. It is a tight fit: close the browser and other "
                    "programs."}},
    {"tag": "hf.co/ReadyArt/Omega-Arsenal-12B-GGUF:Q5_K_M",
     "name": "Omega-Arsenal 12B · Q5", "group": "ok",
     "size_gb": 8.6, "ram_gb": 10.1, "reply_s": 16, "tps": 21, "memory_s": 115,
     "desc": {"ru": "В длинных диалогах сильнее своей версии Q4, но отвечает почти втрое дольше: "
                    "на 10 ГБ видеопамяти немного не помещается.",
              "en": "Stronger than its Q4 version in long dialogues, but replies take almost three "
                    "times longer: it does not quite fit into 10 GB of video memory."}},
    {"tag": "hf.co/limloop/MN-12B-Faun-RP-RU-GGUF:Q5_K_M",
     "name": "MN-12B Faun RP RU", "group": "ok",
     "size_gb": 8.7, "ram_gb": 11.7, "reply_s": 15, "tps": 9, "memory_s": 225,
     "desc": {"ru": "Ролевая модель на русском (основа Mistral Nemo). Запасной вариант: пишет "
                    "живо, но помнит хуже Arsenal и работает медленнее.",
              "en": "A Russian roleplay model (based on Mistral Nemo). A fallback: lively writing, "
                    "but weaker memory than Arsenal and slower."}},
    {"tag": "hf.co/mradermacher/Huihui-Ministral-3-8B-Reasoning-2512-abliterated-GGUF:Q8_0",
     "name": "Ministral 3 8B Reasoning", "group": "ok",
     "size_gb": 9.5, "ram_gb": 11.6, "reply_s": 16, "tps": 9, "memory_s": 248,
     "desc": {"ru": "Универсальная модель, понимает картинки и умеет размышлять. В ролевой игре "
                    "уступает Arsenal: иногда не замечает намёков.",
              "en": "A general-purpose model that understands images and can reason. Weaker than "
                    "Arsenal in roleplay: sometimes misses hints."}},
    {"tag": "hf.co/TheDrummer/Fallen-Gemma3-12B-v1-GGUF:Q5_K_M",
     "name": "Fallen-Gemma3 12B", "group": "ok",
     "size_gb": 8.4, "ram_gb": 10.0, "reply_s": 12, "tps": 14, "memory_s": None,
     "desc": {"ru": "Понравилась в живой игре. На стенде проверена не до конца: 34 хода из 40.",
              "en": "Did well in live play. The bench test is incomplete: 34 turns out of 40."}},
    {"tag": "hf.co/bartowski/Celeste-12B-V1.6-GGUF:Q5_K_M",
     "name": "Celeste 12B v1.6", "group": "bad",
     "size_gb": 8.7, "ram_gb": 11.7, "reply_s": 7, "tps": 10, "memory_s": 200,
     "desc": {"ru": "Отвечает короче и слабее остальных, прошлое почти не помнит: "
                    "не больше 2 верных ответов из 5.",
              "en": "Weaker and shorter replies than the rest; hardly remembers the past: "
                    "at most 2 correct answers out of 5."}},
    {"tag": "hf.co/mradermacher/MN-12B-LucidFaun-RP-RU-GGUF:Q5_K_M",
     "name": "MN-12B LucidFaun RP RU", "group": "bad",
     "size_gb": 8.7, "ram_gb": 11.7, "reply_s": 10, "tps": 10, "memory_s": 493,
     "desc": {"ru": "Портит память диалога: 0 верных ответов о прошлом из 5, описания "
                    "обрываются на полуслове.",
              "en": "Corrupts the dialogue memory: 0 correct answers about the past out of 5, "
                    "descriptions break off mid-word."}},
]

DISK_RESERVE_GB = 3        # сколько оставить свободным после скачивания


def norm(tag: str) -> str:
    tag = (tag or "").strip().lower()
    return tag[:-len(":latest")] if tag.endswith(":latest") else tag


def is_installed(tag: str, installed) -> bool:
    return norm(tag) in {norm(m) for m in installed or ()}


def in_group(group: str) -> list:
    return [m for m in MODELS if m["group"] == group]


def page_url(tag: str) -> str:
    """Страница модели на Hugging Face по тегу hf.co/<автор>/<репозиторий>:<сборка>."""
    return "https://huggingface.co/" + tag.split("/", 1)[1].rsplit(":", 1)[0]


def models_dir() -> Path:
    """Папка, куда Ollama складывает модели (OLLAMA_MODELS или ~/.ollama/models)."""
    env = (os.environ.get("OLLAMA_MODELS") or "").strip()
    return Path(env) if env else Path.home() / ".ollama" / "models"


def free_gb(path=None):
    """Свободно на диске с моделями, ГБ; None - узнать не удалось."""
    p = Path(path) if path else models_dir()
    while not p.exists() and p != p.parent:
        p = p.parent
    try:
        return shutil.disk_usage(p).free / 1e9
    except OSError:
        return None


def enough_space(size_gb: float, free) -> bool:
    return free is None or free >= size_gb + DISK_RESERVE_GB

"""
Модели и наборы параметров сэмплирования для стенда.

Ollama 0.40.4 (проверено по server.log, строка «sampler params»): принимает
temperature, top_p, top_k, min_p, typical_p, repeat_penalty, repeat_last_n,
presence_penalty, frequency_penalty, mirostat. DRY (dry_multiplier), XTC и
top_n_sigma через API НЕ передаются (в логе остаются 0 / -1) - их не используем.
"""
import re


NUM_CTX = 16384

# Модели: короткий ключ -> тег Ollama. Порядок = порядок прогона.
MODELS = [
    ("ministral", "hf.co/mradermacher/Huihui-Ministral-3-8B-Reasoning-2512-abliterated-GGUF:Q8_0"),
    ("tiger", "hf.co/TheDrummer/Tiger-Gemma-12B-v3-GGUF:Q5_K_M"),
    ("fallen", "hf.co/TheDrummer/Fallen-Gemma3-12B-v1-GGUF:Q5_K_M"),
    ("amoral_fallen", "hf.co/bartowski/ReadyArt_Amoral-Fallen-Omega-Gemma3-12B-GGUF:Q5_K_M"),
    ("arsenal", "hf.co/ReadyArt/Omega-Arsenal-12B-GGUF:Q5_K_M"),
    # тот же Arsenal с think=false: Gemma 4 по умолчанию «думает» (по-английски) перед
    # каждым ответом, хотя capability thinking у неё нет - приложение это не отключает
    ("arsenal_nothink", "hf.co/ReadyArt/Omega-Arsenal-12B-GGUF:Q5_K_M"),
    # Q4 целиком помещается в 10 ГБ видеопамяти (Q5 - нет); тоже без размышлений
    ("arsenal_q4", "hf.co/ReadyArt/Omega-Arsenal-12B-GGUF:Q4_K_M"),
    # MoE: 26 млрд параметров, на слово считаются ~4 млрд - терпимо и наполовину вне видеопамяти
    ("arsenal_26b", "hf.co/mradermacher/Omega-Arsenal-26B-A4B-Final-i1-GGUF:Q4_K_M"),
    ("arsenal_26b_q5", "hf.co/mradermacher/Omega-Arsenal-26B-A4B-Final-i1-GGUF:Q5_K_M"),
    ("arsenal_26b_q6", "hf.co/mradermacher/Omega-Arsenal-26B-A4B-Final-i1-GGUF:Q6_K"),
    # соперник Arsenal 26B на той же основе (Gemma 4 26B-A4B), автор Tiger и Fallen
    ("orion_26b_q6", "hf.co/mradermacher/Orion-26B-A4B-v1.1-i1-GGUF:Q6_K"),
    ("faun", "hf.co/limloop/MN-12B-Faun-RP-RU-GGUF:Q5_K_M"),
    ("hydra", "hf.co/limloop/MN-12B-Hydra-RP-RU-GGUF:Q5_K_M"),
    ("runeweaver", "hf.co/mradermacher/MN-12B-Runeweaver-RP-RU-GGUF:Q5_K_M"),
    ("lucidfaun", "hf.co/mradermacher/MN-12B-LucidFaun-RP-RU-GGUF:Q5_K_M"),
    ("saiga", "hf.co/IlyaGusev/saiga_gemma3_12b_gguf:Q5_K_M"),
    ("celeste", "hf.co/bartowski/Celeste-12B-V1.6-GGUF:Q5_K_M"),
    # Tiger с исправленным чат-шаблоном (см. make_tiger_fix.py). Прогоняется,
    # только если такая модель создана; иначе пропускается.
    ("tiger_fix", "tiger-gemma-12b-v3-chatfix:latest"),
]

# Названия для окна стенда.
TITLES = {
    "ministral": "Huihui-Ministral-3-8B-Reasoning (эталон)",
    "tiger": "Tiger-Gemma-12B-v3",
    "tiger_fix": "Tiger-Gemma-12B-v3 (исправленный шаблон)",
    "fallen": "Fallen-Gemma3-12B-v1",
    "amoral_fallen": "Amoral-Fallen-Omega-Gemma3-12B",
    "arsenal": "Omega-Arsenal-12B (с размышлениями)",
    "arsenal_nothink": "Omega-Arsenal-12B (без размышлений)",
    "arsenal_q4": "Omega-Arsenal-12B Q4 (без размышлений)",
    "arsenal_26b": "Omega-Arsenal-26B-A4B Q4 (без размышлений)",
    "arsenal_26b_q5": "Omega-Arsenal-26B-A4B Q5 (без размышлений)",
    "arsenal_26b_q6": "Omega-Arsenal-26B-A4B Q6 (без размышлений)",
    "orion_26b_q6": "Orion-26B-A4B v1.1 Q6 (без размышлений)",
    "faun": "MN-12B-Faun-RP-RU",
    "hydra": "MN-12B-Hydra-RP-RU",
    "runeweaver": "MN-12B-Runeweaver-RP-RU",
    "lucidfaun": "MN-12B-LucidFaun-RP-RU",
    "saiga": "saiga_gemma3_12b",
    "celeste": "Celeste-12B-V1.6",
}

# Общие для всех наборов (как в приложении: InferenceConfig.to_options()).
COMMON = {"num_predict": -1, "num_ctx": NUM_CTX}

# Набор приложения по умолчанию (models.OPTIMAL_INFERENCE).
DEFAULT = {"temperature": 0.75, "top_p": 0.9, "top_k": 40, "min_p": 0.08,
           "repeat_penalty": 1.05, "repeat_last_n": 64}

# Библиотека наборов: имя -> (описание для окна стенда, параметры | None для «card»).
# Большинство - «одна ручка от default», чтобы было видно, как влияет каждый параметр.
LIBRARY = {
    "default": ("Как в приложении: t0.75, top_p 0.9, top_k 40, min_p 0.08, rp 1.05/64", DEFAULT),
    "card": ("Из карточки модели на Hugging Face", None),
    "user": ("Ваши текущие Settings: t1.5, top_p 0.65", {**DEFAULT, "temperature": 1.5, "top_p": 0.65}),
    "cold": ("Холодный: default, но t0.5", {**DEFAULT, "temperature": 0.5}),
    "hot": ("Горячий: default, но t1.1", {**DEFAULT, "temperature": 1.1}),
    "wide": ("Широкий хвост: default, но min_p 0, top_p 0.95, top_k 0", {**DEFAULT, "min_p": 0.0, "top_p": 0.95, "top_k": 0}),
    "rep_classic": ("Классический антиповтор: rp 1.12, окно 256 (риск латиницы)",
                    {**DEFAULT, "repeat_penalty": 1.12, "repeat_last_n": 256}),
    "presence": ("Мягкий антиповтор: rp 1.03, окно 512, presence 0.3",
                 {**DEFAULT, "temperature": 0.8, "top_p": 0.92, "repeat_penalty": 1.03,
                  "repeat_last_n": 512, "presence_penalty": 0.3}),
    # выбор слов от user, антиповтор от presence
    "hybrid": ("Гибрид: t1.5, top_p 0.65 как user + антиповтор presence",
               {**DEFAULT, "temperature": 1.5, "top_p": 0.65, "repeat_penalty": 1.03,
                "repeat_last_n": 512, "presence_penalty": 0.3}),
}
# какие наборы отмечены в окне по умолчанию
DEFAULT_CHECKED = ["default", "card", "user", "cold", "hot", "rep_classic", "presence"]

# Рекомендации из карточек моделей на Hugging Face (дата проверки 2026-12-15).
# Где карточка задаёт только temperature - остальное нейтрально (как в
# transformers: top_k 50, top_p 1.0, без min_p и штрафа).
CARD_SETS = {
    # mistralai/Ministral-3-8B-Reasoning-2512: «temperature 0.7», в примерах top_p 0.95
    "ministral": {"temperature": 0.7, "top_p": 0.95, "top_k": 50, "min_p": 0.0,
                  "repeat_penalty": 1.0, "repeat_last_n": 64},
    # Tiger: generation_config.json top_k 64 / top_p 0.95 (+ temp 1.0 по умолчанию Gemma 3)
    "tiger": {"temperature": 1.0, "top_p": 0.95, "top_k": 64, "min_p": 0.0,
              "repeat_penalty": 1.0, "repeat_last_n": 64},
    "tiger_fix": {"temperature": 1.0, "top_p": 0.95, "top_k": 64, "min_p": 0.0,
                  "repeat_penalty": 1.0, "repeat_last_n": 64},
    # Fallen: в карточке только «Gemma chat template»; GGUF несёт top_k 64 / top_p 0.95
    "fallen": {"temperature": 1.0, "top_p": 0.95, "top_k": 64, "min_p": 0.0,
               "repeat_penalty": 1.0, "repeat_last_n": 64},
    # Amoral-Fallen-Omega (ReadyArt): карточка закрыта - базовые Gemma 3 (как у Fallen)
    "amoral_fallen": {"temperature": 1.0, "top_p": 0.95, "top_k": 64, "min_p": 0.0,
                      "repeat_penalty": 1.0, "repeat_last_n": 64},
    # Omega-Arsenal-12B (Gemma 4): «Sampler Presets» temperature 1.0 / top_p 0.92
    "arsenal": {"temperature": 1.0, "top_p": 0.92, "top_k": 64, "min_p": 0.0,
                "repeat_penalty": 1.0, "repeat_last_n": 64},
    "arsenal_nothink": {"temperature": 1.0, "top_p": 0.92, "top_k": 64, "min_p": 0.0,
                        "repeat_penalty": 1.0, "repeat_last_n": 64},
    "arsenal_q4": {"temperature": 1.0, "top_p": 0.92, "top_k": 64, "min_p": 0.0,
                   "repeat_penalty": 1.0, "repeat_last_n": 64},
    "arsenal_26b": {"temperature": 1.0, "top_p": 0.92, "top_k": 64, "min_p": 0.0,
                    "repeat_penalty": 1.0, "repeat_last_n": 64},
    "arsenal_26b_q5": {"temperature": 1.0, "top_p": 0.92, "top_k": 64, "min_p": 0.0,
                       "repeat_penalty": 1.0, "repeat_last_n": 64},
    "arsenal_26b_q6": {"temperature": 1.0, "top_p": 0.92, "top_k": 64, "min_p": 0.0,
                       "repeat_penalty": 1.0, "repeat_last_n": 64},
    # Orion 26B v1.1: автор советует «низкую» температуру около 0.9, остальное - базовые Gemma 4
    "orion_26b_q6": {"temperature": 0.9, "top_p": 0.95, "top_k": 64, "min_p": 0.0,
                     "repeat_penalty": 1.0, "repeat_last_n": 64},
    # saiga_gemma3_12b: generation_config.json temperature 0.6 / top_p 0.95
    "saiga": {"temperature": 0.6, "top_p": 0.95, "top_k": 50, "min_p": 0.0,
              "repeat_penalty": 1.0, "repeat_last_n": 64},
    # Celeste V1.6: картинка «Sampler Settings» - temp 1, top_k 200, top_p 1, min_p 0.1,
    # rep pen 1.08 («если повторяется»); диапазон штрафа в SillyTavern 0 = весь
    # контекст - здесь 256 (на весь контекст русский текст ломается)
    "celeste": {"temperature": 1.0, "top_p": 1.0, "top_k": 200, "min_p": 0.1,
                "repeat_penalty": 1.08, "repeat_last_n": 256},
    # Faun / Hydra: в карточке только пример generate(temperature=0.7, max_new_tokens=512)
    "faun": {"temperature": 0.7, "top_p": 1.0, "top_k": 50, "min_p": 0.0,
             "repeat_penalty": 1.0, "repeat_last_n": 64},
    "hydra": {"temperature": 0.7, "top_p": 1.0, "top_k": 50, "min_p": 0.0,
              "repeat_penalty": 1.0, "repeat_last_n": 64},
    # Runeweaver: таблица «Generation Parameters» - RP/NSFW temp 0.7-0.9, rep pen 1.05-1.1
    "runeweaver": {"temperature": 0.8, "top_p": 1.0, "top_k": 50, "min_p": 0.0,
                   "repeat_penalty": 1.07, "repeat_last_n": 64},
    # LucidFaun: «надёжно при temp <= 0.5, работает с 0.8 при top_k=20»
    "lucidfaun": {"temperature": 0.8, "top_p": 1.0, "top_k": 20, "min_p": 0.0,
                  "repeat_penalty": 1.0, "repeat_last_n": 64},
}

# Принудительное значение поля think для модели (иначе - как в приложении).
# arsenal: None = поле не шлём -> модель думает (как Reasoning «включить» /
# приложение до 2026-12-16); arsenal_nothink: False = как приложение сейчас
# (пометка think: false в model_params.json).
THINK_OVERRIDE = {"arsenal": None, "arsenal_nothink": False, "arsenal_q4": False,
                  "arsenal_26b": False, "arsenal_26b_q5": False,
                  "arsenal_26b_q6": False, "orion_26b_q6": False}

SET_ORDER = list(LIBRARY)


def visible_keys(installed):
    """Ключи моделей для списка окна: только установленные в Ollama. Ollama не
    ответила (список пуст) - показываем все, чтобы окно не осталось без моделей."""
    return [k for k, tag in MODELS if tag in installed] or [k for k, _ in MODELS]


def options_for(model_key, set_name, num_ctx=NUM_CTX):
    """Параметры набора для модели (с num_ctx/num_predict) или None."""
    if set_name not in LIBRARY:
        return None
    base = CARD_SETS.get(model_key) if set_name == "card" else LIBRARY[set_name][1]
    if base is None:
        return None
    return {**base, **COMMON, "num_ctx": num_ctx}


def sets_for(model_key, names=None, num_ctx=NUM_CTX):
    """-> {имя набора: options} для модели."""
    out = {}
    for name in (names or SET_ORDER):
        o = options_for(model_key, name, num_ctx)
        if o is not None:
            out[name] = o
    return out


def seed_shift(set_name):
    """Сдвиг seed для повторного прогона («user-r2» -> 1000). У обычных наборов 0:
    они сравниваются на одинаковой удаче, а повтор нужен как раз с другой."""
    m = re.search(r"-r(\d+)$", set_name)
    return (int(m.group(1)) - 1) * 1000 if m else 0


def repeat_sets(sets, is_done):
    """Наборы для повторного прогона: {«user-r2»: options}. Номер общий для всех
    выбранных (одинаковая удача) - первый, который пройден ещё не всеми, поэтому
    прерванный повтор продолжается. is_done(имя) -> пройден ли прогон."""
    n = 2
    while sets and all(is_done(f"{s}-r{n}") for s in sets):
        n += 1
    return {f"{s}-r{n}": o for s, o in sets.items()}


def custom_name(opts):
    """Имя своего набора по значениям (чтобы разные значения не смешивались)."""
    short = {"temperature": "t", "top_p": "p", "top_k": "k", "min_p": "m",
             "repeat_penalty": "rp", "repeat_last_n": "rn", "presence_penalty": "pp"}
    return "custom_" + "_".join(f"{short[k]}{opts[k]:g}" for k in short if opts.get(k) is not None)

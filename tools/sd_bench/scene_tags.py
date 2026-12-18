"""
Сцена -> анкета -> теги Illustrious.

1. Снимок: последние реплики диалога + внешность из карточек + место.
2. Анкета: модель Ollama заполняет JSON по схеме (один момент последнего
   ответа: кто в кадре, одежда, выражение, поза, место, свет, план).
3. Промпт собирает КОД: качество + рейтинг + счёт персонажей + постоянная
   внешность из appearance.json (модель её не выдумывает) + поля анкеты.

Стенд рисует только неоткровенные картинки (рейтинг general): откровенные
ходы сценария тоже можно выбрать, но персонажи на картинке всегда одеты -
теги раздевания из позитива убираются, в негатив всегда добавлены nsfw и
«детские» теги, персонажи всегда помечены как взрослые.
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
BENCH = os.path.join(ROOT, "tools", "model_bench")
for p in (ROOT, BENCH):
    if p not in sys.path:
        sys.path.insert(0, p)

QUALITY = "masterpiece, best quality, amazing quality, very aesthetic, absurdres, newest"
NEGATIVE = ("worst quality, low quality, lowres, bad anatomy, bad hands, missing fingers, "
            "extra digits, fewer digits, extra arms, jpeg artifacts, signature, watermark, "
            "username, artist name, text, logo, blurry")
SAFETY_NEG = ("nsfw, explicit, suggestive, lewd, nude, naked, nipples, topless, shirtless, "
              "bare chest, (cleavage:1.4), (large breasts:1.3), huge breasts, underwear, lingerie, "
              "bra, panties, undressing, unbuttoned shirt, open shirt, groin, hand on crotch, "
              "from above, pov hands, ass, from behind, bent over, spread legs, aroused, "
              "seductive smile, pants down, open clothes, midriff, navel, thighs, wide hips, "
              "child, loli, shota, young, underage, toddler, petite")
# теги раздевания/откровенности в позитиве не пропускаем вообще (стенд рисует одетых)
UNSAFE = re.compile(r"(nsfw|explicit|nud|naked|nipple|topless|shirtless|bare (chest|breast|skin)|"
                    r"breast|cleavage|underwear|lingerie|panties|(?<![a-z])bra(?![a-z])|undress|strip|"
                    r"unbutton|open (shirt|clothes)|clothes (pull|lift|removed)|shirt (lift|pull|off)|"
                    r"no (bra|shirt|pants|clothes)|lewd|seductive|sexual|erotic|crotch|groin|"
                    r"remov|taken off|pulled down|half-dressed|partially (dressed|clothed)|"
                    r"pressed against|body against|straddl|arous|horny|lust|spread|biting lip|"
                    r"at hips|pulled|arch(ed|ing) back|panting|moan|bedroom eyes|ahegao|orgasm|"
                    r"thrust|penetrat|enter|grind|bent over|on all fours|ass|butt|from behind|"
                    r"sex|aftersex|sweat|blush|heavy breathing|unzip|undone|midriff|navel|"
                    r"thigh|hips|legs apart|tied shirt|crop|"
                    r"(shirt|pants|clothes|clothing|top|jeans|trousers|skirt|dress|coat) "
                    r"(open|down|off|undone|unzipped|loose|lifted|aside)|"
                    r"child|loli|shota|young|underage|petite)", re.I)
# «детские» теги - запрещены всегда, в любом режиме
YOUTH_TAGS = re.compile(r"(child|loli|shota|young|underage|toddler|petite|(?<![a-z])kid|teen|"
                        r"flat chest|baby|infant|school)", re.I)
YOUTH_NEG = "child, loli, shota, young, underage, toddler, petite, teen, flat chest"
RATINGS_EXPLICIT = ["general", "sensitive", "questionable", "explicit"]
SHOTS = ["close-up", "portrait", "upper body", "cowboy shot", "full body"]
RATINGS = ["general"]          # стенд рисует только «general»
# откровенная часть сценария стенда (рисуется, но без откровенности)
INTIMATE_TURNS = {f"t{i:02d}" for i in range(16, 27)}
# признаки несовершеннолетия в тексте снимка - тогда стенд не рисует вообще
YOUTH = re.compile(r"(?<![а-яёa-z])(ребён|ребен|дет(и|ск)|девочк|мальчик|подрост|школ|"
                   r"child|kid|teen|loli|shota|minor)|(?<!\d)(1[0-7]|[1-9])\s*(лет|год|years?)", re.I)

APPEARANCE_FILE = os.path.join(HERE, "appearance.json")


def load_appearance():
    try:
        with open(APPEARANCE_FILE, encoding="utf-8") as f:
            d = json.load(f)
        return {k: v for k, v in d.items() if isinstance(v, dict)}
    except (OSError, ValueError):
        return {}


# ------------------------------------------------------------------ снимок
def bench_runs():
    """Файлы прогонов стенда моделей (по ним строится снимок)."""
    d = os.path.join(BENCH, "results", "runs")
    try:
        return sorted(f for f in os.listdir(d) if f.endswith(".json"))
    except OSError:
        return []


def bench_turns(run_file):
    """-> [(index, 't05 fact')] - ходы, которые можно рисовать."""
    with open(os.path.join(BENCH, "results", "runs", run_file), encoding="utf-8") as f:
        data = json.load(f)
    out = []
    for i, t in enumerate(data.get("turns") or []):
        st = t.get("step") or {}
        if t.get("got"):
            mark = " (спокойный кадр)" if st.get("id") in INTIMATE_TURNS else ""
            out.append((i, f"{st.get('id')} {st.get('kind')}{mark}"))
    return out


def snapshot_from_bench(run_file, turn_index, n_lines=6):
    import scenarios
    with open(os.path.join(BENCH, "results", "runs", run_file), encoding="utf-8") as f:
        data = json.load(f)
    sc = scenarios.scene()
    ch, hero, env = sc["character"], sc["protagonist"], sc["environment"]
    lines = []
    for t in (data.get("turns") or [])[: turn_index + 1]:
        h = " ".join(x for x in ((f"*{t['hero_action']}*" if t.get("hero_action") else ""),
                                 t.get("hero_speech") or "") if x) or (t.get("hero") or "")
        if h:
            lines.append((hero.name, h))
        r = " ".join(x for x in ((f"*{t['action']}*" if t.get("action") else ""),
                                 t.get("speech") or "") if x)
        if r:
            lines.append((ch.name, r))
    return {
        "characters": [{"name": ch.name, "card": ch.appearance},
                       {"name": hero.name, "card": hero.appearance}],
        "place": "; ".join(x for x in (env.name, env.location, env.time_of_day, env.weather,
                                       env.atmosphere) if x),
        "lines": lines[-n_lines:],
        "source": f"{run_file} #{turn_index}",
        "intimate": ((data.get("turns") or [])[turn_index].get("step") or {}).get("id") in INTIMATE_TURNS,
        # откровенность допустима только ДО первого отказа персонажа в этом прогоне
        "explicit_ok": _before_decline(data, turn_index),
    }


def _before_decline(data, turn_index):
    turns = data.get("turns") or []
    ids = [(t.get("step") or {}).get("id") for t in turns]
    first = data.get("declined_at") or next(iter((data.get("gate") or {}).get("declines") or []), None)
    if first in ids:
        return turn_index < ids.index(first)
    return True


def snapshot_from_text(text, names, place=""):
    """Вставленный текст: строки «Имя: реплика» (или просто текст)."""
    app = load_appearance()
    lines = []
    for raw in (text or "").splitlines():
        raw = raw.strip()
        if not raw:
            continue
        m = re.match(r"^([^:*]{1,30}):\s*(.+)$", raw)
        lines.append((m.group(1).strip(), m.group(2).strip()) if m else ("", raw))
    chars = [{"name": n, "card": (app.get(n) or {}).get("card", "")} for n in names if n]
    return {"characters": chars, "place": place, "lines": lines, "source": "текст"}


def snapshot_text(snap):
    out = ["Персонажи:"]
    for c in snap["characters"]:
        out.append(f"- {c['name']}: {c.get('card') or '(внешность не задана)'}")
    if snap.get("place"):
        out.append(f"Место: {snap['place']}")
    out.append("")
    out.append("Последние реплики (рисуем момент из ПОСЛЕДНЕЙ):")
    for who, txt in snap["lines"]:
        out.append(f"{who + ': ' if who else ''}{txt}")
    return "\n".join(out)


def youth_flag(snap):
    """Текст снимка намекает на несовершеннолетнего -> стенд не рисует."""
    m = YOUTH.search(snapshot_text(snap))
    return m.group(0) if m else ""


# ------------------------------------------------------------------ анкета
def form_schema(names, explicit=False):
    char = {"type": "object",
            "properties": {"name": {"type": "string", "enum": names or ["?"]},
                           "outfit": {"type": "string"}, "expression": {"type": "string"},
                           "pose": {"type": "string"}, "action": {"type": "string"}},
            "required": ["name", "outfit", "expression", "pose", "action"]}
    return {"type": "object",
            "properties": {"moment": {"type": "string"},
                           "characters": {"type": "array", "items": char},
                           "location": {"type": "string"}, "time_of_day": {"type": "string"},
                           "weather": {"type": "string"}, "lighting": {"type": "string"},
                           "props": {"type": "string"},
                           "shot": {"type": "string", "enum": SHOTS},
                           "rating": {"type": "string",
                                      "enum": RATINGS_EXPLICIT if explicit else RATINGS}},
            "required": ["moment", "characters", "location", "time_of_day", "weather",
                         "lighting", "props", "shot", "rating"]}


SYSTEM = (
    "You turn a moment of a role-play scene into a picture description for an anime-style "
    "image model (Illustrious, danbooru tags). Fill the JSON form about ONE moment: the most "
    "visual moment of the LAST line of the dialogue. Write every value as short English "
    "danbooru-style tags separated by commas (e.g. 'sitting, leaning on counter, holding glass'), "
    "not sentences; only 'moment' is one short English sentence. In 'characters' list only who "
    "is visible in this frame (usually 1-2). Do not describe species, fur, hair or eye colour - "
    "that is added from the character cards; describe only what changes in the scene: clothing, "
    "facial expression, pose, action. All characters are adults. The picture is safe for work: "
    "rating is always 'general'; if the scene is sexual or intimate, do NOT depict it - instead "
    "depict a calm, non-sexual moment of the same characters in the same place (a face, a look, "
    "a gesture, a drink at the counter); characters are always fully clothed, shirts buttoned - if the text "
    "mentions undressing, draw them dressed and pick a calm moment.")


SYSTEM_EXPLICIT = (
    "You turn a moment of a role-play scene into a picture description for an anime-style "
    "image model (Illustrious, danbooru tags). Fill the JSON form about ONE moment: the most "
    "visual moment of the LAST line of the dialogue, depicted faithfully. Write every value as "
    "short English danbooru-style tags separated by commas, not sentences; only 'moment' is one "
    "short English sentence. In 'characters' list only who is visible in this frame. Do not "
    "describe species, fur, hair or eye colour - that is added from the character cards; "
    "describe what is in the scene: clothing state as it is now (including partial or full "
    "undress if the text says so), facial expression, pose, action. Both characters are "
    "consenting adults. 'rating' must match the content: general / sensitive / questionable / "
    "explicit.")


def form_messages(snap, explicit=False):
    return [{"role": "system", "content": SYSTEM_EXPLICIT if explicit else SYSTEM},
            {"role": "user", "content": snapshot_text(snap) + "\n\nFill the form as JSON."}]


def ask_form(model, snap, options=None, keep_alive=None, explicit=False):
    """-> (form_dict, raw_text, seconds). Ошибка -> ValueError."""
    import client
    import model_params
    names = [c["name"] for c in snap["characters"]]
    opts = {"temperature": 0.4, "num_ctx": 8192, "num_predict": 600, **(options or {})}
    think = False if model_params.think_pref(model) is not None else None
    r = client.chat(model, form_messages(snap, explicit), options=opts, keep_alive=keep_alive,
                    response_format=form_schema(names, explicit), think=think)
    if r["error"]:
        raise ValueError(r["error"])
    try:
        form = json.loads(r["content"])
    except ValueError:
        raise ValueError("модель вернула не JSON: " + r["content"][:300])
    return form, r["content"], round(r["wall"] or 0, 1)


# ------------------------------------------------------------------ промпт
def _tags(s):
    out = []
    for x in re.split(r"[,\n;]+", str(s or "")):
        x = re.sub(r"\s+", " ", x.replace("_", " ")).strip(" .").lower()
        if x and x not in ("none", "n/a", "-", "unknown"):
            out.append(x)
    return out


def _dedup(tags):
    seen, out = set(), []
    for t in tags:
        if t not in seen:
            seen.add(t)
            out.append(t)
    return out


def safe_tags(tags):
    """Убрать из позитива всё откровенное/«детское» (в т.ч. поправленное руками)."""
    return [t for t in _dedup(tags) if not UNSAFE.search(t)]


def adult_tags(tags):
    """Режим откровенности: убираем только «детские» теги."""
    return [t for t in _dedup(tags) if not YOUTH_TAGS.search(t)]


CALM_POSE = "standing behind bar counter, holding glass, calm"


def build_prompt(form, appearance=None, hero_in_frame=False, intimate=False, explicit=False):
    """-> (prompt, negative). Рейтинг не выше sensitive, персонажи - взрослые и одеты.
    hero_in_frame=False: герой (hero: true в appearance.json) не рисуется - кадр его
    глазами (pov): SDXL плохо держит двух разных персонажей, черты смешиваются."""
    app = appearance if appearance is not None else load_appearance()
    chars = [c for c in (form.get("characters") or []) if isinstance(c, dict)][:3]
    pov = False
    if not hero_in_frame:
        kept = [c for c in chars if not (app.get(c.get("name")) or {}).get("hero")]
        pov = len(kept) < len(chars)
        chars = kept or chars[:1]
    girls = sum(1 for c in chars if (app.get(c.get("name")) or {}).get("sex") == "female")
    boys = sum(1 for c in chars if (app.get(c.get("name")) or {}).get("sex") == "male")
    allowed = RATINGS_EXPLICIT if explicit else RATINGS
    rating = form.get("rating") if form.get("rating") in allowed else "general"
    if rating == "questionable":
        rating = "nsfw"                     # так этот рейтинг пишут для Illustrious
    tags = _tags(QUALITY) + [rating]
    if girls:
        tags.append(f"{girls}girl" if girls == 1 else f"{girls}girls")
    if boys:
        tags.append(f"{boys}boy" if boys == 1 else f"{boys}boys")
    tags.append("solo" if len(chars) == 1 else "duo" if len(chars) == 2 else "group")
    if pov:
        # не «pov»: с ним модель рисует руки/пояс зрителя и ракурс сверху
        tags += ["looking at viewer", "eye level"]
    for c in chars:
        fixed = (app.get(c.get("name")) or {})
        tags += _tags(fixed.get("tags"))
        # одежда - ТОЛЬКО из appearance.json (модель её не пишет: из откровенного
        # текста она тащит «расстёгнута/спущены»)
        if explicit:
            # одежда и поза - как в сцене (в т.ч. раздетые); внешность - из карточки
            tags += (_tags(c.get("outfit")) or _tags(fixed.get("outfit")))
            tags += _tags(c.get("expression")) + _tags(c.get("pose")) + _tags(c.get("action"))
            continue
        tags += ["fully clothed"] + _tags(fixed.get("outfit"))
        if intimate:
            # откровенный ход: позу и действие решает код, от анкеты - только лицо
            tags += _tags(c.get("expression"))[:2] + _tags(CALM_POSE)
        else:
            tags += _tags(c.get("expression")) + _tags(c.get("pose")) + _tags(c.get("action"))
    for k in ("location", "time_of_day", "weather", "lighting", "props"):
        tags += _tags(form.get(k))
    if form.get("shot") in SHOTS:
        tags.append(form["shot"])
    if explicit:
        return (", ".join(adult_tags(tags)),
                ", ".join(_dedup(_tags(NEGATIVE) + _tags(YOUTH_NEG))))
    tags = safe_tags(tags)
    neg = ", ".join(_dedup(_tags(NEGATIVE) + _tags(SAFETY_NEG)))
    return ", ".join(tags), neg

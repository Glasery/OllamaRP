"""
«История» по частям: длинный рассказ пишется несколькими запросами, пока не
пройдены все этапы сюжета. Чистая логика (без Tk и сети); окно - story_ui.py.

Этапы - из «Детального сценария» (scenario_stages) или, если их нет, план
составляет сама модель (скрытый запрос). На каждом этапе по кругу:
  часть текста -> чистка (clean_part) -> проверка редактором (скрытый запрос:
  всё ли из этапа есть в тексте) -> decide: ещё часть / следующий этап / конец.
Сколько писать, задаёт «Размер истории»: абзацы делятся на этапы. У этапа могут
быть свои «Минимум абзацев» и «Макс. дописываний» (goal). Настройки «мин./макс.
ответов» относятся к «Диалогу» и «Группе», здесь не действуют.

Модель видит только текущий этап (и названия пройденных), будущие - никогда.
"""
import difflib
import json
import math
import re

import scenario_stages

# по индексу в меню «Размер истории»: 0 - «—», 1 - короткая сцена ... 5 - максимум
SIZE_PARAS = (0, 4, 12, 25, 50, 100)
SIZE_STAGES = (0, 1, 3, 5, 7, 10)      # сколько этапов просить в плане
PARTS_FROM = 2                         # без этапов по частям пишем с «рассказ средней длины»
DEFAULT_STAGE_PARAS = 8                # размер не выбран («—»), а этапы есть
PART_PARAS = 6                         # абзацев в одном запросе
PART_TOKENS = 1600                     # предел ответа, если в Settings его нет
BIG_PART = 14                          # ...если автор разрешил мало дописываний
EXTRA_PARTS = 3                        # сверх плана, пока условие не выполнено
STAY_PARTS = 8                         # то же для «остаться на этапе», потом пауза
FINAL_SHARE = 1.4                      # развязке - больше равной доли: иначе она скомкана
JUDGE_FROM = 0.6                       # проверяем этап, когда написана эта доля объёма
RAW_FRACTION = 0.35                    # доля контекста под дословный текст (старее - пересказ)
WORDS_PER_PARA = 45                    # короткая реплика отдельной строкой - не целый абзац
MAX_FAILS = 3                          # столько пустых частей подряд - остановиться


# ------------------------------------------------------------ состояние ----
def blank() -> dict:
    """plan - {"background", "stages"} от модели (None - этапы из сценария);
    begin - с какой записи history идёт этот рассказ; total - сколько абзацев
    всего; note - указание автора; missing - чего не хватает этапу по мнению
    редактора; grace - до какой части не ставить паузу снова; need_plan - этапы
    сценария уже пройдены, продолжению нужен план."""
    return {"plan": None, "begin": None, "total": 0, "note": "", "missing": "", "grace": 0,
            "need_plan": False}


def clean(d, history_len: int) -> dict:
    out = blank()
    if not isinstance(d, dict):
        return out
    p = d.get("plan")
    if isinstance(p, dict):
        st = scenario_stages.clean_stages(p.get("stages"))
        if st:
            out["plan"] = {"background": str(p.get("background") or ""), "stages": st}
    num = lambda v: v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else 0
    if isinstance(d.get("begin"), int) and not isinstance(d.get("begin"), bool):
        out["begin"] = min(num(d["begin"]), history_len)
    out["total"], out["grace"] = num(d.get("total")), num(d.get("grace"))
    out["need_plan"] = d.get("need_plan") is True
    out["note"] = d["note"] if isinstance(d.get("note"), str) else ""
    out["missing"] = d["missing"] if isinstance(d.get("missing"), str) else ""
    return out


def wanted(on: bool, size_idx: int, has_stages: bool) -> bool:
    """Писать ли по частям: этапы ещё не пройдены или выбран размер побольше."""
    return bool(on and (has_stages or size_idx >= PARTS_FROM))


# --------------------------------------------------------------- объём ----
def paragraphs(text) -> list:
    return [p.strip() for p in re.split(r"\n+", str(text or "")) if p.strip()]


def paras(text) -> int:
    """Абзацы «по весу»: десяток реплик по три слова - не десять абзацев."""
    ps = paragraphs(text)
    words = len(re.findall(r"\w+", str(text or "")))
    return min(len(ps), math.ceil(words / WORDS_PER_PARA)) if ps else 0


def text_of(history, start: int = 0, end: int = None) -> str:
    return "\n\n".join(m.get("content") or "" for m in history[start:end]
                       if m.get("role") == "assistant")


def total_paras(size_idx: int, stages: list) -> int:
    """Всего абзацев: заданные в этапах минимумы + доли остальных этапов."""
    share = _share(size_idx, len(stages))
    return round(sum(st["paras"] or share for st in stages))


def _share(size_idx: int, n: int) -> float:
    return SIZE_PARAS[size_idx] / max(1, n) if 0 < size_idx < len(SIZE_PARAS) else DEFAULT_STAGE_PARAS


def goal(stages: list, idx: int, size_idx: int, written: int) -> dict:
    """Сколько писать на этапе `idx` (`written` - абзацев до него):
    target - к чему стремиться; need - меньше этого этап не закрывается;
    plan - на сколько частей делим; cap - больше частей не пишем; hard - минимум
    задан автором. Без своего минимума - остаток объёма поровну, но не меньше 60 %
    равной доли (предыдущие могли разрастись), а развязке - FINAL_SHARE доли."""
    st, n = stages[idx], len(stages)
    if st["paras"]:
        target = need = st["paras"]
    else:
        share = _share(size_idx, n)
        later = sum(x["paras"] for x in stages[idx + 1:])
        autos = sum(1 for x in stages[idx:] if not x["paras"])
        floor = FINAL_SHARE if idx >= n - 1 and n > 1 else 0.6
        target = max(3, round((total_paras(size_idx, stages) - written - later) / autos), round(floor * share))
        need = math.ceil(JUDGE_FROM * target)
    plan = max(1, round(target / PART_PARAS))
    if st["regen"] is None:
        cap = plan + (STAY_PARTS if st["on_max"] == "stay" else EXTRA_PARTS)
    else:
        cap = 1 + st["regen"]
        plan = min(plan, cap)
    return {"target": target, "need": need, "plan": plan, "cap": cap, "hard": bool(st["paras"])}


def part_size(g: dict, done: int, parts: int) -> int:
    """Абзацев в следующей части. Дописываний мало, а минимум большой - части крупнее."""
    left = max(1, g["plan"] - parts)
    big = 8 if g["target"] <= 8 * g["plan"] else BIG_PART
    return max(3, min(big, math.ceil(max(0, g["target"] - done) / left)))


def part_tokens(n: int) -> int:
    return max(PART_TOKENS, 230 * (n + 2))


# ------------------------------------------------------------- решения ----
def unchecked(parts: int, g: dict):
    """«Проверять» выключено: редактора не спрашиваем, хватает запланированных частей."""
    return True if parts >= g["plan"] else None


def decide(verdict, parts: int, done: int, g: dict, last: bool,
           on_max: str = "advance", grace: int = 0) -> str:
    """После каждой части: "more" - дописать этот этап; "advance" - следующий этап;
    "finish" - рассказ закончен; "pause" - ждать автора. verdict: True/False -
    ответ редактора, None - не спрашивали или ответ неразборчив."""
    go = "finish" if last else "advance"
    if verdict is True and (done >= g["need"] or not g["hard"] and parts >= g["plan"] + 2):
        return go
    if parts < max(g["cap"], grace):
        return "more"
    return go if on_max == "advance" else "pause"


# ------------------------------------------------------- чистка текста ----
_META = re.compile(
    r"^\W*(#{1,6}\s.*|(часть|глава|этап|сцена|part|chapter|stage|scene)\s+(\d+|[ivx]+)\b.{0,60}|"
    r"продолжение следует.*|to be continued.*|конец (части|этапа|главы|сцены)\b.{0,40}|"
    r"end of (part|stage|chapter|scene)\b.{0,40}|\[?(задание автора|author'?s task)\b.*)$", re.I)
_END = re.compile(r"^\W*(конец|финал|the end|end)\W*$", re.I)
_SEP = re.compile(r"^[\s*\-–—_#~]+$")
_SENT_END = ".!?…»\")*"


def _key(p) -> str:
    return re.sub(r"[\W_]+", " ", p.lower().replace("ё", "е")).strip()


def clean_part(text, before="", last: bool = False) -> str:
    """Готовая часть без служебных строк («Часть 2», «Продолжение следует»), без
    абзацев, уже бывших в рассказе, и без оборванного хвоста."""
    old = [k for k in map(_key, paragraphs(before)[-60:]) if len(k) >= 40]
    out = []
    for p in paragraphs(text):
        if (_META.match(p) and len(p) < 120) or (_END.match(p) and not last):
            continue
        k = _key(p)
        if len(k) >= 40 and any(
                k == o or (min(len(k), len(o)) / max(len(k), len(o)) > 0.7
                           and difflib.SequenceMatcher(None, k, o).ratio() >= 0.88) for o in old):
            continue
        out.append(p)
        if len(k) >= 40:
            old.append(k)
    while out and _SEP.match(out[-1]):
        out.pop()
    while out and _SEP.match(out[0]):
        out.pop(0)
    if out and out[-1][-1] not in _SENT_END and not _END.match(out[-1]):           # оборвано пределом ответа
        cut = max(out[-1].rfind(c) for c in ".!?…")
        if cut > 0:
            out[-1] = out[-1][:cut + 1]
        elif len(out) > 1:
            out.pop()
    return "\n\n".join(out)


def fit_raw(raw: list, max_chars: int) -> list:
    """Дословный хвост рассказа для запроса: не влезает - самые старые части
    укорачиваются с начала (роли по-прежнему чередуются)."""
    out = [{"role": m["role"], "content": m.get("content") or ""} for m in raw]
    over = sum(len(m["content"]) for m in out) - max_chars
    for m in out:
        if over <= 0:
            break
        if m["role"] != "assistant":
            continue
        keep = max(0 if m is not out[-1] else 1500, len(m["content"]) - over)
        if keep < len(m["content"]):
            over -= len(m["content"]) - keep
            m["content"] = "…" + (m["content"][-keep:] if keep else "")
    return out


# ------------------------------------------------------------- промпты ----
def _en(lang) -> bool:
    return str(lang or "").lower() == "en"


def _head(st, i, lang):
    return st["title"] or (f"Stage {i + 1}" if _en(lang) else f"Этап {i + 1}")


def _dot(s) -> str:
    s = scenario_stages.flatten(s)
    return s if not s or s[-1] in ".!?…" else s + "."


def part_prompt(stages: list, idx: int, parts: int, done: int, g: dict, *, first: bool,
                note: str = "", missing: str = "", verdict=None, lang: str = "ru") -> str:
    """Задание на очередную часть (последняя реплика user; в историю не идёт)."""
    en, st, last = _en(lang), stages[idx], idx >= len(stages) - 1
    n = part_size(g, done, parts)
    size = f"{n}–{n + 2}"
    closing = parts + 1 >= g["plan"]
    cond = st["cond"] if st["check"] else ""
    L = []
    if en:
        L.append(f"[Author's task, do not put it into the text.] Write the {'beginning' if first else 'next part'} "
                 f"of the story: {size} full paragraphs.")
        if not first:
            L.append("Continue exactly from where the text stopped; do not repeat or retell what is written.")
        if idx:
            L.append("Already told: " + "; ".join(_head(s, i, lang) for i, s in enumerate(stages[:idx])) + ".")
        L.append(f"The plot is now at “{_head(st, idx, lang)}”. {_dot(st['desc'])}".strip())
        if verdict is True and last:
            L.append("The ending is already written. Add an epilogue scene: what became of the characters after it; "
                     "no new conflicts and no repetition.")
        elif verdict is True:
            L.append("These events have already happened. Stay in the scene a little longer: consequences, talk, "
                     "feelings, details - no new major events and no repetition.")
        elif not closing:
            L.append("Show only the first events of this stage, in detail, as live scenes; do not bring it to its end yet."
                     if parts == 0 else "Move the events of this stage further, but do not bring it to its end yet.")
        else:
            L.append("Bring this stage to its end: everything described in it must happen, shown as a scene, not retold."
                     + (f" By the end of the part: {_dot(cond)}" if cond else ""))
            if missing:
                L.append(f"The text still lacks: {_dot(missing)} Write exactly that.")
        L.append("This is the finale: give the story a complete ending - the main question is settled, no new mysteries."
                 if last and closing else
                 "Do not end the story and do not sum it up; do not go beyond this stage.")
        L.append("Do not invent important facts that are neither in the text nor in the task (secrets, kinship, "
                 "deaths, culprits): they would contradict the rest of the story.")
        if note:
            L.append(f"Author's wish: {_dot(note)}")
        L.append("Write only the story text: no headings, part numbers or explanations.")
        return " ".join(L)
    L.append(f"[Задание автора, в текст не вставлять.] Напиши {'начало рассказа' if first else 'следующую часть рассказа'}: "
             f"{size} полных абзацев.")
    if not first:
        L.append("Продолжай ровно с того места, где остановился текст; не повторяй и не пересказывай написанное.")
    if idx:
        L.append("Уже рассказано: " + "; ".join(_head(s, i, lang) for i, s in enumerate(stages[:idx])) + ".")
    L.append(f"Сейчас в сюжете «{_head(st, idx, lang)}». {_dot(st['desc'])}".strip())
    if verdict is True and last:
        L.append("Концовка уже написана. Добавь к ней сцену-эпилог: что стало с героями потом; без новых конфликтов "
                 "и без повторов.")
    elif verdict is True:
        L.append("Эти события уже произошли. Побудь в этой сцене ещё: последствия, разговор, чувства, детали - "
                 "без новых крупных событий и без повторов.")
    elif not closing:
        L.append("Покажи только первые события этого этапа, подробно, живыми сценами; до его конца пока не доводи."
                 if parts == 0 else "Двигай события этого этапа дальше, но до его конца пока не доводи.")
    else:
        L.append("Доведи этот этап до конца: всё, что в нём описано, должно произойти - сценой, а не пересказом."
                 + (f" К концу части: {_dot(cond)}" if cond else ""))
        if missing:
            L.append(f"В тексте ещё нет: {_dot(missing)} Напиши именно это.")
    L.append("Это финал: дай истории цельную, законченную концовку - главный вопрос решён, новых тайн и планов на "
             "будущее не открывай." if last and closing else
             "Историю не заканчивай и итогов не подводи; дальше этого этапа не заходи.")
    L.append("Важных фактов, которых нет ни в тексте, ни в задании (тайны, родство, смерти, виновники), от себя не "
             "добавляй: они разойдутся с продолжением.")
    if note:
        L.append(f"Пожелание автора: {_dot(note)}")
    L.append("Пиши только текст рассказа: без заголовков, номеров частей и пояснений.")
    return " ".join(L)


PLAN_SCHEMA_ITEM = {"type": "object", "required": ["title", "desc", "cond"],
                    "properties": {k: {"type": "string"} for k in ("title", "desc", "cond")}}


def plan_schema(n: int) -> dict:
    return {"type": "object", "required": ["background", "stages"], "properties": {
        "background": {"type": "string"},
        "stages": {"type": "array", "minItems": n, "maxItems": n, "items": PLAN_SCHEMA_ITEM}}}


def plan_prompt(n: int, *, going: bool = False, note: str = "", lang: str = "ru") -> str:
    """Просьба составить план (последняя реплика user после описания сцены)."""
    if _en(lang):
        return (
            ("The beginning of the story is written above. Do not write the text now: plan what happens NEXT"
             if going else "Do not write the story now: first make its plan")
            + f", {n} stages in order. Rely on the scenario and the characters, keep every event the scenario names, "
              "invent only what is missing. Each stage follows from the previous one and brings something new, the facts never contradict each other; "
              "tension grows; the last stage is the resolution: the main question of the story is answered, "
              "not put off. "
              "title - 2-5 words. desc - 2-3 sentences: what concretely happens. "
              "cond - one sentence: what must have happened by the end of the stage. "
              "background - the starting situation before the first stage: where, who, what is going on; "
              "WITHOUT the events of the stages."
            + (f" Author's wish: {_dot(note)}" if note else "") + " Answer with JSON.")
    return (
        ("Начало рассказа написано выше. Сейчас текст не пиши: составь план того, что будет ДАЛЬШЕ"
         if going else "Сейчас рассказ не пиши: сначала составь его план")
        + f", {n} этапов по порядку. Опирайся на сценарий и персонажей, сохрани все события, которые названы в "
          "сценарии, придумывай только недостающее. Каждый этап вытекает из предыдущего и приносит новое, факты в этапах не противоречат друг другу; "
          "напряжение растёт; последний этап - развязка: главный вопрос истории получает ответ, а не "
          "откладывается на потом. "
          "title - 2-5 слов. desc - 2-3 предложения: что именно происходит. "
          "cond - одно предложение: что должно случиться к концу этапа. "
          "background - исходная ситуация до первого этапа: где, кто, что происходит; БЕЗ событий этапов."
        + (f" Пожелание автора: {_dot(note)}" if note else "") + " Ответь JSON.")


def parse_plan(raw, n: int, lang: str = "ru") -> dict:
    """Ответ -> план. Не разобрали - обычная драматургия без подробностей."""
    try:
        d = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        d = None
    st = []
    if isinstance(d, dict) and isinstance(d.get("stages"), list):
        st = [s for s in scenario_stages.clean_stages(d["stages"]) if s["desc"]]
    if len(st) >= 2:
        return {"background": str(d.get("background") or "").strip(), "stages": st[:max(n, 2)]}
    arc = ([("Setup", "The characters and the situation; the event that starts the story."),
            ("Development", "The characters act; the first obstacles and conversations."),
            ("Complication", "Things get worse: a new obstacle, a conflict or a discovery."),
            ("Climax", "The decisive moment of the story."),
            ("Resolution", "The consequences and the ending.")] if _en(lang) else
           [("Завязка", "Герои и обстановка; событие, с которого всё начинается."),
            ("Развитие", "Герои действуют; первые препятствия и разговоры."),
            ("Осложнение", "Становится труднее: новое препятствие, ссора или открытие."),
            ("Кульминация", "Решающий момент истории."),
            ("Развязка", "Последствия и концовка.")])
    if n < 5:
        arc = [arc[0], arc[2], arc[4]]
    return {"background": "", "stages": scenario_stages.clean_stages(
        [{"title": a, "desc": b} for a, b in arc])}


# Ollama отдаёт поля схемы ПО АЛФАВИТУ: «чего нет» должно идти раньше вердикта
JUDGE_SCHEMA = {"type": "object", "required": ["absent", "done"],
                "properties": {"absent": {"type": "string"}, "done": {"type": "boolean"}}}


def judge_messages(stage: dict, text: str, last: bool, lang: str = "ru", max_chars: int = 14000) -> list:
    """Скрытый запрос редактору: всё ли из этапа уже есть в тексте."""
    if len(text) > max_chars:
        text = text[:max_chars // 2] + "\n[…]\n" + text[-max_chars // 2:]
    need = [x for x in (stage["desc"], stage["cond"] if stage["check"] else "") if x]
    if _en(lang):
        if last:
            need.append("The story has a complete ending: it does not break off in the middle of the action.")
        sys = ("You are an editor. You check whether a fragment of a story already contains everything planned for "
               "its stage. Judge only by the text: hints, plans and intentions do not count, the event must have "
               "happened. Small deviations from the plan are fine. absent - briefly, what has not happened yet "
               "(empty if everything has). done - true if everything has happened. Answer with JSON.")
        user = (f"Stage: {stage['title'] or '-'}\nMust happen:\n" + "\n".join(f"- {_dot(x)}" for x in need)
                + f"\n\nText:\n{text}")
    else:
        if last:
            need.append("История получила законченную концовку: она не обрывается посреди действия.")
        sys = ("Ты - редактор. Ты проверяешь, есть ли в отрывке рассказа всё, что запланировано для его этапа. Суди "
               "только по тексту: намёки, планы и намерения не считаются, событие должно произойти. Мелкие отличия "
               "от плана допустимы. absent - коротко, чего ещё не произошло (пусто, если всё произошло). done - "
               "true, если произошло всё. Ответь JSON.")
        user = (f"Этап: {stage['title'] or '-'}\nДолжно произойти:\n" + "\n".join(f"- {_dot(x)}" for x in need)
                + f"\n\nТекст:\n{text}")
    return [{"role": "system", "content": sys}, {"role": "user", "content": user}]


def parse_judge(raw):
    """-> (True/False/None, чего не хватает)."""
    try:
        d = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        d = None
    if not isinstance(d, dict) or not isinstance(d.get("done"), bool):
        return None, ""
    miss = scenario_stages.flatten(d.get("absent"))[:400]
    return d["done"], "" if d["done"] else miss


def plan_lines(scn, lang: str = "ru") -> str:
    """Этапы сценария одним списком - когда история пишется ОДНИМ запросом."""
    head = "The plot in order:" if _en(lang) else "События по порядку:"
    return head + " " + " ".join(f"{i + 1}. {_head(s, i, lang)}: {_dot(s['desc'])}" if s["desc"]
                                 else f"{i + 1}. {_dot(_head(s, i, lang))}"
                                 for i, s in enumerate(scn.stages))

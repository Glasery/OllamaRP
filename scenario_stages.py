"""
«Детальный сценарий»: сценарий делится на этапы, модель никогда не видит будущих.

Два режима (Scenario.stage_mode):
  "append"  - этапы ДОПОЛНЯЮТ друг друга: модель видит все пройденные этапы и
              текущий (он помечен как самый важный). Переход - только по счётчику:
              через `min` ответов добавляется следующий этап. Ни судьи, ни макс.
  "replace" - этап ЗАМЕНЯЕТ предыдущий: модель видит только текущий. У каждого
              этапа свои настройки:
                cond   - условие перехода (видит только «судья», не персонаж -
                         иначе модель бросается его выполнять);
                check  - проверять условие (короткий запрос «ДА/НЕТ» после каждого
                         ответа между min и max);
                min    - до стольких ответов этап не закрывается никогда;
                max    - (только с проверкой) к этому ответу условие не выполнено ->
                on_max - "advance" перейти дальше / "pause" пауза (ждать игрока) /
                         "stay" остаться и проверять дальше.
              Без проверки: этап сменяется сам по `min`.

«История» (story_run) числа ответов не использует, у неё свои поля этапа:
  paras - минимум абзацев (0 - сам, из «Размера истории»);
  regen - сколько раз можно дописать этап, если не хватает абзацев или не
          выполнено условие (None - сам).

Состояние в приложении: {"idx", "start", "paused", "done", "fresh"};
ответов на этапе - реплик персонажей (role=assistant) в history[start:].
fresh - этап только что сменился: в ближайший запрос добавляется разовое
«только что сюжет перешёл к...».
"""
import re

MIN_LIMIT = 1
MAX_LIMIT = 300
PARAS_LIMIT, REGEN_LIMIT = 200, 50
DEFAULT_MIN = 6
DEFAULT_MAX = 14
JUDGE_WINDOW = 6          # сколько последних реплик видит судья
JUDGE_CHARS = 700         # обрезка одной реплики для судьи
REMIND_CHARS = 260        # обрезка описания этапа в напоминании у конца диалога
MODES = ("append", "replace")
ON_MAX = ("advance", "pause", "stay")


def _int(v, default):
    try:
        return int(float(str(v).strip().replace(",", ".")))
    except (TypeError, ValueError):
        return default


def flatten(text) -> str:
    """Многострочный текст -> одна строка (абзацы через пробел).
    Пустые строки внутри поля карточки модели читают как конец блока - и
    хуже следуют тексту ниже (проверено на Omega-Arsenal)."""
    return re.sub(r"\s*\n\s*", " ", str(text or "")).strip()


def clean_stage(d) -> dict:
    d = d if isinstance(d, dict) else {}
    lo = max(MIN_LIMIT, min(MAX_LIMIT, _int(d.get("min"), DEFAULT_MIN)))
    hi = max(lo, min(MAX_LIMIT, _int(d.get("max"), max(lo, DEFAULT_MAX))))
    regen = _int(d.get("regen"), -1)
    on_max = d.get("on_max") if d.get("on_max") in ON_MAX else "advance"
    return {"title": str(d.get("title") or "").strip(),
            "desc": str(d.get("desc") or "").strip(),
            "cond": str(d.get("cond") or d.get("goal") or "").strip(),
            "check": bool(d.get("check", True)),
            "min": lo, "max": hi, "on_max": on_max,
            "paras": max(0, min(PARAS_LIMIT, _int(d.get("paras"), 0))),
            "regen": None if regen < 0 else min(REGEN_LIMIT, regen)}


def clean_stages(lst) -> list:
    return [clean_stage(x) for x in (lst if isinstance(lst, list) else [])
            if isinstance(x, dict)]


def clean_mode(v) -> str:
    return v if v in MODES else "append"


def active(scn) -> bool:
    return bool(scn is not None and getattr(scn, "staged", False)
                and getattr(scn, "stages", None))


def mode_of(scn) -> str:
    return clean_mode(getattr(scn, "stage_mode", "append"))


def blank_state() -> dict:
    return {"idx": 0, "start": 0, "paused": False, "done": False, "fresh": False}


def clean_state(d, n_stages: int, history_len: int) -> dict:
    d = d if isinstance(d, dict) else {}
    idx = max(0, min(max(0, n_stages - 1), _int(d.get("idx"), 0)))
    start = max(0, min(history_len, _int(d.get("start"), 0)))
    return {"idx": idx, "start": start, "paused": bool(d.get("paused")),
            "done": bool(d.get("done")), "fresh": bool(d.get("fresh"))}


def replies_since(history, start: int) -> int:
    return sum(1 for m in history[start:] if isinstance(m, dict) and m.get("role") == "assistant")


def _next(scn, state) -> str:
    return "finish" if state["idx"] >= len(scn.stages) - 1 else "advance"


def decide(scn, state: dict, replies: int) -> str:
    """После очередного ответа персонажа: "none" - ничего; "check" - спросить
    судью (дальше after_judge); "advance" - следующий этап; "finish" - этапы кончились."""
    if not active(scn) or state.get("done"):
        return "none"
    st = scn.stages[state["idx"]]
    if replies < st["min"]:
        return "none"                                   # до минимума - никогда
    if mode_of(scn) == "append" or not st["check"]:
        return _next(scn, state)                        # переход по счётчику
    return "check"


def after_judge(scn, state: dict, yes, replies: int) -> str:
    """Ответ судьи (True/False/None) -> "advance"/"finish"/"pause"/"none"."""
    if not active(scn) or state.get("done"):
        return "none"
    if yes is True:
        return _next(scn, state)
    st = scn.stages[state["idx"]]
    if replies >= st["max"] and not state.get("paused"):
        if st["on_max"] == "advance":
            return _next(scn, state)
        if st["on_max"] == "pause":
            return "pause"
    return "none"                                       # "stay" / после паузы - проверяем дальше


def advance(state: dict, history_len: int, n_stages: int) -> dict:
    """Следующий этап (на последнем - отметка «пройден»)."""
    if state["idx"] >= n_stages - 1:
        return {**state, "done": True, "paused": False}
    return {"idx": state["idx"] + 1, "start": history_len, "paused": False, "done": False,
            "fresh": True}


def back(state: dict, history_len: int) -> dict:
    return {"idx": max(0, state["idx"] - 1), "start": history_len, "paused": False,
            "done": False, "fresh": True}


# ------------------------------------------------------------------ промпты
def _head(st, i, lang):
    return st["title"] or (f"Stage {i + 1}" if lang == "en" else f"Этап {i + 1}")


def prompt_lines(scn, idx: int, lang="ru") -> list:
    """Строки этапов для блока «Сценарий» персонажа. Будущие этапы и условия
    перехода не показываются никогда."""
    if not active(scn):
        return []
    idx = max(0, min(len(scn.stages) - 1, idx))
    en = lang == "en"
    if mode_of(scn) == "append":
        out = ["How the story has developed (in order):" if en else "Как развивался сюжет (по порядку):"]
        for i in range(idx + 1):
            st = scn.stages[i]
            line = f"{i + 1}. {_head(st, i, lang)}"
            if st["desc"]:
                line += f": {flatten(st['desc'])}"
            if i == idx:
                line += (" - NEW, the most important now: take it into account first."
                         if en else " - НОВОЕ, сейчас главное: учитывай это в первую очередь.")
            out.append(line)
    else:
        st = scn.stages[idx]
        out = [(f"Current stage: {_head(st, idx, lang)}" if en
                else f"Сейчас этап: {_head(st, idx, lang)}")]
        if st["desc"]:
            out.append(("What happens now: " if en else "Что происходит сейчас: ") + flatten(st["desc"]))
    out.append("This is NOT the end of the story: play the current stage in detail and without "
               "hurrying; do not jump ahead and do not wrap the plot up." if en else
               "Это НЕ конец истории: играй текущий этап подробно и не спеша; "
               "не забегай вперёд и не завершай сюжет.")
    return out


def reminder(scn, state: dict, lang="ru") -> str:
    """Короткое напоминание о текущем этапе - вставляется у КОНЦА запроса (маленькие
    модели сильнее слушают то, что ближе к последней реплике). В историю чата не
    попадает. С fresh - разовое «только что сюжет перешёл к...»."""
    if not active(scn) or state.get("done") and not state.get("fresh"):
        return ""
    idx = max(0, min(len(scn.stages) - 1, state.get("idx", 0)))
    st = scn.stages[idx]
    desc = flatten(st["desc"])
    if len(desc) > REMIND_CHARS:
        desc = desc[:REMIND_CHARS].rsplit(" ", 1)[0] + "…"
    en = lang == "en"
    head = _head(st, idx, lang)
    parts = []
    if state.get("fresh"):
        parts.append(f"The story has just moved on: {head}. React to this change."
                     if en else f"Сюжет только что перешёл дальше: {head}. Отреагируй на эту перемену.")
    parts.append((f"Current stage - {head}" if en else f"Сейчас этап - {head}")
                 + (f": {desc.rstrip('.!?…;:, ')}" if desc else "") + ".")
    parts.append("Do not hurry and do not jump ahead." if en else "Не спеши и не забегай вперёд.")
    return ("[Scene note: " if en else "[Заметка о сцене: ") + " ".join(parts) + "]"


def inject_reminder(messages: list, note: str) -> list:
    """Копия запроса с заметкой у конца: дописывается к последнему user-сообщению
    (так её понимает любой шаблон чата); если последнее - не user, добавляется
    system-сообщением в конец."""
    if not note:
        return messages
    msgs = [dict(m) for m in messages]
    if msgs and msgs[-1].get("role") == "user":
        msgs[-1]["content"] = f"{msgs[-1].get('content') or ''}\n\n{note}"
    else:
        msgs.append({"role": "system", "content": note})
    return msgs


def judge_messages(stage: dict, history, lang="ru") -> list:
    """Короткий скрытый запрос «судье»: выполнено ли условие этапа."""
    recent = [m for m in history if isinstance(m, dict) and m.get("role") in ("user", "assistant")]
    recent = recent[-JUDGE_WINDOW:]
    lines = []
    for m in recent:
        who = m.get("speaker") or ("hero" if m.get("role") == "user" else "character")
        txt = re.sub(r"\s+", " ", str(m.get("content") or "")).strip()[:JUDGE_CHARS]
        lines.append(f"[{who}] {txt}")
    dialog = "\n".join(lines)
    cond = flatten(stage.get("cond") or stage.get("desc") or "")
    if lang == "en":
        sys = ("You are a referee, not a character. You only decide whether a condition in a "
               "role-play scene has been met. Answer with exactly one word: YES or NO.")
        user = (f"Stage: {stage.get('title') or '-'}\nCondition: {cond}\n\n"
                f"Latest lines:\n{dialog}\n\nHas the condition been met? YES or NO.")
    else:
        sys = ("Ты - судья, а не персонаж. Ты только решаешь, выполнено ли условие в ролевой "
               "сцене. Отвечай ровно одним словом: ДА или НЕТ.")
        user = (f"Этап: {stage.get('title') or '-'}\nУсловие: {cond}\n\n"
                f"Последние реплики:\n{dialog}\n\nУсловие выполнено? ДА или НЕТ.")
    return [{"role": "system", "content": sys}, {"role": "user", "content": user}]


def parse_judge(text):
    """'ДА' -> True, 'НЕТ' -> False, непонятно -> None."""
    low = re.sub(r"[^a-zа-яё ]", " ", str(text or "").lower()).split()
    for w in low[:5]:
        if w in ("да", "yes", "выполнено"):
            return True
        if w in ("нет", "no", "не"):
            return False
    return None

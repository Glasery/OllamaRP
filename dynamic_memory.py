"""
Динамическая память персонажа-собеседника: краткий, ограниченный по размеру
список самого важного, что с ним случилось и как он изменился. Хранится в
самом пресете персонажа (`Character.dyn_memory`), подставляется в его блок
системного промпта и переживает отдельные диалоги.

Память СТРУКТУРИРОВАНА - три фиксированных раздела (SECTIONS):
    relationships  - Отношения
    character      - Изменения персонажа (внешность, привычки, взгляды, цели)
    key_events     - Важные события и факты
Раньше разделов было пять (внешность и характер врозь, «Недавние события»
отдельно): модель писала одно и то же в несколько разделов и засоряла их
сиюминутным настроением. Старые заголовки понимаются (_ALIASES): их пункты
переходят в новые разделы.

Почему так. Когда память переписывалась свободным текстом, за сотни реплик
структура «уплывала». Теперь:
- модель отвечает JSON-объектом по схеме DYN_SCHEMA (structured outputs
  Ollama): разделы гарантированы самим форматом;
- хранится и показывается пользователю обычный текст с заголовками разделов
  (его можно править руками), а код при КАЖДОМ обновлении разбирает его на
  разделы (parse_text) и собирает заново (render) - структура не может
  потеряться, даже если пользователь правил текст или он остался от старой
  версии (старый «плоский» список попадает в «Важные события»).

Чистая логика без tkinter (тестируется отдельно): промпт для скрытого запроса,
схема, разбор/сборка текста, разбор ответа модели и жёсткий предел размера.
Когда и как запросы запускаются - в gui.App (`_dyn_*`).

Принципы:
- вход запроса - ТОЛЬКО новые сводки памяти диалога + текущая динамическая
  память (вход ограничен и от длины диалога не зависит);
- модель решает, есть ли что-то важное (`important_changes`): нет - память не
  трогаем (не дублируем память диалога каждый раз);
- размер ограничен (`DYN_MEMORY_LIMIT`, настройка): просим модель уложиться, а
  переполнение режем в коде (самые старые пункты крупнейшего раздела);
- подозрительный ответ (память «усохла» без нужды - обычно сломанный ответ
  слабой модели) отвергается, старая память остаётся.
"""
import json
import re

DYN_MEMORY_LIMIT = 8000        # дефолт предела, символов; выше память не растёт
DYN_LIMIT_MIN = 500            # допустимые границы настройки «Предел динамической памяти»
DYN_LIMIT_MAX = 30000
OLD_DEFAULT_LIMIT = 4000       # прежний дефолт; в сохранённых настройках читается как новый
DYN_NEW_MAX_ITEMS = 8          # сколько необработанных сводок держим (вход запроса ограничен)
DYN_MIN_NEW = 2                # авто-обновление - когда накопилось не меньше стольких новых
                               # сводок памяти диалога (т.е. в 2 раза реже, чем после каждой)
REWRITE_AT = 0.8               # память заполнена на столько от предела -> полная перезапись (сжатие)
FULL_GOAL = 0.6                # ...до такой доли предела (иначе сжатие повторялось бы каждый раз)
MAX_REMOVE_RATIO = 0.3         # дельта-режим: за раз можно удалить не больше этой доли пунктов
SHRINK_GUARD_FROM = 600        # короче текущая память - защиту от «усыхания» не применяем
SHRINK_GUARD_RATIO = 0.4       # новый текст < 40 % старого - подозрительно...
SHRINK_GUARD_FULL = 0.9        # ...если только старая не была почти у предела (тогда сжатие ожидаемо)

SECTIONS = ("relationships", "character", "key_events")
TITLES = {
    "ru": {"relationships": "Отношения", "character": "Изменения персонажа",
           "key_events": "Важные события и факты"},
    "en": {"relationships": "Relationships", "character": "Character changes",
           "key_events": "Key events and facts"},
}
# для разбора заголовков: любые из названий (RU/EN) и ключей, без регистра
_ALIASES = {
    # прежние пять разделов
    "изменения отношений": "relationships", "relationship changes": "relationships",
    "изменения внешности": "character", "appearance changes": "character", "appearance": "character",
    "изменения характера": "character", "personality changes": "character", "personality": "character",
    "важные события": "key_events", "key events": "key_events",
    "недавние события": "key_events", "recent events": "key_events", "recent_events": "key_events",
}
for _lang_titles in TITLES.values():
    for _k, _v in _lang_titles.items():
        _ALIASES[_v.lower()] = _k
for _k in SECTIONS:
    _ALIASES[_k] = _k

# Схема structured outputs (payload["format"]). `important_changes` идёт ПЕРВЫМ:
# модель сначала решает, есть ли что записывать, и только потом пишет разделы.
DYN_SCHEMA = {
    "type": "object",
    "properties": {
        "important_changes": {"type": "boolean"},
        **{k: {"type": "array", "items": {"type": "string"}} for k in SECTIONS},
    },
    "required": ["important_changes", *SECTIONS],
    "additionalProperties": False,
}

NO_CHANGES = "НЕТ_ИЗМЕНЕНИЙ"          # запасной текстовый маркер (если модель не держит JSON)
_NO_CHANGES_RE = re.compile(
    r"^\W*(НЕТ[_\s-]*ИЗМЕНЕНИЙ|NO[_\s-]*CHANGES?)\W*$", re.IGNORECASE)

# Схема ДЕЛЬТА-режима: раздел-список = НОВЫЕ пункты, remove = номера пунктов
# памяти, которые удалить.
DYN_DELTA_SCHEMA = {
    "type": "object",
    "properties": {
        "important_changes": {"type": "boolean"},
        **{k: {"type": "array", "items": {"type": "string"}} for k in SECTIONS},
        "remove": {"type": "array", "items": {"type": "integer"}},
    },
    "required": ["important_changes", *SECTIONS, "remove"],
    "additionalProperties": False,
}

# ---- промпт: ПРАВИЛА (редактируются пользователем) + ФОРМАТ (фиксированный) ----
DYN_RULES = (
    "Ты ведёшь долговременную память персонажа ролевой игры: то, что он будет "
    "помнить и через месяц, в других сценах. Тебе дают текущую память и новые "
    "события.\n"
    "Разделы:\n"
    "- relationships — что прочно изменилось между персонажем и другими людьми: "
    "сблизились, поссорились, простил, стал доверять, вражда, долг;\n"
    "- character — что прочно изменилось в самом персонаже: внешность и шрамы, "
    "привычки, взгляды, цели, страхи;\n"
    "- key_events — важные события и факты: подарки, обещания и сроки, условные "
    "слова и их смысл, тайны, потери, открытия, незаконченные дела, а также раны и "
    "шрамы главного героя: где именно и отчего.\n"
    "Правила: один пункт — одно короткое предложение; имена, названия и дни "
    "переписывай точно. Каждый факт записывай ОДИН раз, в один самый подходящий "
    "раздел. Ничего не додумывай.\n"
    "Не записывай: настроение и чувства на эту минуту; где персонажи сейчас и что "
    "делают; ход ссоры и подробности интимной сцены; то, что уже есть в памяти. "
    "Если нового важного нет (обычный разговор, мелочи) — important_changes=false. "
    "Объём всей памяти — не более {limit} символов."
)
DYN_RULES_EN = (
    "You keep the long-term memory of a roleplay character: what they will still "
    "remember a month later, in other scenes. You are given the current memory and "
    "new events.\n"
    "Sections:\n"
    "- relationships — what lastingly changed between the character and other "
    "people: grew closer, quarrelled, forgave, came to trust, enmity, debt;\n"
    "- character — what lastingly changed in the character: appearance and scars, "
    "habits, views, goals, fears;\n"
    "- key_events — important events and facts: gifts, promises and deadlines, code "
    "words and their meaning, secrets, losses, discoveries, unfinished business, and "
    "also the wounds and scars of the protagonist: where exactly and from what.\n"
    "Rules: one item is one short sentence; copy names, titles and days exactly. "
    "Record each fact ONCE, in the single most suitable section. Do not invent "
    "anything.\n"
    "Do not record: the mood and feelings of the moment; where the characters are "
    "now and what they are doing; the course of a quarrel or details of an intimate "
    "scene; anything already in the memory. If there is nothing new of importance "
    "(ordinary talk, trivia) — important_changes=false. The whole memory must stay "
    "within {limit} characters."
)
_KEYS_SPEC = ("{\"important_changes\": true|false, \"relationships\": [%(s)s], "
              "\"character\": [%(s)s], \"key_events\": [%(s)s]")
_FORMAT_SPEC = (
    "\n\nФормат ответа — ТОЛЬКО JSON-объект без пояснений и без markdown: "
    + _KEYS_SPEC % {"s": "строки"} + "}. Выводи ПОЛНУЮ обновлённую память: "
    "старые пункты вместе с новыми. Память почти заполнена, поэтому обязательно "
    "СОЖМИ её до {goal} символов или меньше: слей близкие пункты в один, убери "
    "мелочи, выполненное и устаревшее; имена, шрамы, тайны, обещания и условные "
    "слова не теряй."
)
_FORMAT_SPEC_EN = (
    "\n\nAnswer format — ONLY a JSON object with no explanations and no markdown: "
    + _KEYS_SPEC % {"s": "strings"} + "}. Output the FULL updated memory: the "
    "old items together with the new ones. The memory is almost full, so you must "
    "CONDENSE it to {goal} characters or less: merge related items into one, drop "
    "trivia, finished and outdated items; do not lose names, scars, secrets, "
    "promises and code words."
)
_FORMAT_SPEC_DELTA = (
    "\n\nФормат ответа — ТОЛЬКО JSON-объект без пояснений и без markdown: "
    + _KEYS_SPEC % {"s": "строки"} + ", \"remove\": [числа]}. Выводи ТОЛЬКО "
    "ИЗМЕНЕНИЯ, а не всю память: в разделах — только НОВЫЕ пункты, которых ещё "
    "нет в памяти (обычно 1-7 на все разделы); в remove — номера [N] пунктов, "
    "которые из-за новых событий стали неверны, выполнены или повторяются. "
    "Пустой список — ничего не добавлять/удалять."
)
_FORMAT_SPEC_DELTA_EN = (
    "\n\nAnswer format — ONLY a JSON object with no explanations and no markdown: "
    + _KEYS_SPEC % {"s": "strings"} + ", \"remove\": [numbers]}. Output ONLY THE "
    "CHANGES, not the whole memory: in the sections put only NEW items that are not "
    "in the memory yet (usually 1-7 in all sections together); in remove the "
    "numbers [N] of items that the new events made wrong, fulfilled or duplicated. "
    "An empty list means nothing to add/remove."
)


def _is_en(lang) -> bool:
    return (lang or "ru").lower().startswith("en")


def default_rules(lang: str = "ru") -> str:
    """Стандартный текст правил (его показывает окно правки промпта)."""
    return DYN_RULES_EN if _is_en(lang) else DYN_RULES


def builtin_rules() -> set:
    """Встроенные тексты правил на всех языках (чтобы не хранить дефолт как «свой»)."""
    return {DYN_RULES.strip(), DYN_RULES_EN.strip()}


def clamp_limit(v) -> int:
    """Предел из настройки -> число в [DYN_LIMIT_MIN, DYN_LIMIT_MAX]; пусто /
    мусор / bool -> DYN_MEMORY_LIMIT; прежний дефолт 4000 -> новый дефолт."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return DYN_MEMORY_LIMIT
    if int(v) == OLD_DEFAULT_LIMIT:
        return DYN_MEMORY_LIMIT
    return max(DYN_LIMIT_MIN, min(DYN_LIMIT_MAX, int(v)))


# ----------------------------------------------------------- разделы <-> текст ----
def empty_sections() -> dict:
    return {k: [] for k in SECTIONS}


_BULLET_RE = re.compile(r"^\s*(?:[-*•·]+|\d+[.)])\s*")
_HEAD_RE = re.compile(r"^\s*(?:#{1,6}\s*)?(.+?)\s*:?\s*$")


def _clean_item(s) -> str:
    s = _BULLET_RE.sub("", str(s)).strip()
    return re.sub(r"\s+", " ", s)


def _dedupe(items) -> list:
    seen, out = set(), []
    for it in items:
        it = _clean_item(it)
        key = it.lower()
        if it and key not in seen:
            seen.add(key)
            out.append(it)
    return out


def parse_text(text: str) -> dict:
    """Текст памяти -> {раздел: [пункты]}. Понимает заголовки разделов (с `#`
    или без, RU/EN, с двоеточием или без) и маркеры пунктов; строки ДО первого
    заголовка (старая «плоская» память, свободный текст) попадают в
    key_events - ничего не теряется."""
    out = empty_sections()
    cur = "key_events"
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        m = _HEAD_RE.match(line)
        if m:                                   # «- пункт» сюда не попадёт: дефис остаётся в тексте
            key = _ALIASES.get(m.group(1).strip().rstrip(":").lower())
            if key:
                cur = key
                continue
        item = _clean_item(line)
        if item:
            out[cur].append(item)
    return {k: _dedupe(v) for k, v in out.items()}


def render(sections: dict, lang: str = "ru") -> str:
    """{раздел: [пункты]} -> текст памяти (пустые разделы пропускаются)."""
    titles = TITLES["en" if _is_en(lang) else "ru"]
    blocks = []
    for k in SECTIONS:
        items = _dedupe((sections or {}).get(k) or [])
        if items:
            blocks.append(f"### {titles[k]}\n" + "\n".join(f"- {it}" for it in items))
    return "\n\n".join(blocks)


def normalize_text(text: str, lang: str = "ru", limit: int = DYN_MEMORY_LIMIT) -> str:
    """Привести любой текст памяти к каноническому виду (разделы + лимит)."""
    return render(fit_sections(parse_text(text), limit, lang), lang)


def fit_sections(sections: dict, limit: int = DYN_MEMORY_LIMIT, lang: str = "ru") -> dict:
    """Уложить память в `limit` символов (в отрисованном виде): пока не
    влезает, у самого ОБЪЁМНОГО раздела отбрасывается самый старый (первый)
    пункт; последний пункт, если и он не лезет, обрезается по слову."""
    secs = {k: _dedupe((sections or {}).get(k) or []) for k in SECTIONS}
    if limit <= 0:
        return secs
    while len(render(secs, lang)) > limit:
        sized = [(sum(len(i) + 4 for i in v), k) for k, v in secs.items() if v]
        if not sized:
            break
        _, k = max(sized)
        if len(secs[k]) > 1:
            secs[k].pop(0)
            continue
        # в самом объёмном разделе один пункт - режем его текст
        over = len(render(secs, lang)) - limit
        item = secs[k][0]
        cut = item[:max(1, len(item) - over - 1)]
        sp = cut.rfind(" ")
        if sp > len(cut) // 2:
            cut = cut[:sp]
        secs[k][0] = cut.rstrip() + "…" if cut else ""
        if not cut or len(render(secs, lang)) > limit:
            secs[k] = []
    return secs


# ------------------------------------------------------------------- запрос ----
# Два режима запроса (выбирает choose_mode):
#   "delta" (обычный, БЫСТРЫЙ) - модель получает память с номерами пунктов и
#       возвращает ТОЛЬКО изменения: новые пункты по разделам и номера
#       устаревших пунктов (remove). Вывод - десятки-сотни
#       токенов вместо переписывания всей памяти (раньше до ~3000 токенов на
#       каждое обновление - именно это и было долго);
#   "full" (редкий) - полная перезапись: когда память заполнена на
#       REWRITE_AT от предела и её нужно СЖАТЬ (слить повторы, выбросить
#       устаревшее) - дельта этого не умеет.
def choose_mode(current: str, limit: int = DYN_MEMORY_LIMIT, lang: str = "ru") -> str:
    """"full", если память почти заполнена (нужно сжатие), иначе "delta"."""
    size = len(render(parse_text(current), lang))
    return "full" if limit > 0 and size >= REWRITE_AT * limit else "delta"


def numbered_text(sections: dict, lang: str = "ru"):
    """Память для промпта дельта-режима: пункты всех разделов с КОРОТКИМИ
    сквозными номерами [1], [2]... (по ним модель указывает, что удалить).
    -> (текст, {номер: (раздел, индекс)})."""
    titles = TITLES["en" if _is_en(lang) else "ru"]
    ids, lines, n = {}, [], 0
    for k in SECTIONS:
        items = _dedupe((sections or {}).get(k) or [])
        if not items:
            continue
        lines.append(f"{titles[k]}:")
        for i, it in enumerate(items):
            n += 1
            ids[n] = (k, i)
            lines.append(f"[{n}] {it}")
    return "\n".join(lines), ids


_QUOTED_RE = re.compile(r"[«\"“]([^»\"”\n]{2,40})[»\"”]")
_WORD_RE = re.compile(r"[A-Za-zА-Яа-яЁё][A-Za-zА-Яа-яЁё\-]+")
_DAYS_RE = re.compile(r"\b(понедельник\w*|вторник\w*|сред[ауы]|четверг\w*|пятниц\w*|суббот\w*|"
                      r"воскресень\w*|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b",
                      re.IGNORECASE)
KEY_TERMS_MAX = 14


def _stem5(w: str) -> str:
    return w.lower().replace("ё", "е")[:5]


def key_terms(new_events: list, current: str = "", skip_names=()) -> list:
    """Названия из новых событий, которые легко потерять: слова в кавычках, имена
    собственные (с большой буквы не в начале предложения), дни недели. Без того,
    что уже есть в памяти, и без имён самих участников. Только код, без модели:
    подсказка обновлению «проверь, не забыл ли ты это»."""
    have = {_stem5(w) for w in _WORD_RE.findall(current or "")}
    # имена участников - в любом падеже («Ярна», «Ярне», «Ярны»)
    skip = [w.lower()[:max(3, len(w) - 1)] for n in skip_names for w in _WORD_RE.findall(n or "")]
    out, seen = [], set()

    def add(term, key):
        if (key in seen or key in have or len(out) >= KEY_TERMS_MAX
                or any(term.lower().lstrip("«").startswith(p) for p in skip)):
            return
        seen.add(key)
        out.append(term)
    text = "\n".join(e for e in (new_events or []) if e)
    for m in _QUOTED_RE.finditer(text):
        q = m.group(1).strip()
        add(f"«{q}»", _stem5(q))
    for m in _DAYS_RE.finditer(text):
        add(m.group(1).lower(), _stem5(m.group(1)))
    # начало «предложения» - и после двоеточия / тире / скобки / маркера списка
    for sent in re.split(r"(?<=[.!?…:;(])\s+|\s[-—–•]\s|\n+", text):
        words = list(_WORD_RE.finditer(sent))
        for w in words[1:]:
            v = w.group(0)
            if v[0].isupper() and not v.isupper():
                add(v, _stem5(v))
    return out


def build_messages(char_name: str, protagonist_name: str, current: str,
                   new_events: list, limit: int = DYN_MEMORY_LIMIT,
                   lang: str = "ru", rules: str = "", mode: str = "full",
                   checklist: bool = True) -> list:
    """messages для скрытого запроса. `checklist` - подсказка «проверь эти
    названия» (`key_terms`): на стенде tools/dyn_memory_bench.py сохранность
    фактов 88 % против 67 % без неё. `current` - текущий текст памяти (любой
    вид: разберётся parse_text); `new_events` - новые сводки памяти диалога
    (берётся не больше DYN_NEW_MAX_ITEMS последних). `rules` - свои правила
    (промпт персонажа); пусто -> стандартные. Формат ответа добавляется ВСЕГДА
    и не редактируется; зависит от `mode` ("delta" - только изменения, "full" -
    вся память целиком)."""
    en = _is_en(lang)
    delta = mode == "delta"
    events = "\n\n".join(e.strip() for e in (new_events or [])[-DYN_NEW_MAX_ITEMS:]
                         if e and e.strip())
    cur = parse_text(current)
    if delta:
        cur_text, _ids = numbered_text(cur, lang)
        spec = _FORMAT_SPEC_DELTA_EN if en else _FORMAT_SPEC_DELTA
    else:
        cur_text = json.dumps({k: cur[k] for k in SECTIONS}, ensure_ascii=False, indent=1)
        spec = _FORMAT_SPEC_EN if en else _FORMAT_SPEC
    base = (rules or "").strip() or default_rules(lang)
    spec = spec.replace("{goal}", str(int(limit * FULL_GOAL)))
    # {recent} было в прежних правилах - могло остаться в своём промпте персонажа
    system = base.replace("{limit}", str(limit)).replace("{recent}", "6") + spec
    terms = (key_terms(new_events[-DYN_NEW_MAX_ITEMS:] if new_events else [], current,
                       (char_name, protagonist_name)) if checklist else [])
    if terms:
        events += ("\n\n" + ("Names and words from these events - check each one: if it matters "
                              "later (a name, a place, a promise, a code word), it must be in the "
                              "memory, written exactly: " if en else
                              "Названия и слова из этих событий - проверь каждое: если оно важно на "
                              "будущее (имя, место, обещание, условное слово), оно должно быть в "
                              "памяти, записанное точно: ") + ", ".join(terms) + ".")
    if en:
        who = (f"Character: “{char_name or 'unnamed'}”."
               + (f" The protagonist (the player) is “{protagonist_name}”."
                  if protagonist_name else ""))
        user = (f"{who}\n\nCurrent dynamic memory"
                f"{' (numbered items)' if delta else ' (JSON)'}:\n{cur_text or '(empty)'}\n\n"
                f"New events of the dialogue:\n{events}\n\n"
                f"{'Changes (JSON):' if delta else 'Updated dynamic memory (JSON):'}")
    else:
        who = (f"Персонаж: «{char_name or 'без имени'}»."
               + (f" Главный герой (игрок): «{protagonist_name}»."
                  if protagonist_name else ""))
        user = (f"{who}\n\nТекущая динамическая память"
                f"{' (пункты с номерами)' if delta else ' (JSON)'}:\n{cur_text or '(пусто)'}\n\n"
                f"Новые события диалога:\n{events}\n\n"
                f"{'Изменения (JSON):' if delta else 'Обновлённая динамическая память (JSON):'}")
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def apply_delta(cur: dict, obj: dict, lang: str = "ru") -> dict:
    """Применить ответ дельта-режима к текущей памяти (cur - разделы).
    `remove` - номера из numbered_text (не больше MAX_REMOVE_RATIO пунктов за
    раз: защита от модели, «стирающей» память); раздел-список = НОВЫЕ пункты,
    добавляются в конец."""
    secs = {k: list(_dedupe(cur.get(k) or [])) for k in SECTIONS}
    _text, ids = numbered_text(secs, lang)
    drop = set()
    raw = obj.get("remove")
    for x in (raw if isinstance(raw, list) else []):
        if isinstance(x, str) and x.strip().lstrip("[").rstrip("]").isdigit():
            x = int(x.strip().lstrip("[").rstrip("]"))
        if isinstance(x, int) and not isinstance(x, bool) and x in ids:
            drop.add(ids[x])
    max_drop = max(1, int(len(ids) * MAX_REMOVE_RATIO))
    if len(drop) > max_drop:                          # слишком много - игнорируем лишнее
        drop = set(sorted(drop)[:max_drop])
    for k in SECTIONS:
        secs[k] = [it for i, it in enumerate(secs[k]) if (k, i) not in drop]
    for k in SECTIONS:
        v = obj.get(k)
        if isinstance(v, str) and v.strip():
            v = v.splitlines()
        if not isinstance(v, list):
            continue
        items = [x for x in v if isinstance(x, (str, int, float)) and not isinstance(x, bool)]
        secs[k] = secs[k] + items
    return {k: _dedupe(v) for k, v in secs.items()}


# ------------------------------------------------------------ разбор ответа ----
def _clean(text: str) -> str:
    t = (text or "").strip()
    if t.startswith("```"):                       # ответ в блоке кода
        t = re.sub(r"^```[a-zA-Z]*\s*", "", t)
        t = re.sub(r"\s*```$", "", t)
    return t.strip()


def _parse_json_object(text: str):
    """Первый JSON-объект в тексте или None."""
    i = text.find("{")
    if i < 0:
        return None
    try:
        obj, _ = json.JSONDecoder().raw_decode(text[i:])
    except ValueError:
        return None
    return obj if isinstance(obj, dict) else None


def interpret_reply(reply, current: str, limit: int = DYN_MEMORY_LIMIT, lang: str = "ru",
                    mode: str = "full"):
    """Ответ модели -> (статус, текст):
        ("fail", current)    - пусто / нет разбираемого ответа (новые события
                               остаются необработанными - повторим позже);
        ("same", current)    - important_changes=false, НЕТ_ИЗМЕНЕНИЙ, ничего не
                               изменилось или подозрительный ответ: память не
                               меняем, события считаются обработанными;
        ("changed", новый)   - новая память: канонический текст с разделами,
                               уже уложенный в limit.
    mode="delta" - ответ это ИЗМЕНЕНИЯ (apply_delta), "full" - вся память."""
    cur = (current or "").strip()
    if reply is None or not str(reply).strip():
        return "fail", cur
    text = _clean(str(reply))
    if not text:
        return "fail", cur
    if _NO_CHANGES_RE.match(text.split("\n", 1)[0].strip()):
        return "same", cur
    obj = _parse_json_object(text)
    delta = mode == "delta"
    if obj is not None:
        if obj.get("important_changes") is False:
            return "same", cur
        known = [k for k in (*SECTIONS, "remove") if k in obj]
        if not known:
            return "fail", cur
        if delta:
            secs = apply_delta(parse_text(cur), obj, lang)
        else:
            secs = empty_sections()
            found = False
            for k in SECTIONS:
                v = obj.get(k)
                if isinstance(v, list):
                    found = True
                    secs[k] = [x for x in v if isinstance(x, (str, int, float))
                               and not isinstance(x, bool)]
                elif isinstance(v, str) and v.strip():       # раздел строкой вместо списка
                    found = True
                    secs[k] = v.splitlines()
            if not found:
                return "fail", cur
    elif delta or text.lstrip().startswith(("{", "[")):
        return "fail", cur                                # обрезанный/сломанный JSON; в дельта-
                                                          # режиме текст - не замена всей памяти
    else:                                                 # модель ответила текстом
        text = "\n".join(ln for ln in text.split("\n")
                         if not _NO_CHANGES_RE.match(ln.strip())).strip()
        if not text:
            return "same", cur
        secs = parse_text(text)
        if not any(secs.values()):
            return "fail", cur
    new = render(fit_sections(secs, limit, lang), lang)
    if not new:
        return "same", cur                                # всё пусто - не стираем память
    cur_norm = render(fit_sections(parse_text(cur), limit, lang), lang)
    if new == cur_norm:
        return "same", cur
    if (not delta and len(cur_norm) > SHRINK_GUARD_FROM
            and len(cur_norm) < limit * SHRINK_GUARD_FULL
            and len(new) < len(cur_norm) * SHRINK_GUARD_RATIO):
        return "same", cur                                # память не должна «усыхать» без причины
    return "changed", new


# ------------------------------------------------- три состояния памяти ----
# off - не используется вовсе; read - в промпт персонажа идёт, но НЕ обновляется
# (удобно пробовать сцену, не засоряя память); update - читается и обновляется.
STATES = ("off", "read", "update")


def dyn_state(char) -> str:
    """Состояние динамической памяти персонажа из его полей."""
    if char is None or not getattr(char, "dyn_enabled", False):
        return "off"
    return "read" if getattr(char, "dyn_readonly", False) else "update"


def set_state(char, state: str) -> None:
    """Записать состояние в поля персонажа (dyn_enabled + dyn_readonly)."""
    if state not in STATES:
        state = "off"
    char.dyn_enabled = state != "off"
    char.dyn_readonly = state == "read"

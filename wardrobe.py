"""
«Кто во что одет»: список надетого на сцене. Без GUI и сети (тестируется отдельно).

Зачем: модель забывает вещи, о которых давно не говорили, - особенно после
пересборки памяти. Список хранится с диалогом и в каждый запрос реплики идёт
короткой справкой в конце последней реплики героя (в историю не попадает).

Как ведётся (опыты 2026-12-20, tools/wardrobe_test.py, способ items32 на Arsenal 26B:
103 из 112 изменений, 6 лишних): раз в TRACK_EVERY обменов отдельный скрытый
запрос получает список и последние реплики и про КАЖДУЮ вещь отвечает
«надето / снято», а новые вещи - отдельным списком. Код потом отбрасывает
изменения, если вещь в репликах не названа (иначе «накинула плащ» возвращало
на персонажа всё снятое раньше, вместе с серьгами).

Справка - только «сейчас надето», без «снято»: упоминание снятых серёг в
справке наводило модель на мысль, что они на ней.

Формат списка для пользователя - по строке на человека: «Имя: вещь, вещь».
"""
import json
import re

TRACK_EVERY = 3           # обменов между запросами учёта
MAX_ITEMS = 40            # на человека: длиннее - не список одежды, а что-то не то
MAX_LINE_CHARS = 1500     # на реплику в запросе учёта
MAX_LINES = 12            # реплик в запросе учёта (учёт прерывали - охватит и пропущенные)
TRACK_TOKENS = 600
SUGGEST_TOKENS = 500

_ON, _OFF = ("надето", "on"), ("снято", "off")

_RULES = (
    "Надетым считай всё, что находится на теле, закреплено на нём или вставлено в тело: одежда, "
    "украшения, повязки, наручники, наушники, линзы и любые другие предметы. Вставил, засунул, ввёл, "
    "закрепил, завязал, застегнул на ком-то - надето. Вынул, вытащил полностью, отстегнул, развязал - "
    "снято. Сдвинул, засунул глубже, вытащил не до конца - без изменений. Убрал в карман, сумку или "
    "коробку - не надето. Снята - значит вещи больше нет на теле. Расстёгнута, ослаблена, сползла с "
    "плеча, приспущена, её поправили, потрогали, сжали или упомянули - вещь всё ещё надета. Вещь в "
    "руках, на стуле или протянутая другому - не надета. Считай только то, что уже произошло в этих "
    "репликах: просьбы, отказы, планы и воспоминания - не изменения. Действия бывают в обеих репликах, "
    "вещь может снять и другой человек. Чаще всего изменений нет.")
_RULES_EN = (
    "Count as worn everything that is on the body, fastened to it or inserted into it: clothes, "
    "jewellery, bandages, handcuffs, headphones, lenses and any other objects. Inserted, put in, "
    "fastened, tied or buckled on someone - worn. Taken out completely, unfastened, untied - removed. "
    "Moved, pushed deeper, pulled out only partly - no change. Put into a pocket, bag or box - not "
    "worn. Removed means the item is no longer on the body. Unbuttoned, loosened, slipped off a "
    "shoulder, pulled down a little, adjusted, touched, squeezed or mentioned - still worn. An item "
    "in hands, on a chair or handed to someone - not worn. Count only what has already happened in "
    "these lines: requests, refusals, plans and memories are not changes. Both people act, and one "
    "may remove an item from the other. Most often nothing changes.")
_TRACK = ("Ты ведёшь учёт одежды и украшений в ролевой игре. По последним репликам определи: "
          "items - для каждой вещи каждого участника, надета ли она ПОСЛЕ этих реплик: «надето» или "
          "«снято». new - вещи, которых в списке не было, а теперь они на теле; обычно пусто. ")
_TRACK_EN = ("You keep track of clothes and jewellery in a role-play. From the latest lines determine: "
             "items - for every item of every participant, whether it is worn AFTER these lines: "
             "\"on\" or \"off\". new - items that were not in the list and are now on the body; "
             "usually empty. ")
_SUGGEST = (
    "Ты помогаешь подготовить сцену ролевой игры. По описанию сцены придумай, во что одет каждый "
    "участник В НАЧАЛЕ сцены: одежда, обувь, украшения и прочее, что на теле. Учитывай место, время, "
    "погоду, сценарий и внешность; если в описании одежда названа - возьми её. 3-8 вещей на человека, "
    "каждая - 1-4 слова, без описаний и пояснений. Верни JSON: для каждого имени - список вещей.")
_SUGGEST_EN = (
    "You help prepare a role-play scene. From the scene description decide what each participant is "
    "wearing AT THE START of the scene: clothes, shoes, jewellery and anything else on the body. "
    "Consider the place, time, weather, scenario and appearance; if the description names clothes, "
    "use them. 3-8 items per person, each 1-4 words, no descriptions or explanations. Return JSON: a "
    "list of items for each name.")
_NOTE = ("[Справка: сейчас надето. {worn}.{lag} Не описывай одежду без повода.]")
_NOTE_EN = ("[Note: currently worn. {worn}.{lag} Do not describe clothes without a reason.]")
_LAG = (" Список составлен чуть раньше: если в последних репликах что-то сняли или надели, верь репликам.",
        " The list was made a little earlier: if something was taken off or put on in the latest lines, "
        "trust the lines.")
_NOTHING = ("ничего", "nothing")

# «разделась», «голая» - сняли всё, даже если вещи не названы
_UNDRESS = re.compile(r"\b(разде[лв]|разу[лв]|переоде|обнаж[её]нн|голы[йем]|голая|нагая|нагой|нагишом"
                      r"|undress|naked|nude|strip)", re.I)
# «надела, вдела, натянула…» - снятую вещь вернули; без такого слова «пальцы в перчатках»
# (модель сама забыла, что перчатки сохнут у огня) возвращало перчатки в список
_PUT_ON = re.compile(r"\b(наде|натя|наки|набро|обу[лв]|обув|застег|вде[лв]|вдев|встав|нацеп|напял|повяз|"
                     r"завяз|закреп|оде[лв]|одев|переоде|пример|верну|возвра|продел|облач|кута|закута|"
                     r"put on|puts on|putting on|wear|don|slip|pull on|pulls on|fasten|insert|tie|buckl|"
                     r"clip|wrap)", re.I)
_ADJ = re.compile(r"(ый|ий|ой|ая|яя|ое|ее|ые|ие|ую|юю|ого|его|ых|их)$")


def _i(lang) -> int:
    return 1 if str(lang or "").lower() == "en" else 0


# ------------------------------------------------------------ список ----
def _clean_item(x) -> str:
    x = re.sub(r"\s+", " ", str(x or "")).strip(" .;,-–—\t")
    return x[:80]


def parse_text(text: str) -> dict:
    """«Имя: вещь, вещь» по строкам -> {имя: [вещи]}. Строки без «:» и без имени
    пропускаются; одинаковые имена сливаются; «ничего» - пустой список."""
    out = {}
    for line in str(text or "").splitlines():
        name, sep, rest = line.partition(":")
        name = name.strip(" -•*\t")
        if not sep or not name:
            continue
        items = out.setdefault(name, [])
        for x in re.split(r"[,;]", rest):
            x = _clean_item(x)
            if x and x.lower() not in _NOTHING and x.lower() not in (y.lower() for y in items):
                items.append(x)
        del items[MAX_ITEMS:]
    return out


def nothing_word(lang: str = "ru") -> str:
    return _NOTHING[_i(lang)]


def format_text(state: dict) -> str:
    return "\n".join(f"{w}: {', '.join(v)}" for w, v in (state or {}).items())


def worn_text(state: dict, lang: str = "ru") -> str:
    return "; ".join(f"{w}: {', '.join(v) or _NOTHING[_i(lang)]}" for w, v in state.items())


def has_items(state: dict) -> bool:
    return any(v for v in (state or {}).values())


def clean_gone(gone, state) -> dict:
    """«Снято раньше» из файла диалога: только люди из списка, только строки,
    без того, что сейчас надето."""
    out = {}
    for w, v in (gone if isinstance(gone, dict) else {}).items():
        if w in state and isinstance(v, list):
            worn = {x.lower() for x in state[w]}
            out[w] = [x for x in (_clean_item(y) for y in v if isinstance(y, str))
                      if x and x.lower() not in worn][:MAX_ITEMS]
    return out


def note(state: dict, lag: bool = False, lang: str = "ru") -> str:
    """Справка в конец последней реплики героя."""
    i = _i(lang)
    return "\n\n" + (_NOTE_EN if i else _NOTE).format(worn=worn_text(state, lang),
                                                       lag=_LAG[i] if lag else "")


def add_note(messages: list, text: str) -> list:
    """Копия запроса со справкой в конце последнего сообщения пользователя."""
    msgs = list(messages)
    for k in range(len(msgs) - 1, -1, -1):
        if msgs[k].get("role") == "user":
            msgs[k] = {**msgs[k], "content": str(msgs[k].get("content") or "") + text}
            break
    return msgs


# --------------------------------------------------------- учёт ----
def build_track_messages(state: dict, gone: dict, lines: list, lang: str = "ru") -> list:
    """lines - [(имя, текст реплики)] за последние обмены, по порядку."""
    i = _i(lang)
    head = ("Currently worn. " if i else "Сейчас надето. ") + worn_text(state, lang) + "."
    was = "; ".join(f"{w}: {', '.join(v)}" for w, v in (gone or {}).items() if v)
    if was:
        head += ("\nRemoved earlier. " if i else "\nСнято раньше. ") + was + "."
    text = "\n\n".join(f"{w}: {str(s).strip()[:MAX_LINE_CHARS]}" for w, s in lines if str(s).strip())
    return [{"role": "system", "content": (_TRACK_EN + _RULES_EN) if i else (_TRACK + _RULES)},
            {"role": "user", "content": f"{head}\n\n{'Latest lines' if i else 'Последние реплики'}:\n{text}"}]


def track_schema(state: dict, gone: dict, lang: str = "ru") -> dict:
    i = _i(lang)
    st = {"type": "string"}
    each = {}
    for w in state:
        names = list(dict.fromkeys(state[w] + (gone or {}).get(w, [])))
        each[w] = {"type": "object", "required": names,
                   "properties": {x: {"type": "string", "enum": [_ON[i], _OFF[i]]} for x in names}}
    new = {"type": "array", "items": {"type": "object", "required": ["item", "who"],
                                      "properties": {"item": st, "who": {"type": "string", "enum": list(state)}}}}
    return {"type": "object", "required": ["items", "new"],
            "properties": {"items": {"type": "object", "required": list(state), "properties": each}, "new": new}}


def _norm(s):
    return re.sub(r"[^a-zа-я0-9 ]+", " ", str(s).lower().replace("ё", "е")).split()


def _stem(word):
    if word.startswith(("сереж", "серьг")):          # серёжка / серьги - одна вещь
        return "серьг"
    return word[:min(5, max(4, len(word) - 1))]


def _head_words(item):
    """Слова вещи без прилагательных («серебряные серьги» -> «серьги»): по слову
    «серебристый свет» иначе находились серьги."""
    words = [x for x in _norm(item) if len(x) > 3]
    nouns = [x for x in words if not _ADJ.search(x)]
    return nouns or words


def named(item, text) -> bool:
    """Вещь названа в репликах (с учётом падежа)."""
    words = {_stem(x) for x in _norm(text) if len(x) > 3}
    return any(_stem(x) in words for x in _head_words(item))


def put_on(item, text) -> bool:
    """В одной фразе вещь названа и её надевают."""
    for sent in re.split(r"[.!?…\n]+", str(text or "")):
        if named(item, sent) and _PUT_ON.search(sent.lower().replace("ё", "е")):
            return True
    return False


# Вещь подали в одной фразе, а надели в другой, уже не называя её: «Подаёт ей сапоги.» -
# «Она быстро обувается.» Обувь узнаём и по «обувается» (но не по слову «обувь»).
_GIVE = re.compile(r"\b(пода[елв]|протя|отда[елв]|верну|возвращ|принес|приносит|переда[елв]|держи|возьми|"
                   r"бери|hand|give|gave|return|bring|brought|offer|here (is|are))", re.I)
_SHOE = re.compile(r"\b(сапо[гж]|ботин|ботфорт|туф[ле]|башма|тапо|кроссов|кед[ыа]|сандал|босонож|валенк|"
                   r"обувь|boot|shoe|sandal|slipper|sneaker|heels)", re.I)
_SHOE_ON = re.compile(r"\bобу(ва|л|вш)|puts? (her|his|the)? ?(boots|shoes) on", re.I)
_PUT_IT_ON = re.compile(r"\b(надева|надел|надев|натяг|натян|накид|накин|облач|вдева|вдел|"
                        r"(puts?|pulls?|slips?) (it|them) (back )?on)", re.I)
_TO_OTHER = re.compile(r"\b(ей|ему|нее|него|her|him)\b", re.I)


def handed_on(who, item, lines, others=()) -> bool:
    """Вещь подали, и `who` её надевает в следующей фразе (той же или соседней
    реплики), где не названа никакая другая вещь (`others`)."""
    low = [(w, [x.lower().replace("ё", "е") for x in re.split(r"[.!?…\n]+", str(s or "")) if x.strip()])
           for w, s in lines]
    shoe = bool(_SHOE.search(str(item)))
    rest = [x for x in others if x != item]
    for k, (giver, sents) in enumerate(low):
        for j, sent in enumerate(sents):
            if not (named(item, sent) and _GIVE.search(sent)):
                continue
            after = [(giver, x) for x in sents[j + 1:]]
            if k + 1 < len(low):
                after += [(low[k + 1][0], x) for x in low[k + 1][1]]
            for w, x in after:
                if w != who and not _TO_OTHER.search(x):
                    continue                    # надевает другой и на себя
                if shoe and _SHOE_ON.search(x):
                    return True
                if _PUT_IT_ON.search(x) and not any(named(y, x) for y in rest):
                    return True
    return False


# «вещь на ком-то» - и куда её убрали (тогда фраза про место, её не трогаем)
_WORN_CLAIM = re.compile(r"на ней|на нем|на себе|все еще|по-прежнему|до сих пор|на месте|в ушах|на ушах|"
                         r"на шее|на пальц|на запясть|на щиколот|на лодыж|на ногах|носит|носил|надет|"
                         r"блест|сверка|сия|качнул|звене|звяк|still on|still wear|wearing|in her ears|"
                         r"on her|on his", re.I)
_PLACE = re.compile(r"\bснял|\bсняла|\bсняв|\bснимает|\bснимал|шкатул|верстак|положил|убрал|оставил|"
                    r"лежат|лежит|почин|отдал|took off|removed|box|workbench|left", re.I)


def strip_gone_claims(text: str, state: dict, gone: dict):
    """Сводка памяти диалога: вычеркнуть предложения, где СНЯТАЯ по списку вещь
    названа надетой («серьги всё ещё на ней»), если её в той же фразе не надевают
    заново и не говорят, где она лежит. Модель пересказывает за ошибочной репликой,
    и запрет в промпте этого не останавливает (tools/memory_clothes_bench.py).
    -> (текст, [вычеркнутые предложения])."""
    g = clean_gone(gone, state)
    items = [x for v in g.values() for x in v]
    if not text or not items:
        return text, []
    kept, dropped = [], []
    for line in str(text).split("\n"):
        parts = re.split(r"(?<=[.!?…])\s+", line)
        out = []
        for sent in parts:
            low = sent.lower().replace("ё", "е")
            bad = (_WORN_CLAIM.search(low) and not _PLACE.search(low)
                   and any(named(x, sent) and not put_on(x, sent) for x in items))
            (dropped if bad else out).append(sent)
        if out or not line.strip():
            kept.append(" ".join(out))
    return "\n".join(kept).strip(), dropped


def _find(items, name):
    n = str(name).strip().lower()
    hit = (next((x for x in items if x.lower() == n), None)
           or next((x for x in items if n and (n in x.lower() or x.lower() in n)), None))
    if hit:
        return hit
    want = {_stem(x) for x in _head_words(n)}
    return next((x for x in items if want & {_stem(y) for y in _head_words(x)}), None)


def apply_reply(raw, state: dict, gone: dict, lines: list, lang: str = "ru"):
    """Ответ запроса учёта -> (новый state, новый gone, были ли изменения).
    Неразборчивый ответ - без изменений."""
    i = _i(lang)
    try:
        d = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        d = None
    state = {w: list(v) for w, v in state.items()}
    gone = {w: list((gone or {}).get(w, [])) for w in state}
    if not isinstance(d, dict):
        return state, gone, False
    text = " ".join(f"{w} {s}" for w, s in lines)
    off, on = [], []
    items = d.get("items") if isinstance(d.get("items"), dict) else {}
    for w, v in items.items():
        if w not in state or not isinstance(v, dict):
            continue
        for x, s in v.items():
            if s == _OFF[i] and x in state[w]:
                off.append((w, x))
            if s == _ON[i] and x in gone[w] and x not in state[w]:
                on.append((w, x))
    for x in d.get("new") if isinstance(d.get("new"), list) else []:
        if not isinstance(x, dict):
            continue
        w, item = x.get("who"), _clean_item(x.get("item"))
        for name in state:                          # «алексей: платок» -> «платок»
            if item.lower().startswith(name.lower() + ":"):
                item = item[len(name) + 1:].strip()
        if w not in state or not item:
            continue
        back = _find(gone[w], item)
        item = back or item
        left = [y for y in state[w] if (w, y) not in off]
        if _find(left, item) is None and (w, item) not in on:
            on.append((w, item))
    both = set(off) & set(on)                       # сняли и тут же надели - не изменение
    off = [x for x in off if x not in both and (named(x[1], text) or _UNDRESS.search(text))]
    # снятое раньше возвращается, только если его надевают; новая вещь - если названа
    known = {y for d2 in (state, gone) for v in d2.values() for y in v}
    on = [x for x in on if x not in both and named(x[1], text)
          and (x[1] not in gone.get(x[0], []) or put_on(x[1], text)
               or handed_on(x[0], x[1], lines, known))]
    for w, x in off:
        state[w].remove(x)
        # отдал другому, и вещь теперь на нём: в «снято» у хозяина её нет
        if not any(v != w and _find([y], x) for v, y in on):
            gone[w].append(x)
    for w, x in on:
        gone[w] = [y for y in gone[w] if y != x]
        if len(state[w]) < MAX_ITEMS:
            state[w].append(x)
    return state, gone, bool(off or on)


# ------------------------------------------------- начальная одежда ----
def build_suggest_messages(names: list, scene: str, lang: str = "ru") -> list:
    i = _i(lang)
    who = ", ".join(names)
    return [{"role": "system", "content": _SUGGEST_EN if i else _SUGGEST},
            {"role": "user", "content": (f"Participants: {who}.\n\nScene:\n{scene}" if i
                                         else f"Участники: {who}.\n\nСцена:\n{scene}")}]


def suggest_schema(names: list) -> dict:
    lst = {"type": "array", "items": {"type": "string"}}
    return {"type": "object", "required": list(names), "properties": {n: lst for n in names}}


def parse_suggest(raw, names: list) -> dict:
    """Ответ -> {имя: [вещи]} только для известных имён; не разобрали - {}."""
    try:
        d = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return {}
    if not isinstance(d, dict):
        return {}
    out = {}
    for n in names:
        v = d.get(n)
        if isinstance(v, list):
            items = []
            for x in v:
                x = _clean_item(x)
                if x and x.lower() not in (y.lower() for y in items):
                    items.append(x)
            out[n] = items[:MAX_ITEMS]
    return out if any(out.values()) else {}


def options(opts: dict, num_predict: int) -> dict:
    """Как у реплики размер контекста и раскладка по видеокарте (иначе Ollama
    перезагрузит модель), остальное - своё."""
    o = {k: v for k, v in (opts or {}).items() if k in ("num_ctx", "num_gpu") and v is not None}
    o.update(temperature=0, num_predict=num_predict)
    return o

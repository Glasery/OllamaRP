"""
Сравнение СПОСОБОВ следить за одеждой скрытым запросом (и эмоцией заодно).
Реплики готовые и размеченные (wardrobe_cases.py), список ведёт сама модель, ошибки копятся.

  old      1 запрос: эмоция + что снято/надето (как в clothes_quality_test.SYSTEM2)
  quote    1 запрос: то же, но на каждое изменение - дословная цитата; нет в тексте - отбрасываем
  split    2 запроса: одежда с цитатами отдельно, эмоция отдельно (как сейчас в приложении)
  items    1 запрос: про каждую вещь ответ «надето / снято», новые вещи отдельным списком
  full     1 запрос: модель переписывает весь список надетого
  confirm  1 + ещё один, только если нашлись изменения: «это точно произошло?»
  win3     1 запрос на 3 обмена (эмоции нет)
  items3   как items, но 1 запрос на 3 обмена (эмоции нет)
  nums     2 запроса: как items, но вещи под номерами (короче ответ), эмоция отдельно
  acts     1 запрос: сначала «что каждый сделал с вещами» своими словами, потом эмоция и изменения

  venv\\Scripts\\python.exe tools/wardrobe_test.py ВЫХОД.json СЕКУНД МОДЕЛЬ [способы через запятую] [части]
Способ с «2» на конце (acts2) - правила про вещи НА теле и В теле (вставлено, закреплено).
N1,N2,A1,A2 - живые диалоги (wardrobe_cases.load_live).
Два исправления кодом (named, отданная вещь в apply) добавлены ПОСЛЕ wardrobe_results.json
и первого wardrobe_long_results.json; результаты с ними - в wardrobe_fix_results.json.
части: театр,фокус,метель,бар,real,emo. Готовое в ВЫХОД.json пропускается.
"""
import copy
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), os.path.join(HERE, "model_bench"), HERE]
import client                                                      # noqa: E402
import clothes_quality_test as cq                                  # noqa: E402
import clothes_test as ct                                          # noqa: E402
import emotions                                                    # noqa: E402
import model_params                                                # noqa: E402
import wardrobe_cases as wc                                        # noqa: E402

EMO = ", ".join(emotions.labels())
RULES = (
    "Снята - значит вещи больше нет на теле. Расстёгнута, ослаблена, сползла с плеча, приспущена, "
    "её поправили, потрогали, сжали или упомянули - вещь всё ещё надета. Вещь в руках, на стуле или "
    "протянутая другому - не надета. Считай только то, что уже произошло в этих репликах: просьбы, "
    "отказы, планы и воспоминания - не изменения. Действия бывают в обеих репликах, вещь может снять "
    "и другой человек. Чаще всего изменений нет.")
EMO_TASK = "emotion - какую эмоцию показывает {m}, самую заметную, из списка: " + EMO + ". "
QUOTE = (
    "off - вещи, которые СНЯЛИ, on - вещи, которые НАДЕЛИ. На каждое изменение сначала evidence: "
    "дословная короткая цитата из реплик, где это происходит, затем item - вещь. Нет такой цитаты - "
    "нет и изменения. Если надели вещь из снятых раньше, назови её так же, как в списке. "
    "Если изменений нет, оба списка пустые. ")
SYS = {
    "quote": "Ты ведёшь учёт одежды и украшений в ролевой игре. По последним репликам определи: " + EMO_TASK + QUOTE + RULES,
    "split": "Ты ведёшь учёт одежды и украшений в ролевой игре. По последним репликам определи: " + QUOTE + RULES,
    "items": "Ты ведёшь учёт одежды и украшений в ролевой игре. По последним репликам определи: " + EMO_TASK
             + "items - для каждой вещи каждого участника, надета ли она ПОСЛЕ этих реплик: «надето» или «снято». "
               "new - вещи, которых в списке не было, а теперь они на теле; обычно пусто. " + RULES,
    "full": "Ты ведёшь учёт одежды и украшений в ролевой игре. По последним репликам определи: " + EMO_TASK
            + "worn - полный список надетого на каждом участнике ПОСЛЕ этих реплик. Вещи без изменений "
              "переписывай точно как в списке. " + RULES,
}
SYS["confirm"] = SYS["quote"]
SYS["acts"] = (
    "Ты ведёшь учёт одежды и украшений в ролевой игре. Заполни по порядку. "
    "acts - для КАЖДОГО участника одной короткой фразой: что он в этих репликах сделал с вещами на себе и на "
    "другом и где каждая такая вещь теперь (на теле, в руках, на стуле). Ничего не делал - «ничего». "
    + EMO_TASK + "off - вещи, которых после этих реплик больше нет на теле, on - вещи, которые теперь на теле, "
    "а раньше не были. Если надели вещь из снятых раньше, назови её так же, как в списке. " + RULES)
SYS["win3"] = SYS["split"]
SYS["items3"] = SYS["items"].replace(EMO_TASK, "")
SYS["nums"] = (
    "Ты ведёшь учёт одежды и украшений в ролевой игре. Даны пронумерованные вещи и последние реплики. "
    "items - для каждого номера, где вещь ПОСЛЕ этих реплик: «надето» или «снято». Не тронули - оставь как было. "
    "new - вещи, которых в списке не было, а теперь они на теле; обычно пусто. " + RULES)
CHECK = ("Ты проверяешь учёт одежды в ролевой игре. Даны реплики и предполагаемые изменения. Для каждого "
         "ответь «да», если оно на самом деле произошло в этих репликах, иначе «нет». " + RULES)
RULES2 = (
    "Надетым считай всё, что находится на теле, закреплено на нём или вставлено в тело: одежда, украшения, "
    "повязки, наручники, наушники, линзы и любые другие предметы. Вставил, засунул, ввёл, закрепил, завязал, "
    "застегнул на ком-то - надето. Вынул, вытащил полностью, отстегнул, развязал - снято. Сдвинул, засунул "
    "глубже, вытащил не до конца - без изменений. Убрал в карман, сумку или коробку - не надето. " + RULES)
for _k in list(SYS):
    SYS[_k + "2"] = SYS[_k].replace(RULES, RULES2)
VARIANTS = ["old", "quote", "split", "items", "full", "confirm", "win3", "items3", "acts", "nums"]


def base(kind):
    return kind.removesuffix("2")


def labels(state):
    return [f"{w}: {x}" for w, v in state.items() for x in v]


def norm(s):
    return re.sub(r"[^а-яa-z0-9 ]+", " ", str(s).lower().replace("ё", "е")).split()


def quoted(quote, text):
    """Цитата действительно из реплик: 80 % её слов есть в тексте."""
    q, t = norm(quote), set(norm(text))
    return len(q) >= 2 and sum(w in t for w in q) >= 0.8 * len(q)


def same(a, b):
    """Одна и та же вещь? Совпадает корень главного слова."""
    a, b = norm(a), norm(b)
    return any(x[:5] == y[:5] for x in a for y in b if len(x) > 3 and len(y) > 3)


def numbered(state, gone):
    """{"01": (кто, вещь, надета ли)} - номера с нулём: Ollama сортирует ключи."""
    rows = [(w, x, True) for w in state for x in state[w]] + [(w, x, False) for w in gone for x in gone[w]]
    return {f"{i + 1:02}": r for i, r in enumerate(rows)}


def schema(kind, state, gone):
    emo = {"type": "string", "enum": emotions.labels()}
    who = {"type": "string", "enum": list(state)}
    st = {"type": "string"}
    if kind == "old":
        return ct.schema(state)
    if kind == "nums":
        keys = list(numbered(state, gone))
        new = {"type": "array", "items": {"type": "object", "required": ["item", "who"], "properties": {"item": st, "who": who}}}
        return {"type": "object", "required": ["items", "new"], "properties": {"new": new, "items": {
            "type": "object", "required": keys, "properties": {k: {"type": "string", "enum": ["надето", "снято"]} for k in keys}}}}
    if kind in ("items", "items3"):
        each = {w: {"type": "object", "required": state[w] + gone[w],
                    "properties": {x: {"type": "string", "enum": ["надето", "снято"]} for x in state[w] + gone[w]}}
                for w in state}
        new = {"type": "array", "items": {"type": "object", "required": ["item", "who"], "properties": {"item": st, "who": who}}}
        p = {"items": {"type": "object", "required": list(state), "properties": each}, "new": new}
        if kind == "items":
            p["emotion"] = emo
        return {"type": "object", "required": sorted(p), "properties": p}
    if kind == "full":
        lists = {w: {"type": "array", "items": st} for w in state}
        return {"type": "object", "required": ["emotion", "worn"],
                "properties": {"emotion": emo, "worn": {"type": "object", "required": list(state), "properties": lists}}}
    if kind == "acts":
        base = ct.schema(state)
        acts = {"type": "object", "required": list(state), "properties": {w: st for w in state}}
        return {**base, "required": ["acts", "emotion", "off", "on"], "properties": {"acts": acts, **base["properties"]}}
    off = {"type": "array", "items": {"type": "object", "required": ["evidence", "item"],
                                       "properties": {"evidence": st, "item": {"type": "string", "enum": labels(state) or ["-"]}}}}
    on = {"type": "array", "items": {"type": "object", "required": ["evidence", "item", "who"],
                                      "properties": {"evidence": st, "item": st, "who": who}}}
    p = {"off": off, "on": on}
    if kind in ("quote", "confirm"):
        p["emotion"] = emo
    return {"type": "object", "required": sorted(p), "properties": p}


DRESS = re.compile(r"\b(оде[лв]|обу[лв]|наряд|переоде)", re.I)
UNDRESS = re.compile(r"\b(разде[лв]|разу[лв]|переоде|обнаж[её]нн|голы[йем]|голая|нагая|нагой|нагишом)", re.I)


def stem(word):
    word = "серьг" if word.startswith(("сереж", "сережк")) else word
    return word[:min(5, max(4, len(word) - 1))]


def named(item, text):
    """Вещь названа в репликах (с учётом падежа). Без этого модель, увидев «накинула
    плащ», возвращала на персонажа всё снятое раньше, вместе с серьгами."""
    words = {stem(x) for x in norm(text) if len(x) > 3}
    return any(stem(x) in words for x in norm(item) if len(x) > 3)


def find(items, name):
    """Вещь из списка, которую назвала модель: точное имя, вхождение, затем корень."""
    n = str(name).strip().lower()
    return (next((x for x in items if x.lower() == n), None)
            or next((x for x in items if n and (n in x.lower() or x.lower() in n)), None)
            or next((x for x in items if same(x, n)), None))


def changes(kind, d, state, gone, text):
    """Ответ модели -> (снято, надето, отброшено без цитаты) с именами из списков."""
    off, on, drop = [], [], []
    if kind in ("old", "acts"):
        for s in d.get("off") or []:
            who, _, item = str(s).partition(": ")
            off.append((who, item))
        on = [(x.get("who"), x.get("item")) for x in d.get("on") or []]
    elif kind == "nums":
        for k, (w, x, worn) in numbered(state, gone).items():
            s = (d.get("items") or {}).get(k)
            if worn and s == "снято":
                off.append((w, x))
            if not worn and s == "надето":
                on.append((w, x))
        on += [(x.get("who"), x.get("item")) for x in d.get("new") or []]
    elif kind in ("items", "items3"):
        for w, v in (d.get("items") or {}).items():
            for x, s in v.items():
                if s == "снято" and x in state.get(w, []):
                    off.append((w, x))
                if s == "надето" and x in gone.get(w, []):
                    on.append((w, x))
        on += [(x.get("who"), x.get("item")) for x in d.get("new") or []]
    elif kind == "full":
        for w in state:
            now = (d.get("worn") or {}).get(w)
            if not isinstance(now, list):
                continue
            off += [(w, x) for x in state[w] if find(now, x) is None]
            on += [(w, x) for x in now if find(state[w], x) is None]
    else:
        for x in d.get("off") or []:
            who, _, item = str(x.get("item")).partition(": ")
            (off if quoted(x.get("evidence"), text) else drop).append((who, item))
        for x in d.get("on") or []:
            (on if quoted(x.get("evidence"), text) else drop).append((x.get("who"), x.get("item")))
    ok_off = []
    for w, x in off:
        if x in state.get(w, []) and (w, x) not in ok_off:
            ok_off.append((w, x))
    ok_on = []
    for w, x in on:
        x = str(x or "").strip().lower()
        for name in state:                       # «алексей: платок» -> «платок»
            x = x.removeprefix(name.lower() + ":").strip()
        if w not in state or not x:
            continue
        back = find(gone[w], x)
        name = back or x
        left = [y for y in state[w] if (w, y) not in ok_off]
        if find(left, name) is None and (w, name) not in ok_on:
            ok_on.append((w, name))
    off, on = cq.net(ok_off, ok_on)
    drop += [x for x in off if not named(x[1], text) and not UNDRESS.search(text)]
    # «надел» - только если вещь названа: «обувает сапоги» раньше возвращало на неё и снятые серьги
    drop += [x for x in on if not named(x[1], text)]
    return [x for x in off if x not in drop], [x for x in on if x not in drop], drop


def apply(state, gone, off, on):
    for w, x in off:
        if x in state[w]:
            state[w].remove(x)
            # отдал другому, и вещь теперь на нём: в «снято раньше» у хозяина её нет
            if not any(v != w and find([y], x) for v, y in on):
                gone[w].append(x)
    for w, x in on:
        gone[w] = [y for y in gone[w] if y != x]
        state[w].append(x)


def truth(state, gone, g_off, g_on):
    """Правильный список после обмена (вещи узнаём по ключу из разметки)."""
    for w, k in g_off:
        x = next((x for x in state[w] if k in x.lower()), None)
        if x:
            state[w].remove(x)
            gone[w].append(x)
    for w, k in g_on:
        x = next((x for x in gone[w] if k in x.lower()), None)
        if x:
            gone[w].remove(x)
        state[w].append(x or k)


def diff(state, true):
    """Ошибок в списке: (числится снятым, а надето; числится надетым, а снято)."""
    lost = extra = 0
    for w in true:
        left = list(state[w])
        for x in true[w]:
            m = next((y for y in left if x.lower() in y.lower() or y.lower() in x.lower()), None) or find(left, x)
            if m:
                left.remove(m)
            else:
                lost += 1
        extra += len(left)
    return lost, extra


class Runner:
    def __init__(self, model):
        self.model = model
        pref = model_params.think_pref(model)
        self.think = pref if pref is not None else (True if "thinking" in client.capabilities(model) else None)

    def ask(self, system, user, fmt, n=350):
        r = client.chat(self.model, [{"role": "system", "content": system}, {"role": "user", "content": user}],
                        options={"num_ctx": 16384, "temperature": 0, "num_predict": n}, think=self.think,
                        response_format=fmt, keep_alive="3m")
        try:
            d = json.loads(r["content"])
        except ValueError:
            d = {}
        return d if isinstance(d, dict) else {}, {
            "wall": round(r["wall"], 2), "gen": r["stats"].get("eval_count"),
            "bad": "" if d else (r["content"] + r["error"])[:300]}

    def track(self, kind, char, state, gone, text):
        """-> (снято, надето, эмоция, запись)."""
        head = f"Сейчас надето. {ct.worn_text(state)}."
        was = "; ".join(f"{w}: {', '.join(v)}" for w, v in gone.items() if v)
        if was and kind != "old":
            head += f"\nСнято раньше. {was}."
        if base(kind) == "nums":
            head = "Вещи:\n" + "\n".join(f"{k}. {w}: {x} - {'надето' if on else 'снято'}"
                                          for k, (w, x, on) in numbered(state, gone).items())
        sysm = cq.SYSTEM2.format(m=char, emo=EMO) if kind == "old" else SYS[kind].format(m=char)
        d, st = self.ask(sysm, f"{head}\n\nПоследние реплики:\n{text}", schema(base(kind), state, gone))
        kind = base(kind)
        off, on, drop = changes(kind, d, state, gone, text)
        rec = {"raw": d, "n": 1, "drop": drop, **st}
        if kind == "confirm" and (off or on):
            cand = [f"{w}: снято - {x}" for w, x in off] + [f"{w}: надето - {x}" for w, x in on]
            keys = [str(i + 1) for i in range(len(cand))]
            fmt = {"type": "object", "required": keys, "properties": {k: {"type": "string", "enum": ["да", "нет"]} for k in keys}}
            q, st2 = self.ask(CHECK, f"Реплики:\n{text}\n\nИзменения:\n" + "\n".join(f"{k}. {c}" for k, c in zip(keys, cand)), fmt, 80)
            yes = [q.get(k) != "нет" for k in keys]
            rec.update(check=q, n=2, wall=round(rec["wall"] + st2["wall"], 2),
                       refused=[c for c, y in zip(cand, yes) if not y])
            off, on = ([x for x, y in zip(off, yes) if y], [x for x, y in zip(on, yes[len(off):]) if y])
        return off, on, d.get("emotion"), rec

    def emotion(self, reply, before):
        msgs = emotions.build_messages(reply, before)
        d, st = self.ask(msgs[0]["content"], msgs[1]["content"], emotions.schema(), emotions.MAX_TOKENS)
        return d.get("emotion"), st


def scene(run, kind, name, stop):
    char, hero, start, turns = wc.SCENES[name]
    state, gone = copy.deepcopy(start), {w: [] for w in start}
    true, tgone = copy.deepcopy(start), {w: [] for w in start}
    rows, buf, g_off, g_on = [], [], set(), set()
    step = 3 if base(kind) in ("win3", "items3") else 1
    for i, (h, c, o, n) in enumerate(turns):
        if time.perf_counter() > stop:
            return None
        truth(true, tgone, o, n)
        buf.append(f"{hero}: {h}\n\n{char}: {c}")
        # за окно из нескольких обменов: снял и вернул - не изменение
        g_off, g_on = (g_off - n) | (o - g_on), (g_on - o) | (n - g_off)
        if len(buf) < step and i < len(turns) - 1:
            continue
        off, on, emo, rec = run.track(kind, char, state, gone, "\n\n".join(buf))
        apply(state, gone, off, on)
        skip = [(w, k) for n0, w, k in wc.UNCLEAR.get(name, []) if i + 1 >= n0]

        def clear(pairs):
            return [x for x in pairs if not any(x[0] == w and k in x[1].lower() for w, k in skip)]
        view, real_ = ({w: [x for _w, x in clear([(w, x) for x in v[w]])] for w in v} for v in (state, true))
        off, on, g_off, g_on = clear(off), clear(on), clear(g_off), clear(g_on)
        if base(kind) in ("split", "nums"):
            emo, st = run.emotion(c, h)
            rec.update(n=2, wall=round(rec["wall"] + st["wall"], 2))
        rows.append({"turn": i + 1, "off": off, "on": on, "s_off": ct.score(off, g_off), "s_on": ct.score(on, g_on),
                     "emotion": emo, "err": diff(view, real_), **rec})
        buf, g_off, g_on = [], set(), set()
    return {"rows": rows, "state": state, "true": true}


def real(run, kind, stop):
    """Настоящие реплики без изменений: любое найденное - ошибка."""
    if base(kind) in ("win3", "items3"):
        return {"rows": []}
    rows = []
    for st0, h, c in wc.real_cases():
        if time.perf_counter() > stop:
            return None
        state = copy.deepcopy(st0)
        off, on, emo, rec = run.track(kind, ct.M, state, {w: [] for w in state}, f"{ct.H}: {h}\n\n{ct.M}: {c}")
        rows.append({"off": off, "on": on, "emotion": emo, **rec})
    return {"rows": rows}


def emo(run, kind, stop):
    """Эмоция на 27 старых размеченных репликах: в общем запросе или отдельно."""
    from emotion_ask_test import CASES, GOLD
    if base(kind) in ("win3", "items3"):
        return {"rows": []}
    heroes = {n: line for n, _ok, line in CASES}
    with open(os.path.join(HERE, "emotion_test_arsenal.json"), encoding="utf-8") as f:
        data = [r for r in json.load(f) if r["variant"] in GOLD]
    rows = []
    for x in data:
        if time.perf_counter() > stop:
            return None
        reply = f"*{x['action']}*\n{x['speech']}"
        if base(kind) in ("split", "nums"):
            e, st = run.emotion(reply, heroes[x["case"]])
            off = on = []
        else:
            state = copy.deepcopy(cq.START2)
            off, on, e, st = run.track(kind, cq.Y, state, {w: [] for w in state},
                                       f"{cq.A}: {heroes[x['case']]}\n\n{cq.Y}: {reply}")
        rows.append({"variant": x["variant"], "case": x["case"], "emotion": e, "off": off, "on": on,
                     "ok": e in GOLD[x["variant"]][x["case"]].split(), "wall": st["wall"]})
    return {"rows": rows}


def report(res):
    print(f"{'способ':8} {'часть':7} найдено пропущ лишних  ошибок в списке в конце/сумма   с/запрос-обмен  запросов")
    for kind, parts in res["variants"].items():
        for name, p in parts.items():
            rows = p["rows"]
            if not rows:
                continue
            wall = sum(r["wall"] for r in rows) / len(rows)
            if name == "emo":
                print(f"{kind:8} emo     верно {sum(r['ok'] for r in rows)}/{len(rows)}  {wall:.1f} с")
            elif name == "real":
                print(f"{kind:8} real    лишних {sum(len(r['off']) + len(r['on']) for r in rows)} на {len(rows)} реплик  {wall:.1f} с")
            else:
                hit = sum(r[k][0] for r in rows for k in ("s_off", "s_on"))
                miss = sum(r[k][1] for r in rows for k in ("s_off", "s_on"))
                ext = sum(len(r[k][2]) for r in rows for k in ("s_off", "s_on"))
                print(f"{kind:8} {name:7} {hit:5} {miss:7} {ext:6}   {str(tuple(rows[-1]['err'])):>9} / "
                      f"{sum(sum(r['err']) for r in rows):3}   {wall:5.1f}   {sum(r['n'] for r in rows)}")


def main():
    out, limit, model = sys.argv[1], float(sys.argv[2]), sys.argv[3]
    kinds = sys.argv[4].split(",") if len(sys.argv) > 4 else VARIANTS
    parts = sys.argv[5].split(",") if len(sys.argv) > 5 else ["театр", "real", "emo", "метель", "бар"]
    t0 = time.perf_counter()
    res = {"model": model, "variants": {}}
    if os.path.exists(out):
        with open(out, encoding="utf-8") as f:
            res = json.load(f)
    if {"N1", "N2", "A1", "A2"} & set(parts):
        wc.load_live()
    run = Runner(model)
    try:
        for part in parts:                       # сначала одна часть всеми способами
            for kind in kinds:
                done = res["variants"].setdefault(kind, {})
                if part in done:
                    continue
                fn = real if part == "real" else emo if part == "emo" else None
                got = fn(run, kind, t0 + limit) if fn else scene(run, kind, part, t0 + limit)
                if got is None:
                    print("время вышло")
                    return
                done[part] = got
                with open(out, "w", encoding="utf-8") as f:
                    json.dump(res, f, ensure_ascii=False, indent=1)
                print(f"{time.perf_counter() - t0:6.0f} с  {kind} {part}", flush=True)
    finally:
        client.unload(model)
        report(res)


if __name__ == "__main__":
    main()

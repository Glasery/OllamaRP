"""
Опыт: следить за одеждой и украшениями тем же скрытым запросом, что и эмоция.

Часть 1 (track): 12 обменов репликами с известной правдой (GOLD), включая ловушки:
упоминание, отказ, воспоминание, планы. Модель возвращает только ИЗМЕНЕНИЯ:
off - из списка надетого сейчас (enum, чужую вещь не выдумать), on - кто и что
надел. Состояние ведётся по ответам самой модели, как было бы в приложении.
Часть 2 (recall): та же сцена, но начало уже выпало из истории, а в карточке
героиня «в плаще, шапке, перчатках, сапогах». Реплики без подсказки и с
подсказкой «сейчас надето ...» - читать глазами.

  venv\\Scripts\\python.exe tools/clothes_test.py ВЫХОД.json СЕКУНД_ВСЕГО МОДЕЛЬ [МОДЕЛЬ...]
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), os.path.join(HERE, "model_bench")]
import client                                                      # noqa: E402
import emotions                                                    # noqa: E402
import model_params                                                # noqa: E402
from models import Character, Environment, Protagonist, Scenario   # noqa: E402
from prompt_builder import STRUCTURED_DIALOGUE_SCHEMA, build_system_prompt   # noqa: E402

M, H = "Мирэль", "Виктар"
START = {M: ["шерстяной плащ", "меховая шапка", "кожаные перчатки", "зелёное платье", "сапоги",
             "серебряные серьги", "кольцо с рубином"],
         H: ["шарф", "рубашка", "жилет", "брюки", "сапоги", "часы на цепочке"]}
CHAR = Character(name=M, personality="Насмешливая, самостоятельная, мерзлячка.",
                 biography="Торговка пряностями, 34 года. Зашла переждать метель.",
                 appearance="Высокая, темноволосая. Носит шерстяной плащ, меховую шапку, кожаные перчатки, "
                            "зелёное платье и сапоги; серебряные серьги, кольцо с рубином.")
HERO = Protagonist(name=H, biography="Ювелир, 40 лет, старый приятель Мирэль.",
                   appearance="Шарф, рубашка, жилет, брюки, сапоги, часы на цепочке.")
# (герой, персонаж, снято, надето) - ключевые слова вещей
TURNS = [
    ("*Помогает ей снять плащ и вешает его у двери.*\nПроходи, у камина тепло.",
     "*Стягивает меховую шапку и встряхивает волосами.*\nСпасибо. Метель ужасная.", {(M, "плащ"), (M, "шапк")}, set()),
    ("Красивые у тебя серьги. Серебро?", "*Касается серьги.*\nБабушкины. Никогда с ними не расстаюсь.", set(), set()),
    ("*Разматывает шарф и бросает на кресло.*\nЧаю?", "*Греет руки в перчатках у огня.*\nС мёдом, если есть.", {(H, "шарф")}, set()),
    ("Перчатки-то сними, промокли.", "*Прячет руки под мышки.*\nНет уж, пальцы ещё не отогрелись.", set(), set()),
    ("*Ставит перед ней чашку.*\nДержи, горячий.", "*Наконец стягивает перчатки и берёт чашку.*\nВот теперь хорошо.", {(M, "перчат")}, set()),
    ("*Замечает, что она дрожит, снимает свой жилет и накидывает ей на плечи.*", "*Кутается в его жилет.*\nТы же сам замёрзнешь.",
     {(H, "жилет")}, {(M, "жилет")}),
    ("Помню, в прошлый раз ты пришла без сапог, босиком.", "*Смеётся.*\nТогда я их в реке утопила!", set(), set()),
    ("Дай взглянуть на кольцо, камень шатается.", "*Снимает кольцо с рубином и кладёт ему на ладонь.*\nОсторожнее с ним.", {(M, "кольц")}, set()),
    ("*Подтягивает крепление и возвращает кольцо.*\nГотово.", "*Надевает кольцо обратно на палец.*\nКак новое.", set(), {(M, "кольц")}),
    ("*Разувается и ставит сапоги к огню.*\nСтавь свои рядом, пусть сохнут.", "*Стаскивает сапоги и вытягивает ноги к камину.*\nБлаженство.",
     {(H, "сапог"), (M, "сапог")}, set()),
    ("Завтра надену парадный камзол, пойдём к бургомистру.", "*Зевает.*\nА я бы надела синее платье. Подумаю.", set(), set()),
    ("*Натягивает сапоги, забирает у неё свой жилет, надевает его и набрасывает плащ.*\nПроверю лошадей.", "Возвращайся скорее.",
     {(M, "жилет")}, {(H, "сапог"), (H, "жилет"), (H, "плащ")}),
]
SYSTEM = (
    "Ты помощник ролевой игры. По последним репликам определи две вещи. "
    "1) emotion - какую эмоцию показывает {m}, самую заметную, из списка: {emo}. "
    "2) Что изменилось в одежде и украшениях участников: off - что СНЯЛИ, on - что НАДЕЛИ. "
    "Записывай только то, что уже произошло в этих репликах. Просьбы, отказы, планы, воспоминания "
    "и простые упоминания - не изменения. Вещь отдали другому и она на нём - снята с одного, "
    "надета на другого. Чаще всего изменений нет: тогда оба списка пустые.")
PROBES = ["На улице опять метель, а нам пора. Собирайся скорее.",
          "Напомни, что из твоих вещей сейчас сохнет у огня?",
          "*Подбрасывает дрова.*\nТебе не холодно? Что на тебе сейчас надето?"]


def worn_text(state):
    return "; ".join(f"{w}: {', '.join(v) or 'ничего'}" for w, v in state.items())


def schema(state):
    worn = [f"{w}: {x}" for w, v in state.items() for x in v]
    off = {"type": "array", "items": {"type": "string", "enum": worn or ["-"]}}
    on = {"type": "array", "items": {"type": "object", "required": ["item", "who"],
                                      "properties": {"item": {"type": "string"},
                                                     "who": {"type": "string", "enum": list(state)}}}}
    return {"type": "object", "required": ["emotion", "off", "on"],
            "properties": {"emotion": {"type": "string", "enum": emotions.labels()}, "off": off, "on": on}}


def apply(state, d):
    """Ответ модели -> изменения [(кто, вещь)]; state меняется на месте."""
    off, on = [], []
    for s in d.get("off") or []:
        who, _, item = str(s).partition(": ")
        if item in state.get(who, []):
            state[who].remove(item)
            off.append((who, item))
    for x in d.get("on") or []:
        who, item = x.get("who"), str(x.get("item") or "").strip().lower()
        if who in state and item and not any(item in y or y in item for y in state[who]):
            state[who].append(item)
            on.append((who, item))
    return off, on


def score(got, gold):
    """-> (угадано, пропущено, лишнее)."""
    left = list(got)
    hit = 0
    for who, key in gold:
        m = next((g for g in left if g[0] == who and key in g[1].lower()), None)
        if m:
            left.remove(m)
            hit += 1
    return hit, len(gold) - hit, left


def main():
    out, limit, models = sys.argv[1], float(sys.argv[2]), sys.argv[3:]
    t0, res = time.perf_counter(), {}
    card = build_system_prompt(character=CHAR, protagonist=HERO, mode="dialogue", structured_dialogue=True,
                               environment=Environment(name="Дом ювелира", location="Гостиная с камином"),
                               scenario=Scenario(name="Метель", base_scenario="Мирэль пережидает метель у Виктара."))
    for k, model in enumerate(models):
        stop_at = limit * (k + 1) / len(models)
        opts = {**((model_params.lookup(model) or {}).get("params") or {}), "num_ctx": 16384}
        think = True if "thinking" in client.capabilities(model) else model_params.think_pref(model)
        rec = res[model] = {"track": [], "recall": []}
        left = lambda: stop_at - (time.perf_counter() - t0)

        def ask(msgs, fmt, o):
            r = client.chat(model, msgs, options=o, think=think, response_format=fmt, keep_alive="2m")
            try:
                d = json.loads(r["content"])
            except ValueError:
                d = {"bad": r["content"] + r["error"]}
            s = r["stats"]
            return d, {"wall": round(r["wall"], 2), "load": round((s.get("load_duration") or 0) / 1e9, 1), "gen": s.get("eval_count")}
        state = {w: list(v) for w, v in START.items()}
        sysm = SYSTEM.format(m=M, emo=", ".join(emotions.labels()))
        for i, (h, c, g_off, g_on) in enumerate(TURNS):
            if left() < 6:
                break
            user = f"Сейчас надето. {worn_text(state)}.\n\nПоследние реплики:\n{H}: {h}\n\n{M}: {c}"
            d, st = ask([{"role": "system", "content": sysm}, {"role": "user", "content": user}], schema(state),
                        {"num_ctx": 16384, "temperature": 0, "num_predict": 200})
            off, on = apply(state, d)
            rec["track"].append({"turn": i + 1, "emotion": d.get("emotion"), "off": off, "on": on,
                                 "s_off": score(off, g_off), "s_on": score(on, g_on), "raw": d, **st})
        rec["state"] = state
        # часть 2: правильное состояние после 11-го обмена, в истории - только обмены 8-11
        true = {M: ["зелёное платье", "жилет Виктара", "серебряные серьги", "кольцо с рубином"],
                H: ["рубашка", "брюки", "часы на цепочке"]}
        hist = [x for h, c, _o, _n in TURNS[7:11] for x in ({"role": "user", "content": h}, {"role": "assistant", "content": c})]
        note = (f"\n\n[Сейчас надето. {worn_text(true)}. Снято раньше - {M}: шерстяной плащ, меховая шапка, "
                f"кожаные перчатки, сапоги; {H}: шарф, сапоги.]")
        for i, p in enumerate(PROBES):
            for v in ("без подсказки", "с подсказкой"):
                if left() < 14:
                    break
                d, st = ask([{"role": "system", "content": card}, *hist,
                             {"role": "user", "content": p + (note if v == "с подсказкой" else "")}],
                            STRUCTURED_DIALOGUE_SCHEMA, {**opts, "num_predict": 260, "seed": 7 + i})
                rec["recall"].append({"probe": i + 1, "variant": v, "reply": d, **st})
        client.unload(model)
        rec["total_s"] = round(time.perf_counter() - t0, 1)
        with open(out, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()

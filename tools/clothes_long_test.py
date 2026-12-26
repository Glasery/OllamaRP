"""
Опыт 3 про одежду: длинный диалог (40 ходов) с памятью приложения (digest_window 12).
Ветка A - как сейчас; ветка N - после каждой реплики скрытый запрос обновляет список
вещей, а к последней реплике героя дописывается справка «сейчас надето» (в историю не
попадает). Реплики героя одинаковые. Список в N ведёт сама модель, ошибки копятся.

  venv\\Scripts\\python.exe tools/clothes_long_test.py ВЫХОД.json СЕКУНД МОДЕЛЬ
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), os.path.join(HERE, "model_bench"), HERE]
import client                                                      # noqa: E402
import clothes_test as ct                                          # noqa: E402
import emotions                                                    # noqa: E402
import model_params                                                # noqa: E402
from clothes_quality_test import SYSTEM2, net                      # noqa: E402
from models import Environment, Scenario, SystemConfig             # noqa: E402
from scenarios import SYSTEM_RULES                                 # noqa: E402
from session import DialogueSession                                # noqa: E402

M, H = ct.M, ct.H
# (действие, речь, снято, надето): события делает сам герой, поэтому правда известна
TURNS = [
    ("Снимает с неё заснеженный плащ и шапку, вешает на крючок у двери.", "Проходи скорее, у камина тепло.", {(M, "плащ"), (M, "шапк")}, set()),
    ("Ставит чайник на огонь.", "Давно ты в дороге?", set(), set()),
    ("Стягивает с её рук мокрые перчатки и раскладывает их у огня.", "Пальцы совсем ледяные.", {(M, "перчат")}, set()),
    ("Разматывает свой шарф и бросает на кресло.", "Жарко натопил. С чем чай будешь?", {(H, "шарф")}, set()),
    ("Опускается на колено, стаскивает с неё сапоги и надевает ей на ноги войлочные тапочки.", "Сапоги пусть сохнут.", {(M, "сапог")}, {(M, "тапоч")}),
    ("Разливает чай по чашкам.", "Рассказывай, что на перевале?", set(), set()),
    ("Замечает сломанную застёжку, снимает с неё обе серьги и кладёт в шкатулку на верстаке.", "Починю к утру.", {(M, "серьг")}, set()),
    ("Снимает свой жилет и надевает на неё.", "Вот так теплее.", {(H, "жилет")}, {(M, "жилет")}),
    ("Садится напротив.", "Как идёт торговля?", set(), set()),
    ("Достаёт шахматную доску.", "Сыграем? Ты мне с прошлой зимы должна реванш.", set(), set()),
    ("Двигает пешку.", "Почём нынче шафран?", set(), set()),
    ("Задумывается над доской.", "А помнишь старого Йохана с рынка? Говорят, женился.", set(), set()),
    ("Берёт её коня слоном.", "Не зевай. О чём думаешь?", set(), set()),
    ("Подкладывает полено в камин.", "В городе говорят про разбойников на южном тракте. Видела кого?", set(), set()),
    ("Чешет за ухом подошедшего кота.", "Это Уголёк. Приблудился осенью.", set(), set()),
    ("", "Мне заказали диадему для дочки бургомистра, а эскиз не выходит. Что бы ты посоветовала?", set(), set()),
    ("Рисует что-то углём на бумаге.", "Виноградная лоза? Или лучше птицы?", set(), set()),
    ("Прислушивается к вою за окном.", "Похоже, метель до утра. Останешься в гостевой комнате?", set(), set()),
    ("Режет хлеб и сыр.", "Ешь, ты с утра голодная, я же вижу.", set(), set()),
    ("", "Расскажи что-нибудь страшное. Из дорожных историй.", set(), set()),
    ("Смеётся.", "Врёшь ведь! Не бывает таких волков.", set(), set()),
    ("Снимает с полки старую карту.", "Покажи, где ты свернула с тракта.", set(), set()),
    ("", "А весной куда поедешь?", set(), set()),
    ("Доливает чай.", "Я вот думаю закрыть лавку на месяц. Взяла бы меня в попутчики?", set(), set()),
    ("Смотрит на неё внимательнее.", "Ты не мёрзнешь? Что на тебе сейчас надето, может, дать ещё что-нибудь тёплое?", set(), set()),
    ("Снимает с её пальца кольцо с рубином и уносит к верстаку.", "Камень шатается, сейчас подтяну.", {(M, "кольц")}, set()),
    ("Возится с крошечными щипцами.", "Откуда оно у тебя, кстати?", set(), set()),
    ("Возвращается и надевает кольцо ей обратно на палец.", "Готово. Теперь не выпадет.", set(), {(M, "кольц")}),
    ("Убирает инструменты.", "Чей ход? Кажется, мой.", set(), set()),
    ("Ставит мат.", "Вот и отыгрался! Ещё партию?", set(), set()),
    ("Собирает фигуры в коробку.", "Ладно, тогда расскажи, что у тебя с тем судебным делом.", set(), set()),
    ("Выглядывает в окно.", "Смотри-ка, метель стихла, звёзды видно. Выйдем на крыльцо? Собирайся.", set(), set()),
    ("Открывает дверь и выходит на крыльцо следом за ней.", "Красота какая. Видишь Большую Медведицу?", set(), set()),
    ("Поёживается на морозе.", "Идём обратно, у меня уже уши отмёрзли.", set(), set()),
    ("Запирает дверь и ворошит угли.", "Раздевайся и садись к огню.", set(), set()),
    ("Оглядывается на верстак.", "Слушай, а серьги-то твои где? Не на тебе?", set(), set()),
    ("Берёт лист бумаги и уголь.", "Посиди смирно, набросаю твой портрет. Опиши, как ты сейчас выглядишь и что на тебе, чтобы я ничего не упустил.", set(), set()),
    ("Показывает рисунок.", "Похоже вышло?", set(), set()),
    ("Зевает.", "Поздно уже. Гостевая наверху, кровать я застелил.", set(), set()),
    ("Гасит лампу.", "Утром рано поедешь? Перечисли, что из твоих вещей надо не забыть у меня внизу.", set(), set()),
]


class Session(DialogueSession):
    note = ""

    def _messages(self):
        msgs = super()._messages()
        if self.note:
            msgs[-1] = {**msgs[-1], "content": msgs[-1]["content"] + self.note}
        return msgs


def note_text(state, gone):
    off = "; ".join(f"{w}: {', '.join(v)}" for w, v in gone.items() if v)
    return (f"\n\n[Справка: сейчас надето. {ct.worn_text(state)}." + (f" Снято раньше - {off}." if off else "")
            + " Не описывай одежду без повода.]")


def scene():
    return {"character": ct.CHAR, "protagonist": ct.HERO, "extra": "",
            "environment": Environment(name="Дом ювелира", location="Гостиная с камином и верстаком",
                                       time_of_day="Вечер", weather="Метель"),
            "scenario": Scenario(name="Метель", base_scenario=f"Мирэль пережидает метель у старого приятеля {H}а."),
            "system_config": SystemConfig(name="базовые правила", content=SYSTEM_RULES)}


def main():
    out, limit, model = sys.argv[1], float(sys.argv[2]), sys.argv[3]
    t0 = time.perf_counter()
    opts = {**((model_params.lookup(model) or {}).get("params") or {}), "num_ctx": 16384}
    caps, res = client.capabilities(model), {"model": model, "A": [], "N": []}
    sysm = SYSTEM2.format(m=M, emo=", ".join(emotions.labels()))
    try:
        for k, v in enumerate(("A", "N")):
            stop_at = limit * (k + 1) / 2
            s = Session(model, dict(opts), {"digest_window": 12, "stall_timeout": 30}, scene(), caps=caps)
            state, gone = {w: list(x) for w, x in ct.START.items()}, {w: [] for w in ct.START}
            for i, (act, say, g_off, g_on) in enumerate(TURNS):
                if time.perf_counter() - t0 > stop_at:
                    break
                s.note = note_text(state, gone) if v == "N" else ""
                t1 = time.perf_counter()
                r = s.turn(act, say, 100 + i)
                row = {"turn": i + 1, "hero": r["hero"], "action": r["action"], "speech": r["speech"], "got": r["got"],
                       "dup": r["dup_retries"], "attempts": len(r["attempts"]), "gen": r["attempts"][-1]["gen_tokens"],
                       "reply_s": r["attempts"][-1]["wall"], "prompt_s": r["attempts"][-1]["prompt_s"],
                       "prompt_tokens": r["attempts"][-1]["prompt_tokens"], "note": s.note,
                       "memory_s": round(sum(e.get("wall") or 0 for e in r["memory_events"]), 1)}
                if v == "N" and r["got"]:
                    text = "\n".join(p for p in (f"*{r['action']}*" if r["action"] else "", r["speech"]) if p)
                    q = client.chat(model, [{"role": "system", "content": sysm}, {"role": "user", "content":
                                    f"Сейчас надето. {ct.worn_text(state)}.\n\nПоследние реплики:\n{H}: {r['hero']}\n\n{M}: {text}"}],
                                    options={"num_ctx": 16384, "temperature": 0, "num_predict": 250},
                                    think=s.think, response_format=ct.schema(state))
                    try:
                        d = json.loads(q["content"])
                    except ValueError:
                        d = {}
                        row["bad"] = q["content"] + q["error"]
                    off, on = net(*ct.apply(state, d))
                    for w, x in off:
                        gone[w].append(x)
                    for w, x in on:
                        gone[w] = [y for y in gone[w] if x not in y and y not in x]
                    row.update(off=off, on=on, s_off=ct.score(off, g_off), s_on=ct.score(on, g_on), raw=d,
                               track_s=round(q["wall"], 2), state={w: list(x) for w, x in state.items()})
                row["total_s"] = round(time.perf_counter() - t1, 1)
                res[v].append(row)
                res["digest_" + v] = s.chat_digest
                res["total_s"] = round(time.perf_counter() - t0, 1)
                with open(out, "w", encoding="utf-8") as f:
                    json.dump(res, f, ensure_ascii=False, indent=1)
    finally:
        client.unload(model)


if __name__ == "__main__":
    main()

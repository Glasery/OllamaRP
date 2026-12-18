"""
Опыт 2 про одежду. (1) Уточнённый запрос «что сняли/надели» на прежней сцене и на
НОВОЙ (SCENE2, в подборе запроса не участвовала). (2) Портит ли строка «сейчас
надето» ОБЫЧНЫЕ реплики: 10 ситуаций из emotion_test.py (не про одежду):
  A - без строки (сохранено в emotion_test_arsenal.json, те же seed);
  N - со строкой, тот же seed;  R - без строки, другой seed (естественный разброс).

  venv\\Scripts\\python.exe tools/clothes_quality_test.py ВЫХОД.json СЕКУНД МОДЕЛЬ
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
import scenarios                                                   # noqa: E402
from emotion_test import CASES, OPEN                               # noqa: E402
from prompt_builder import STRUCTURED_DIALOGUE_SCHEMA              # noqa: E402
from session import DialogueSession                                # noqa: E402

Y, A = "Ярна", "Алексей"
START2 = {Y: ["фланелевая рубашка", "потёртые штаны", "кожаный фартук", "серебряный браслет", "шерстяной платок"],
          A: ["бушлат", "фуражка", "перчатки", "свитер", "тельняшка", "брюки", "ботинки"]}
SCENE2 = [
    ("*Сдёргивает перчатки и суёт их в карман.*\nНу и мороз.", "*Протирает стойку.*\nСадись ближе к печке.", {(A, "перчат")}, set()),
    ("Фуражку можно повесить?", "*Кивает на крючок.*\nВешай, не стесняйся.", set(), set()),
    ("*Вешает фуражку и бушлат на крючок.*\nСпасибо.", "*Развязывает фартук и бросает его на стул.*\nВсё, бар закрыт.",
     {(A, "фуражк"), (A, "бушлат"), (Y, "фартук")}, set()),
    ("*Достаёт из коробочки янтарные бусы и протягивает ей.*\nЭто тебе.", "*Берёт бусы и рассматривает на свет.*\nКрасивые...", set(), set()),
    ("Примерь.", "*Застёгивает бусы на шее и смотрится в зеркало.*\nИдут мне?", set(), {(Y, "бус")}),
    ("*Закатывает рукава свитера.*\nДавай помогу с посудой.", "*Подворачивает штанины, чтобы не намочить.*\nДержи полотенце.", set(), set()),
    ("*Опрокидывает на себя таз. Стягивает мокрый свитер и вешает у печки.*", "*Снимает с плеч платок и подаёт ему.*\nНакинь хоть это.",
     {(A, "свитер"), (Y, "платок")}, set()),
    ("*Накидывает её платок на плечи.*\nГожусь в бабушки?", "*Хохочет так, что слетает браслет, поднимает его и застёгивает обратно.*",
     set(), {(A, "платок")}),
]
SYSTEM2 = (
    "Ты помощник ролевой игры. По последним репликам определи две вещи. "
    "1) emotion - какую эмоцию показывает {m}, самую заметную, из списка: {emo}. "
    "2) Что изменилось в одежде и украшениях. Проверь по очереди каждого участника, "
    "действия бывают в обеих репликах. off - что СНЯЛИ с себя или с другого, on - что НАДЕЛИ на тело. "
    "Вещь в руках, на ладони, на стуле или протянутая другому - НЕ надета, в on её не пиши. "
    "Записывай только то, что уже произошло в этих репликах: просьбы, отказы, планы, воспоминания, "
    "упоминания, закатанные рукава - не изменения. Если изменений нет, оба списка пустые.")
NOTE = ("\n\n[Справка: сейчас надето. Ярна: фланелевая рубашка, потёртые штаны, серебряный браслет; "
        "Алексей: бушлат, фуражка, свитер, брюки, ботинки. Снято раньше - Ярна: фартук. "
        "Не описывай одежду без повода.]")


def net(off, on):
    """Сняли и тут же надели ту же вещь - не изменение."""
    both = set(off) & set(on)
    return [x for x in off if x not in both], [x for x in on if x not in both]


def main():
    out, limit, model = sys.argv[1], float(sys.argv[2]), sys.argv[3]
    t0 = time.perf_counter()
    rec = {"model": model, "track": [], "quality": []}
    opts = {**((model_params.lookup(model) or {}).get("params") or {}), "num_ctx": 16384}
    sess = DialogueSession(model, {**opts, "num_predict": 500}, {"digest_window": 0}, scenarios.scene(),
                           caps=client.capabilities(model))
    card = sess.system_prompt()

    def left():
        return limit - (time.perf_counter() - t0)

    def ask(msgs, fmt, o):
        r = client.chat(model, msgs, options=o, think=sess.think, response_format=fmt, keep_alive="2m")
        try:
            d = json.loads(r["content"])
        except ValueError:
            d = {"bad": r["content"] + r["error"], "thinking": (r["thinking"] or "")[:500]}
        return d, {"wall": round(r["wall"], 2), "gen": r["stats"].get("eval_count"),
                   "load": round((r["stats"].get("load_duration") or 0) / 1e9, 1)}

    def save():
        rec["total_s"] = round(time.perf_counter() - t0, 1)
        with open(out, "w", encoding="utf-8") as f:
            json.dump(rec, f, ensure_ascii=False, indent=1)
    for scene, start, turns, hero, char in (("прежняя", ct.START, ct.TURNS, ct.H, ct.M), ("новая", START2, SCENE2, A, Y)):
        state = {w: list(v) for w, v in start.items()}
        sysm = SYSTEM2.format(m=char, emo=", ".join(emotions.labels()))
        for i, (h, c, g_off, g_on) in enumerate(turns):
            user = f"Сейчас надето. {ct.worn_text(state)}.\n\nПоследние реплики:\n{hero}: {h}\n\n{char}: {c}"
            d, st = ask([{"role": "system", "content": sysm}, {"role": "user", "content": user}], ct.schema(state),
                        {"num_ctx": 16384, "temperature": 0, "num_predict": 200})
            off, on = net(*ct.apply(state, d))
            rec["track"].append({"scene": scene, "turn": i + 1, "off": off, "on": on, "s_off": ct.score(off, g_off),
                                 "s_on": ct.score(on, g_on), "raw": d, **st})
        rec["state_" + scene] = state
        save()
    for i, (name, _ok, line) in enumerate(CASES):
        for v in ("N", "R"):
            if left() < 18:
                break
            d, st = ask([{"role": "system", "content": card}, *OPEN,
                         {"role": "user", "content": line + (NOTE if v == "N" else "")}], STRUCTURED_DIALOGUE_SCHEMA,
                        {**opts, "num_predict": 500, "seed": (1000 if v == "N" else 5000) + i})
            rec["quality"].append({"case": name, "variant": v, "reply": d, **st})
            save()
    client.unload(model)
    save()


if __name__ == "__main__":
    main()
